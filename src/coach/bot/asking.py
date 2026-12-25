"""The desk that answers learners' questions to the coach, in the bot's own process: it asks the AI in a background
task, after the learner's transaction has committed, so neither his row nor Telegram's update waits for the answer.

**Off by default.** ``open_desk`` builds the desk, and with it the one OpenAI client, only when the settings switch it
on; ``desk_off`` says why not.

**Money.** Every UTC day has a ``Meter`` of its own, limited to ``ask_tokens`` less what ``coach.ai_spend`` already
holds for the day's run ``ask-YYYY-MM-DD``. The meter holds ``RESERVE`` tokens for a call while it is in flight and
starts no call that could cross the limit, so questions side by side cannot pass it together. A call whose cost nobody
will tell (it ran out of time, the connection broke, or the shutdown cut it off) is counted as the whole reserve: a slow day at
OpenAI cannot spend past the limit unseen. The bot runs as one process; two at once would each keep to the limit alone."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, TypeVar

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from coach.ai.api import MAX_OUTPUT, Ai, AiError, Reply, Step, T, Usage
from coach.ai.ask_prompt import AskAnswer, instructions
from coach.ai.meter import RESERVE, BudgetReached, Meter, Spend
from coach.ai.prices import PRICES
from coach.bot.sender import Sender
from coach.flow import ask
from coach.flow.ask import Outcome, Question
from coach.flow.out import Send
from coach.settings import Settings
from coach.store import asks
from coach.store.content import ContentCache
from coach.store.db import Conn, Pool
from coach.store.learners import by_id_tx
from coach.store.pipeline import record_spend

log = logging.getLogger(__name__)
R = TypeVar("R")

TIMEOUT = 20.0  # seconds an answer may take
# The shutdown, in seconds; its place in the whole process's shutdown is in ``coach.web.app``.
SHUTDOWN_GRACE = 1.5  # the answers in hand may still take this long, before their calls are given up
SHUTDOWN_SETTLE = 1.5  # to record and send what is left after that
SHUTDOWN_CANCEL = 0.5  # for what is still running to stop once it is cancelled; then it is left behind
TYPING_EVERY = 4.0  # seconds: Telegram shows "typing" for 5
UNKNOWN = Usage(
    RESERVE[Step.ASK] - MAX_OUTPUT[Step.ASK], MAX_OUTPUT[Step.ASK]
)  # what a call of unknown cost is counted as


def run_name(day: date) -> str:
    """The name the spend of the UTC day ``day`` is stored under."""
    return f"ask-{day.isoformat()}"


class _Bounded:
    """An ``Ai`` whose calls end within ``timeout`` seconds, or at once on ``give_up``, and always say what they are to
    be counted as."""

    def __init__(self, ai: Ai, timeout: float) -> None:
        self._ai, self._timeout = ai, timeout
        self._calls: set[asyncio.Task[Any]] = set()

    def model_for(self, step: Step) -> str:
        return self._ai.model_for(step)

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        call = asyncio.create_task(self._ai.ask(step, instructions, prompt, schema))
        self._calls.add(call)
        try:
            await asyncio.wait({call}, timeout=self._timeout)
        finally:
            self._calls.discard(call)
            unfinished = not call.done()
            if unfinished:
                call.cancel()
        if unfinished or call.cancelled():
            raise AiError("no answer in time", retryable=True, usage=UNKNOWN)
        error = call.exception()
        if isinstance(error, AiError):
            if error.maybe_billed or (error.usage is not None and not _tokens(error.usage)):
                error.usage = UNKNOWN
            raise error
        if isinstance(error, Exception):  # after an answer arrived, for all we know; its text may quote the request
            raise AiError(f"the client raised {type(error).__name__}", retryable=False, usage=UNKNOWN)
        reply = call.result()
        return reply if _tokens(reply.usage) else Reply(reply.parsed, UNKNOWN, reply.model)

    def give_up(self) -> None:
        for call in self._calls:
            call.cancel()


async def _caught(work: Awaitable[R]) -> R | Exception:
    """``work``'s result, or the exception it raised; a cancellation goes on."""
    [ended] = await asyncio.gather(work, return_exceptions=True)
    if isinstance(ended, BaseException) and not isinstance(ended, Exception):
        raise ended
    return ended


def _tokens(usage: Usage) -> int:
    return usage.input_tokens + usage.output_tokens


class Desk:
    """See the module's docstring. ``ask.Limits`` is how the flow sees it."""

    def __init__(
        self,
        ai: Ai,
        pool: Pool,
        contents: ContentCache,
        sender: Sender,
        clock: Callable[[], datetime],
        *,
        tokens: int,
        per_day: int,
        timeout: float = TIMEOUT,
    ) -> None:
        self._client, self._ai = ai, _Bounded(ai, timeout)
        self._pool, self._contents, self._sender, self._clock = pool, contents, sender, clock
        self._limit_tokens, self._per_day = tokens, per_day
        self._meters: dict[date, Meter] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def per_day(self) -> int:
        return self._per_day

    async def can_answer(self, conn: Conn, now: datetime) -> bool:
        """Whether the shared tokens of ``now``'s UTC day allow one more call beside those in flight. Nothing is held:
        the call itself is checked again."""
        meter = await self._meter(conn, now.astimezone(UTC).date())
        try:
            meter.afford({Step.ASK: 1})
        except BudgetReached as reached:
            log.info("no question is taken: %s", reached)
            return False
        return True

    def answer(self, bot: Bot, question: Question) -> None:
        """Answer ``question``, which ``can_answer`` allowed and whose transaction has committed, in the background."""
        task = asyncio.create_task(self._answer(bot, question))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def join(self) -> None:
        """Wait until every question in hand is answered."""
        while self._tasks:
            await asyncio.wait(set(self._tasks))

    async def aclose(self) -> None:
        """Give the questions in hand ``SHUTDOWN_GRACE`` to be answered, then give up their calls, so that each learner
        still waiting is told it did not work; and close the client."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=SHUTDOWN_GRACE)
        self._ai.give_up()
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=SHUTDOWN_SETTLE)
        left = set(self._tasks)
        for task in left:
            task.cancel()
        if left:
            await asyncio.wait(left, timeout=SHUTDOWN_CANCEL)
        aclose = getattr(self._client, "aclose", None)
        if aclose is not None:
            await aclose()

    async def _meter(self, conn: Conn, day: date) -> Meter:
        """The meter of the UTC day ``day``. A new one starts from what the day has used already: its spend, and a
        reserve for each question a process that died left without an end. Read on the caller's connection: taking a
        second one from the pool inside a transaction could wait for ever."""
        meter = self._meters.get(day)
        if meter is not None:
            return meter
        begins = datetime.combine(day, time(), UTC)
        used = await asks.spent(conn, run_name(day))
        used += RESERVE[Step.ASK] * await asks.left_asked(conn, begins, begins + timedelta(days=1))

        async def on_spend(spend: Spend) -> None:
            """A row that cannot be written costs him no answer; this process still counts the call."""
            written = await _caught(self._record(run_name(day), spend))
            if isinstance(written, Exception):
                log.error(
                    "a call of %s is missing from coach.ai_spend, %s: %s input and %s output tokens of %s",
                    run_name(day),
                    type(written).__name__,
                    spend.usage.input_tokens,
                    spend.usage.output_tokens,
                    spend.model,
                )

        if day not in self._meters:  # not made by another question while this one read
            left = max(0, self._limit_tokens - used)
            self._meters = {d: m for d, m in self._meters.items() if d >= day - timedelta(days=1)}
            self._meters[day] = Meter(self._ai, on_spend=on_spend, limit_tokens=left, reserve=RESERVE)
        return self._meters[day]

    async def _answer(self, bot: Bot, question: Question) -> None:
        """Ask, record and tell him. Errors are logged by their class alone: their text may quote what he typed."""
        outcome = await self._typing_while(bot, question.chat_id, self._ask(question))
        arrived = False
        try:
            out = await _caught(self._settle(question, outcome))
            if out is None:
                return
            if isinstance(out, Exception):
                log.error("the end of question %s was not recorded: %s", question.id, type(out).__name__)
                out = ask.failed(question)
            sent = await _caught(self._sender.send(bot, question.chat_id, question.learner_id, out))
            if isinstance(sent, Exception):
                log.error("the answer to question %s was not sent: %s", question.id, type(sent).__name__)
            else:
                arrived = sent
        finally:  # a shutdown that cancels this task comes here too: he has seen nothing, so it does not count
            if not arrived:
                await self._undelivered(question)

    async def _settle(self, question: Question, outcome: Outcome) -> Send | None:
        async with by_id_tx(self._pool, self._contents, question.learner_id, self._clock()) as tx:
            if tx is None:  # he deleted his data meanwhile: nothing is recorded or said
                return None
            return await ask.settle(tx, self, question, outcome)

    async def _undelivered(self, question: Question) -> None:
        async def mark() -> None:
            async with self._pool.connection() as conn:
                await asks.undelivered(conn, question.id)

        marked = await _caught(mark())
        if isinstance(marked, Exception):
            log.error("question %s still counts, though he got no answer: %s", question.id, type(marked).__name__)

    async def _record(self, run: str, spend: Spend) -> None:
        async with self._pool.connection() as conn:
            await record_spend(conn, run, spend, self._clock())

    async def _ask(self, question: Question) -> Outcome:
        meter = self._meters[question.at.astimezone(UTC).date()]
        reply = await _caught(meter.ask(Step.ASK, instructions(question.lang), question.prompt, AskAnswer))
        if isinstance(reply, AiError | BudgetReached):  # their messages never quote the request
            log.warning("question %s failed: %s", question.id, reply)
            if isinstance(reply, BudgetReached):
                return Outcome(None, None, Usage(), called=False)
            return _outcome(None, None, reply.usage or Usage())
        if isinstance(reply, Exception):
            log.error("question %s failed: %s", question.id, type(reply).__name__)
            return Outcome(None, None, Usage())
        answer = reply.parsed.answer.strip()
        if not reply.parsed.on_topic:
            return _outcome(False, None, reply.usage)
        if not answer:
            log.warning("question %s failed: an empty answer", question.id)
            return _outcome(None, None, reply.usage)
        return _outcome(True, answer, reply.usage)

    async def _typing_while(self, bot: Bot, chat_id: int, work: Coroutine[Any, Any, Outcome]) -> Outcome:
        """``work``'s result, with Telegram showing him that the bot is typing meanwhile."""

        async def typing() -> None:
            with contextlib.suppress(TelegramAPIError):
                while True:
                    await bot.send_chat_action(chat_id, "typing")
                    await asyncio.sleep(TYPING_EVERY)

        shown = asyncio.create_task(typing())
        try:
            return await work
        finally:
            shown.cancel()
            await asyncio.gather(shown, return_exceptions=True)


def _outcome(on_topic: bool | None, answer: str | None, usage: Usage) -> Outcome:
    """How a call that was made ended; one counted as ``UNKNOWN`` has no known cost."""
    return Outcome(on_topic, answer, usage, billed=usage is not UNKNOWN)


def desk_off(settings: Settings) -> str | None:
    """Why learners cannot ask questions with ``settings``, in one line that names the setting; None when they can."""
    if settings.openai_content_key is None:
        return "COACH_OPENAI_CONTENT_KEY is not set"
    if settings.ask_tokens <= 0:
        return "COACH_ASK_TOKENS is 0"
    if settings.ask_per_day <= 0:
        return "COACH_ASK_PER_DAY is 0"
    if settings.ai_ask_model not in PRICES:
        return (
            f"COACH_AI_ASK_MODEL names the model {settings.ai_ask_model!r}, which has no price in"
            " src/coach/ai/prices.py"
        )
    if settings.ask_tokens < RESERVE[Step.ASK]:
        return f"COACH_ASK_TOKENS is below {RESERVE[Step.ASK]}, what is kept free for one question"
    return None


def open_desk(
    settings: Settings,
    pool: Pool,
    contents: ContentCache,
    sender: Sender,
    clock: Callable[[], datetime],
    *,
    client: Callable[..., Ai] | None = None,
) -> Desk | None:
    """The desk, or None, with one info line that says why, when ``desk_off``; then no client is built and OpenAI's
    library is not even loaded. ``client`` builds the client, called as ``OpenAiClient`` (the default) is."""
    why = desk_off(settings)
    if why is not None:
        log.info("questions to the coach are off: %s", why)
        return None
    assert settings.openai_content_key is not None, "the desk is on only with the key"
    if client is None:
        from coach.ai import openai_client

        client = openai_client.OpenAiClient
    model = settings.ai_ask_model
    ai = client(  # no retry, which could be billed twice; the desk's own TIMEOUT comes first
        settings.openai_content_key, writer_model=model, checker_model=model, timeout=TIMEOUT + 5, max_retries=0
    )
    log.info("questions to the coach are on: %s, %s tokens a day", model, settings.ask_tokens)
    return Desk(ai, pool, contents, sender, clock, tokens=settings.ask_tokens, per_day=settings.ask_per_day)
