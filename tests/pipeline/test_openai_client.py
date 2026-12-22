"""The OpenAI adapter, through a mock transport: the request it sends, how it reads the reply and how it maps the SDK's
errors. No test reaches the network and the key is made up. The canned bodies are built from the SDK's own response
types, so their shape is the one the SDK reads."""

import json
import logging
import traceback

import httpx2
import openai
import pytest
from openai.lib._pydantic import to_strict_json_schema
from openai.types import ErrorObject
from openai.types.responses import (
    Response,
    ResponseOutputMessage,
    ResponseOutputRefusal,
    ResponseOutputText,
    ResponseReasoningItem,
    ResponseUsage,
)
from openai.types.responses.response_usage import InputTokensDetails, OutputTokensDetails
from pydantic import BaseModel

from coach.ai.api import AiError, AiOutOfQuota, AiRefused, Step, Usage
from coach.ai.openai_client import BASE_URL, EFFORT, EFFORTS, OpenAiClient
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.checks import Flags, Sense
from coach.pipeline.screen import TopicVerdict

KEY = "sk-test-SECRET"


class Note(BaseModel):
    text: str


BILLED = ResponseUsage(
    input_tokens=120,
    input_tokens_details=InputTokensDetails(cached_tokens=100, cache_write_tokens=0),
    output_tokens=45,
    output_tokens_details=OutputTokensDetails(reasoning_tokens=30),
    total_tokens=165,
)
THOUGHT = ResponseReasoningItem(id="rs_1", type="reasoning", summary=[])


def message(*content, status="completed") -> ResponseOutputMessage:
    return ResponseOutputMessage(id="msg_1", type="message", role="assistant", status=status, content=list(content))


def text(value: str) -> ResponseOutputText:
    return ResponseOutputText(type="output_text", text=value, annotations=[])


def answer(*output, status="completed", incomplete_details=None, usage=BILLED) -> httpx2.Response:
    """A 200 of the Responses API holding ``output`` and billed ``usage``. It names the dated model the API answers
    with, not the one asked for."""
    response = Response(
        id="resp_1",
        object="response",
        created_at=1765238400,
        model="writer-x-2026-12-01",
        status=status,
        incomplete_details=incomplete_details,
        output=list(output),
        parallel_tool_calls=True,
        tool_choice="auto",
        tools=[],
        usage=usage,
    )
    return httpx2.Response(200, json=response.to_dict(mode="json"))


def failure(
    status: int, kind: str, code: str | None, message: str = "something went wrong", param: str | None = None
) -> httpx2.Response:
    error = ErrorObject(message=message, type=kind, param=param, code=code)
    return httpx2.Response(status, json={"error": error.to_dict(mode="json")})


@pytest.fixture
async def serve():
    """``serve(*answers, **options)``: a client built with ``options`` too, and the list of the requests it sent. A
    mock transport records each request and answers it with the next of ``answers``, raising it when it is an
    exception. The SDK makes no retry, so no test waits on its back-off. Every client is closed after the test."""
    clients = []

    def serve(*answers, **options):
        requests = []

        def handle(request):
            requests.append(request)
            reply = answers[len(requests) - 1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        http = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
        client = OpenAiClient(
            KEY, writer_model="writer-x", checker_model="checker-y", http_client=http, max_retries=0, **options
        )
        clients.append(client)
        return client, requests

    yield serve
    for client in clients:
        await client.aclose()


async def test_a_write_call_goes_to_the_writer_model_with_a_strict_schema(serve):
    client, requests = serve(answer(message(text('{"text": "hello"}'))))
    await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    [request] = requests
    body = json.loads(request.content)
    assert request.method == "POST" and request.url.path.endswith("/responses")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert body["model"] == "writer-x"
    assert body["instructions"] == "Write a note." and body["input"] == "About cats."
    assert body["reasoning"] == {"effort": EFFORT[Step.WRITE]}
    output_format = body["text"]["format"]
    assert (
        output_format["type"] == "json_schema" and output_format["strict"] is True and output_format["name"] == "Note"
    )
    schema = output_format["schema"]
    assert schema["properties"]["text"]["type"] == "string"
    assert schema["required"] == ["text"] and schema["additionalProperties"] is False


async def test_the_explanation_checker_s_reply_is_a_strict_schema_with_its_nullable_fields_required(serve):
    client, requests = serve(answer(message(text('{"flags": [], "translation": null, "gloss": "Here it means x."}'))))
    reply = await client.ask(Step.EXPLAIN, "Check it.", "An exercise.", Flags)
    assert reply.parsed == Flags(flags=[], translation=None, gloss="Here it means x.")
    output_format = json.loads(requests[0].content)["text"]["format"]
    schema = output_format["schema"]
    assert output_format["strict"] is True and schema["additionalProperties"] is False
    assert schema["required"] == ["flags", "translation", "gloss"]
    for field in ("translation", "gloss"):
        assert schema["properties"][field]["anyOf"] == [{"type": "string"}, {"type": "null"}], field
    flag = schema["$defs"]["Flag"]
    assert flag["required"] == ["option", "lang", "problem"] and flag["additionalProperties"] is False


def test_the_writer_s_unfit_is_nullable_and_required_in_the_strict_schema():
    """Strict structured output takes no optional field: the SDK's own strict schema of the draft keeps ``unfit``
    required, nullable, and with no default, though pydantic gives it one so that a stored draft without it reads."""
    schema = to_strict_json_schema(CandidateDraft)
    assert schema["required"] == list(CandidateDraft.model_fields) and schema["required"][-1] == "unfit"
    assert schema["properties"]["unfit"] == {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Unfit"}
    assert schema["additionalProperties"] is False
    for model in (Sense, TopicVerdict):  # the new checks' replies: every field required, forced nullable
        strict = to_strict_json_schema(model)
        assert strict["required"] == list(model.model_fields) and strict["additionalProperties"] is False
    assert to_strict_json_schema(Sense)["properties"]["forced"]["anyOf"] == [{"type": "string"}, {"type": "null"}]


async def test_the_draft_is_asked_for_with_unfit_and_read_back_with_it(serve):
    reply_text = (
        '{"sentence": "", "full_sentence": "", "options": [], "translation_ru": null, "gloss": null,'
        ' "unfit": "The topic is a bus timetable."}'
    )
    client, requests = serve(answer(message(text(reply_text))))
    reply = await client.ask(Step.WRITE, "Write it.", "An order.", CandidateDraft)
    assert reply.parsed.unfit == "The topic is a bus timetable."
    schema = json.loads(requests[0].content)["text"]["format"]["schema"]
    assert "unfit" in schema["required"] and "default" not in schema["properties"]["unfit"]


async def test_a_check_call_goes_to_the_checker_model(serve):
    client, requests = serve(answer(message(text('{"text": "fine"}'))))
    await client.ask(Step.SOLVE, "Solve it.", "One plus one.", Note)
    body = json.loads(requests[0].content)
    assert body["model"] == "checker-y"
    assert body["reasoning"] == {"effort": EFFORT[Step.SOLVE]}
    assert [step for step in Step if client.model_for(step) == "writer-x"] == [Step.DRAFT, Step.WRITE]
    assert dict(EFFORT) == {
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
    assert set(EFFORT) == set(Step)  # every step, so that no call asks for an effort no one chose


async def test_the_write_step_uses_the_effort_it_was_given_and_other_steps_keep_theirs(serve):
    client, requests = serve(*[answer(message(text('{"text": "hello"}'))) for _ in Step], write_effort="low")
    for step in Step:
        await client.ask(step, "Do it.", "Now.", Note)
    sent = {step: json.loads(request.content)["reasoning"] for step, request in zip(Step, requests, strict=True)}
    assert sent == {step: {"effort": "low" if step is Step.WRITE else EFFORT[step]} for step in Step}
    assert EFFORT[Step.WRITE] == "medium"  # left as it was, for a client built without an effort of its own


@pytest.mark.parametrize("effort", ["extreme", "", "Medium"])
def test_an_effort_the_sdk_does_not_know_is_refused(effort):
    with pytest.raises(ValueError, match=repr(effort)):
        OpenAiClient(KEY, writer_model="writer-x", checker_model="checker-y", write_effort=effort)


def test_the_efforts_are_the_sdk_s_and_hold_every_step_s_own():
    assert EFFORTS and all(isinstance(effort, str) for effort in EFFORTS)
    assert {"low", "medium", "high"} <= EFFORTS
    assert set(EFFORT.values()) <= EFFORTS  # an SDK that dropped one of them fails here, not at a paid call


async def test_the_reply_is_parsed_and_its_usage_mapped(serve):
    client, _ = serve(answer(THOUGHT, message(text('{"text": "hello"}'))))
    reply = await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert reply.parsed == Note(text="hello")
    assert reply.usage == Usage(120, 45, cached_tokens=100)
    assert reply.model == "writer-x"  # the model asked for, which has a price, not the dated name the API answered


async def test_a_reply_that_states_no_usage_is_kept_counted_as_none_and_logged(serve, caplog):
    client, _ = serve(answer(message(text('{"text": "hello"}')), usage=None))
    with caplog.at_level(logging.WARNING, logger="coach.ai.openai_client"):
        reply = await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert reply.parsed == Note(text="hello") and reply.usage == Usage()
    assert [(r.levelno, r.getMessage()) for r in caplog.records if r.name == "coach.ai.openai_client"] == [
        (logging.WARNING, "the write call to writer-x states no usage, so it is counted as costing nothing")
    ]


async def test_the_request_goes_to_openai_whatever_the_environment_names(serve, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://elsewhere.example/v1")
    client, requests = serve(answer(message(text('{"text": "hello"}'))))
    await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert str(requests[0].url) == f"{BASE_URL}/responses"
    assert requests[0].url.host == "api.openai.com"


async def test_the_connect_timeout_is_short_and_the_read_timeout_long(serve):
    client, requests = serve(answer(message(text('{"text": "hello"}'))))
    await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    timeout = requests[0].extensions["timeout"]
    assert timeout["read"] == 600.0  # a long writer call is not cut off at two minutes
    assert requests[0].headers["x-stainless-read-timeout"] == "600.0"
    assert timeout["connect"] == openai.DEFAULT_TIMEOUT.connect <= 10  # an unreachable host fails within seconds


async def test_the_checks_may_wait_less_than_the_writer(serve):
    reply = answer(message(text('{"text": "hello"}')))
    client, requests = serve(reply, reply, reply, timeout=300.0, check_timeout=180.0)
    await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    await client.ask(Step.SOLVE, "Solve it.", "About cats.", Note)
    await client.ask(Step.DRAFT, "Draft notes.", "About cats.", Note)
    reads = [request.extensions["timeout"]["read"] for request in requests]
    assert reads == [300.0, 180.0, 300.0]  # the writer steps wait for the writer's timeout, every other the checks'
    assert all(r.extensions["timeout"]["connect"] == openai.DEFAULT_TIMEOUT.connect for r in requests)


async def test_a_bad_request_is_an_error_that_a_retry_would_not_mend(serve):
    client, _ = serve(failure(400, "invalid_request_error", None))
    with pytest.raises(AiError) as raised:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    error = raised.value
    assert type(error) is AiError and error.retryable is False and error.usage is None
    assert str(error) == "BadRequestError 400"


async def test_a_refused_request_names_the_error_s_code_and_param(serve):
    client, _ = serve(
        failure(400, "invalid_request_error", "unsupported_value", "Unsupported value: 'medium'.", "reasoning.effort"),
        failure(404, "invalid_request_error", "model_not_found", "The model does not exist.", None),
        failure(400, "invalid_request_error", None, "Invalid schema.", "text.format.schema"),
    )
    errors = []
    for _ in range(3):
        with pytest.raises(AiError) as raised:
            await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
        errors.append(str(raised.value))
    assert errors == [
        "BadRequestError 400 (code: unsupported_value, param: reasoning.effort)",
        "NotFoundError 404 (code: model_not_found)",
        "BadRequestError 400 (param: text.format.schema)",
    ]
    assert not any(said in error for error in errors for said in ("Unsupported", "does not exist", "Invalid"))


async def test_a_server_error_is_retryable(serve):
    client, _ = serve(failure(500, "server_error", None))
    with pytest.raises(AiError) as raised:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    error = raised.value
    assert type(error) is AiError and error.retryable is True and error.usage is None
    assert str(error) == "InternalServerError 500"


@pytest.mark.parametrize(
    ("failing", "name"),
    [
        (httpx2.ConnectError("connection refused"), "APIConnectionError"),
        (httpx2.ReadTimeout("timed out"), "APITimeoutError"),
    ],
    ids=["a lost connection", "a timeout"],
)
async def test_a_call_with_no_answer_is_retryable(serve, failing, name):
    client, _ = serve(failing)
    with pytest.raises(AiError) as raised:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    error = raised.value
    assert type(error) is AiError and error.retryable is True and error.usage is None
    assert str(error) == name


async def test_a_timeout_is_logged_as_maybe_billed_and_not_counted(serve, caplog):
    client, _ = serve(httpx2.ReadTimeout("timed out"), httpx2.ConnectError("connection refused"))
    with caplog.at_level(logging.WARNING, logger="coach.ai.openai_client"):
        with pytest.raises(AiError, match="APITimeoutError"):
            await client.ask(Step.SOLVE, "Solve it.", "One plus one.", Note)
        with pytest.raises(AiError, match="APIConnectionError"):  # a call that never reached OpenAI is not billed
            await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert [(r.levelno, r.getMessage()) for r in caplog.records if r.name == "coach.ai.openai_client"] == [
        (logging.WARNING, "the solve call to checker-y timed out, so it may have been billed without being counted")
    ]


async def test_a_rate_limit_is_retryable_and_an_exhausted_quota_is_its_own_error(serve):
    client, _ = serve(
        failure(429, "requests", "rate_limit_exceeded"),
        failure(429, "insufficient_quota", "insufficient_quota"),
    )
    with pytest.raises(AiError) as limited:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert not isinstance(limited.value, AiOutOfQuota) and limited.value.retryable is True
    with pytest.raises(AiOutOfQuota) as broke:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert broke.value.retryable is False and broke.value.usage is None


@pytest.mark.parametrize(
    "billed",
    [
        answer(message(ResponseOutputRefusal(type="refusal", refusal="I cannot help with that."))),
        answer(THOUGHT),
        answer(THOUGHT, message(text("Here is a note: hello"))),
        answer(
            THOUGHT,
            message(text('{"text": "hel'), status="incomplete"),
            status="incomplete",
            incomplete_details={"reason": "max_output_tokens"},
        ),
        answer(
            message(text('{"text": "hello"}'), status="incomplete"),
            status="incomplete",
            incomplete_details={"reason": "content_filter"},
        ),
    ],
    ids=[
        "a refusal",
        "no answer",
        "an answer that does not fit the schema",
        "a cut-off answer",
        "an answer the filter stopped, whole as it may look",
    ],
)
async def test_a_refusal_or_an_empty_answer_is_a_refusal(serve, billed):
    client, _ = serve(billed)
    with pytest.raises(AiRefused) as raised:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert raised.value.usage == Usage(120, 45, cached_tokens=100)  # the call was billed, so the meter charges it


@pytest.mark.parametrize("status", ["failed", "cancelled", "queued", "in_progress"])
async def test_an_answer_that_is_not_completed_is_a_refusal_whole_as_it_may_look(serve, status):
    client, _ = serve(answer(THOUGHT, message(text('{"text": "hello"}')), status=status))
    with pytest.raises(AiRefused, match=status) as raised:
        await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert raised.value.usage == Usage(120, 45, cached_tokens=100)


async def test_an_answer_that_states_no_status_is_read(serve):
    client, _ = serve(answer(message(text('{"text": "hello"}')), status=None))
    reply = await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
    assert reply.parsed == Note(text="hello")


async def test_the_key_is_in_no_error_and_no_repr(serve):
    quoted = f"Incorrect API key provided: {KEY}."  # the worst case: an answer that quotes the key back in full
    client, _ = serve(
        failure(401, "invalid_request_error", "invalid_api_key", quoted),
        failure(429, "insufficient_quota", "insufficient_quota", quoted),
        failure(400, "invalid_request_error", None, quoted),
        failure(400, "invalid_request_error", "invalid_value", quoted, "input"),
        httpx2.ConnectError(quoted),
    )
    errors = []
    for _ in range(5):
        with pytest.raises(AiError) as raised:
            await client.ask(Step.WRITE, "Write a note.", "About cats.", Note)
        errors.append(raised.value)
    assert [str(error) for error in errors] == [
        "AuthenticationError 401 (code: invalid_api_key)",
        "RateLimitError 429 (code: insufficient_quota)",
        "BadRequestError 400",
        "BadRequestError 400 (code: invalid_value, param: input)",
        "APIConnectionError",
    ]
    for error in errors:
        assert KEY not in str(error) and KEY not in repr(error)
        assert KEY not in "".join(traceback.format_exception(error))  # what a log line of the error prints
    assert KEY not in repr(client)


async def test_closing_the_client_closes_its_connections():
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda request: httpx2.Response(500)))
    client = OpenAiClient(KEY, writer_model="writer-x", checker_model="checker-y", http_client=http)
    await client.aclose()
    assert http.is_closed


async def test_only_a_learner_s_question_has_its_output_capped_and_is_not_stored(serve):
    """One answer to a learner cannot cost many times the usual; the pipeline's requests stay as they were."""
    client, requests = serve(*[answer(message(text('{"text": "hello"}'))) for _ in Step])
    for step in Step:
        await client.ask(step, "Do it.", "Now.", Note)
    caps = {step: json.loads(r.content).get("max_output_tokens") for step, r in zip(Step, requests, strict=True)}
    assert caps == {step: 2_000 if step is Step.ASK else None for step in Step}
    stored = {step: json.loads(r.content).get("store", "not sent") for step, r in zip(Step, requests, strict=True)}
    assert stored == {step: False if step is Step.ASK else "not sent" for step in Step}


@pytest.mark.parametrize(
    "error, maybe",
    [
        (httpx2.ConnectError("refused"), False),
        (httpx2.ConnectTimeout("slow"), False),
        (httpx2.ReadTimeout("slow"), True),
        (httpx2.RemoteProtocolError("cut"), True),
    ],
)
async def test_an_error_says_whether_the_call_may_have_been_billed(serve, error, maybe):
    client, _ = serve(error)
    with pytest.raises(AiError) as raised:
        await client.ask(Step.ASK, "Do it.", "Now.", Note)
    assert raised.value.maybe_billed is maybe
