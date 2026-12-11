"""Fake AIs for the pipeline's tests, so that no test reaches a real model."""

import asyncio
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from coach.ai.api import Reply, Step, T, Usage
from coach.pipeline.checks import Sense

USAGE = Usage(100, 50)  # what every call of a ScriptedAi uses unless it is given another
SENSIBLE = Sense(natural=True, forced=None, why="")  # the sense checker's answer to a sentence that makes sense


@dataclass(frozen=True)
class Call:
    step: Step
    instructions: str
    prompt: str
    schema: type[BaseModel]


class ScriptedAi:
    """An ``Ai`` for tests: each step answers from its own queue, in order. A queued exception is raised; a call to a
    step whose queue is empty raises an ``AssertionError`` naming the step, and a queued reply that does not fit the
    schema asked for raises a ``TypeError``. Every call is recorded in ``calls``, a failed one too."""

    def __init__(self, usage: Usage = USAGE, model: str = "gpt-5.4") -> None:
        self.usage = usage
        self.model = model
        self.calls: list[Call] = []
        self._queues: defaultdict[Step, deque[BaseModel | Exception]] = defaultdict(deque)

    def push(self, step: Step, *replies: BaseModel | Exception) -> None:
        self._queues[step].extend(replies)

    def model_for(self, step: Step) -> str:
        return self.model

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        self.calls.append(Call(step, instructions, prompt, schema))
        queue = self._queues[step]
        if not queue:
            raise AssertionError(f"an unexpected {step} call: no reply is queued for {step}")
        reply = queue.popleft()
        if isinstance(reply, Exception):
            raise reply
        if not isinstance(reply, schema):
            raise TypeError(f"the {step} call asks for {schema.__name__}, the reply queued is {reply!r}")
        return Reply(reply, self.usage, self.model)


class AnsweringAi:
    """An ``Ai`` for tests whose reply to each call is ``answer(call)``, so that calls made side by side get the same
    replies in whatever order they come; a SENSE call is answered ``sense`` instead, ``SENSIBLE`` by default, unless
    ``sense`` is None. A call gives way to the other tasks once before it is answered, as a call over the network
    would, so calls made side by side interleave; nothing sleeps. An exception answered is raised, and a reply that does
    not fit the schema asked for raises a ``TypeError``. Every call is recorded in ``calls``, a failed one too."""

    def __init__(
        self,
        answer: Callable[[Call], BaseModel | Exception],
        usage: Usage = USAGE,
        model: str = "gpt-5.4",
        sense: BaseModel | Exception | None = SENSIBLE,
    ) -> None:
        self.answer = answer
        self.usage = usage
        self.model = model
        self.sense = sense
        self.calls: list[Call] = []

    def model_for(self, step: Step) -> str:
        return self.model

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        call = Call(step, instructions, prompt, schema)
        self.calls.append(call)
        await asyncio.sleep(0)
        reply = self.sense if step is Step.SENSE and self.sense is not None else self.answer(call)
        if isinstance(reply, Exception):
            raise reply
        if not isinstance(reply, schema):
            raise TypeError(f"the {step} call asks for {schema.__name__}, the reply answered is {reply!r}")
        return Reply(reply, self.usage, self.model)
