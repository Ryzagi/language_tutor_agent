"""The adapter from ``Ai`` to OpenAI's Responses API, and the one module that imports ``openai``. A call asks the step's
model, at the step's reasoning effort, for an answer in the strict JSON schema of the pydantic schema asked for, and
reads back the answer and the tokens it was billed.

The SDK only sends the schema; this module reads the answer itself, so that an answer that arrived and was billed but
cannot be used (a refusal, a cut-off answer, nothing or something that does not fit the schema) still says what it
cost: it is an ``AiRefused`` carrying that usage. The SDK's errors become ``AiError``s whose message names only the
error's class and HTTP status, since the SDK's own message may quote the request."""

import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, cast

import openai
from openai.types.responses import Response
from openai.types.shared import ReasoningEffort
from pydantic import ValidationError

from coach.ai.api import WRITER_STEPS, AiError, AiOutOfQuota, AiRefused, Reply, Step, T, Usage

log = logging.getLogger(__name__)

# OpenAI's production address: the SDK's own default (openai/lib/_client_auth.py, openai 3.66.0). It is passed to the
# SDK explicitly, so an OPENAI_BASE_URL in the environment cannot send the key anywhere else.
BASE_URL = "https://api.openai.com/v1"

# The reasoning effort each step asks for: writing gets more thought than checking.
EFFORT: Mapping[Step, str] = MappingProxyType(
    {
        Step.DRAFT: "medium",
        Step.AUDIT: "medium",
        Step.WRITE: "medium",
        Step.SOLVE: "low",
        Step.PAIRWISE: "low",
        Step.EXPLAIN: "low",
        Step.SAFETY: "low",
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
        http_client: Any | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
    ) -> None:
        """``http_client`` is an ``httpx2.AsyncClient`` to send through (a test's mock transport); None: the SDK's
        own. ``timeout`` is in seconds. ``max_retries`` is how often the SDK itself retries a call that failed in a
        way a retry may mend, after its own back-off, before the error reaches the caller."""
        self._writer_model = writer_model
        self._checker_model = checker_model
        self._client = openai.AsyncOpenAI(
            api_key=api_key, base_url=BASE_URL, timeout=timeout, max_retries=max_retries, http_client=http_client
        )

    def __repr__(self) -> str:
        return f"OpenAiClient(writer_model={self._writer_model!r}, checker_model={self._checker_model!r})"

    def model_for(self, step: Step) -> str:
        return self._writer_model if step in WRITER_STEPS else self._checker_model

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        """One call to the Responses API. ``AiOutOfQuota`` when the account's or the project's money is used up,
        ``AiRefused`` (carrying the call's usage) when the answer cannot be used, ``AiError`` for any other failure."""
        model = self.model_for(step)
        try:
            response = await self._client.responses.parse(
                model=model,
                instructions=instructions,
                input=prompt,
                text_format=schema,  # sent as a JSON schema with strict true
                parse_as=None,  # the SDK does not read the answer: when its own read fails, its error loses the usage
                reasoning={"effort": cast(ReasoningEffort, EFFORT[step])},
            )
        except openai.APIError as error:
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
    ``AiRefused`` carrying ``usage`` when the answer is cut off, refused, absent or does not fit ``schema``."""
    if response.status == "incomplete":
        reason = response.incomplete_details.reason if response.incomplete_details is not None else None
        raise AiRefused(f"the answer is incomplete: {reason}", usage)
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
    """``error`` as an ``AiError`` named by its class and HTTP status only. None carries a usage: an error status or
    a call that got no answer is not billed."""
    name = type(error).__name__
    if isinstance(error, openai.APIStatusError):
        message = f"{name} {error.status_code}"
        if error.status_code == 429 and error.code == "insufficient_quota":
            return AiOutOfQuota(message)
        return AiError(message, retryable=error.status_code in _RETRYABLE_STATUSES or error.status_code >= 500)
    return AiError(name, retryable=isinstance(error, openai.APIConnectionError))
