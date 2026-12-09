"""Fake AIs for the pipeline's tests, so that no test reaches a real model."""

from collections import defaultdict, deque
from dataclasses import dataclass

from pydantic import BaseModel

from coach.ai.api import Reply, Step, T, Usage

USAGE = Usage(100, 50)  # what every call of a ScriptedAi uses unless it is given another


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
