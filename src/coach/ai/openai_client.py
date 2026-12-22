"""The adapter from ``Ai`` to OpenAI's Responses API, and the one module that imports ``openai``. A call asks the step's
model, at the step's reasoning effort (the writing's may be chosen for a client), for an answer in the strict JSON
schema of the pydantic schema asked for, and reads back the answer and the tokens it was billed.

The SDK only sends the schema; this module reads the answer itself, so that an answer that arrived and was billed but
cannot be used (a refusal, a cut-off answer, nothing or something that does not fit the schema) still says what it
cost: it is an ``AiRefused`` carrying that usage. The SDK's errors become ``AiError``s whose message names only the
error's class, its HTTP status and the ``code`` and ``param`` OpenAI gave it, never the SDK's own message, which may
quote the request."""

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, cast, get_args

import httpx2
import openai
from openai.types.responses import Response
from openai.types.shared import ReasoningEffort
from pydantic import ValidationError

from coach.ai.api import MAX_OUTPUT, WRITER_STEPS, AiError, AiOutOfQuota, AiRefused, Reply, Step, T, Usage

log = logging.getLogger(__name__)

# OpenAI's production address: the SDK's own default (openai/lib/_client_auth.py, openai 3.66.0). It is passed to the
# SDK explicitly, so an OPENAI_BASE_URL in the environment cannot send the key anywhere else.
BASE_URL = "https://api.openai.com/v1"


def _strings(form: object) -> frozenset[str]:
    """The strings a type allows: the values of every ``Literal`` in it, however deeply it is nested."""
    if isinstance(form, str):
        return frozenset({form})
    return frozenset().union(*(_strings(arg) for arg in get_args(form)))


# The reasoning efforts a request may ask for, read from the type the installed SDK gives ``reasoning.effort``
# (openai/types/shared/reasoning_effort.py), so that they follow the SDK as it is updated.
EFFORTS: frozenset[str] = _strings(ReasoningEffort)

# The reasoning effort each step asks for: writing gets more thought than checking. A client may be given another for
# writing (``OpenAiClient``'s ``write_effort``).
EFFORT: Mapping[Step, str] = MappingProxyType(
    {
        Step.DRAFT: "medium",
        Step.AUDIT: "medium",
        Step.SCREEN: "low",
        Step.WRITE: "medium",
        Step.SENSE: "low",
        Step.SOLVE: "low",
        Step.PAIRWISE: "low",
        Step.EXPLAIN: "low",
        Step.SAFETY: "low",
        Step.ASK: "low",
    }
)

# The statuses a retry may mend, as the SDK retries them: a timeout, a lock conflict, a rate limit and every 5xx.
_RETRYABLE_STATUSES = frozenset({408, 409, 429})


class OpenAiClient:
    """An ``Ai`` that asks OpenAI: the writer steps go to ``writer_model``, every other step to ``checker_model``.
    The SDK reads OPENAI_ORG_ID and OPENAI_PROJECT_ID from the environment, so the account's settings there apply."""

    def __init__(
        self,
        api_key: str,
        *,
        writer_model: str,
        checker_model: str,
        write_effort: str | None = None,
        http_client: Any | None = None,
        timeout: float = 600.0,
        max_retries: int = 2,
        check_timeout: float | None = None,
    ) -> None:
        """``write_effort`` is the reasoning effort of ``Step.WRITE``, one of ``EFFORTS``; None: ``EFFORT``'s. Every
        other step keeps its own. Raises ValueError, before anything is built, for an effort the SDK does not know.

        ``http_client`` is an ``httpx2.AsyncClient`` to send through (a test's mock transport); None: the SDK's own.
        ``timeout`` is in seconds, the longest a call waits for its answer: the SDK's own default, since a writer call
        that thinks at length can take minutes, and a call cut off by it may still be billed. Connecting waits no
        longer than the SDK's own default allows, a few seconds, so an address that cannot be reached fails fast.
        ``max_retries`` is how often the SDK itself retries a call that failed in a way a retry may mend, after its own
        back-off, before the error reaches the caller. ``check_timeout``, when given, is the timeout of every step but
        the writer steps (``WRITER_STEPS``), which keep ``timeout``: a check answers far sooner than a writer."""
        if write_effort is not None and write_effort not in EFFORTS:
            raise ValueError(
                f"the reasoning effort {write_effort!r} is not one the OpenAI SDK knows: {', '.join(sorted(EFFORTS))}"
            )
        self._writer_model = writer_model
        self._checker_model = checker_model
        self._effort = {**EFFORT, Step.WRITE: EFFORT[Step.WRITE] if write_effort is None else write_effort}
        # as the SDK builds its own default (openai/_constants.py): ``timeout`` for each phase but the connection's
        timeouts = openai.Timeout(timeout, connect=openai.DEFAULT_TIMEOUT.connect)
        checks = timeouts if check_timeout is None else openai.Timeout(check_timeout, connect=timeouts.connect)
        self._timeouts = {step: timeouts if step in WRITER_STEPS else checks for step in Step}
        self._client = openai.AsyncOpenAI(
            api_key=api_key, base_url=BASE_URL, timeout=timeouts, max_retries=max_retries, http_client=http_client
        )

    def __repr__(self) -> str:
        return f"OpenAiClient(writer_model={self._writer_model!r}, checker_model={self._checker_model!r})"

    def model_for(self, step: Step) -> str:
        return self._writer_model if step in WRITER_STEPS else self._checker_model

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        """One call to the Responses API. ``AiOutOfQuota`` when the account's or the project's money is used up,
        ``AiRefused`` (carrying the call's usage) when the answer cannot be used, ``AiError`` for any other failure.
        A call that timed out is logged first: OpenAI may bill it, but no usage comes back, so it is not counted."""
        model = self.model_for(step)
        try:
            response = await self._client.responses.parse(
                model=model,
                instructions=instructions,
                input=prompt,
                text_format=schema,  # sent as a JSON schema with strict true
                parse_as=None,  # the SDK does not read the answer: when its own read fails, its error loses the usage
                reasoning={"effort": cast(ReasoningEffort, self._effort[step])},
                timeout=self._timeouts[step],
                max_output_tokens=MAX_OUTPUT.get(step, openai.omit),
                store=False if step is Step.ASK else openai.omit,  # a learner's own words are not kept for retrieval
            )
        except openai.APIError as error:
            if isinstance(error, openai.APITimeoutError):
                log.warning(
                    "the %s call to %s timed out, so it may have been billed without being counted", step, model
                )
            raise _ai_error(error) from None  # the SDK's error is not chained: its message may quote the request
        usage = _usage(response)
        if usage is None:
            log.warning("the %s call to %s states no usage, so it is counted as costing nothing", step, model)
            usage = Usage()
        return Reply(_answer(response, schema, usage), usage, model)

    async def aclose(self) -> None:
        """Close the connections; the client is not usable after this."""
        await self._client.close()


def _usage(response: Response) -> Usage | None:
    """What ``response`` was billed; None when it states no usage."""
    if response.usage is None:
        return None
    return Usage(
        response.usage.input_tokens,
        response.usage.output_tokens,
        response.usage.input_tokens_details.cached_tokens,
    )


def _answer(response: Response, schema: type[T], usage: Usage) -> T:
    """The answer in ``response`` parsed into ``schema``: the first text of the final answer, as the SDK reads it.
    ``AiRefused`` carrying ``usage`` when the response states a status other than "completed" (an answer cut off,
    failed, cancelled or not finished), or its answer is refused, absent or does not fit ``schema``."""
    if response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details is not None else None
        raise AiRefused(f"the answer is incomplete: {reason}", usage)
    if response.status not in (None, "completed"):  # failed, cancelled, or not finished: whatever it holds is not final
        raise AiRefused(f"the response is {response.status}, not completed", usage)
    texts: list[str] = []
    for item in response.output:
        if item.type != "message" or item.phase not in (None, "final_answer"):
            continue
        for part in item.content:
            if part.type == "refusal":
                raise AiRefused("the model refused", usage)
            texts.append(part.text)
    if not texts:
        raise AiRefused("the response holds no answer", usage)
    try:
        return schema.model_validate_json(texts[0])
    except ValidationError:
        raise AiRefused(f"the answer does not fit {schema.__name__}", usage) from None


def _ai_error(error: openai.APIError) -> AiError:
    """``error`` as an ``AiError`` named by its class and, for an error status, the status and the error's ``code``
    and ``param`` when OpenAI gives them: they say why a request was refused, such as the parameter it refused, and
    unlike the error's message they never quote the request. None carries a usage: an error status or a call that got
    no answer is not billed."""
    name = type(error).__name__
    if isinstance(error, openai.APIStatusError):
        named = [f"{field}: {value}" for field, value in (("code", error.code), ("param", error.param)) if value]
        message = f"{name} {error.status_code}" + (f" ({', '.join(named)})" if named else "")
        if error.status_code == 429 and error.code == "insufficient_quota":
            return AiOutOfQuota(message)
        return AiError(message, retryable=error.status_code in _RETRYABLE_STATUSES or error.status_code >= 500)
    never_sent = isinstance(error.__cause__, httpx2.ConnectError | httpx2.ConnectTimeout)
    return AiError(name, retryable=isinstance(error, openai.APIConnectionError), maybe_billed=not never_sent)
