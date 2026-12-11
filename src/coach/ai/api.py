"""The one interface the content pipeline has to an AI. A call names its step, which picks the model, gives the
instructions and the prompt, and gets back the model's answer parsed into a pydantic schema, with the tokens it used.
Only the adapter to a real provider knows that provider; everything else, the meter included, talks to ``Ai``."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class Step(StrEnum):
    """What a call is for."""

    DRAFT = "draft"
    AUDIT = "audit"
    SCREEN = "screen"  # an own topic, before its first order: may exercises be set in it
    WRITE = "write"
    SENSE = "sense"  # does the sentence make sense by itself, with nothing there only to force the answer
    SOLVE = "solve"
    PAIRWISE = "pairwise"
    EXPLAIN = "explain"
    SAFETY = "safety"


WRITER_STEPS: frozenset[Step] = frozenset({Step.DRAFT, Step.WRITE})  # every other step uses the checker model


@dataclass(frozen=True)
class Usage:
    """The tokens a call used, as they are billed."""

    input_tokens: int = 0
    output_tokens: int = 0  # reasoning tokens included
    cached_tokens: int = 0  # the part of input_tokens served from cache

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cached_tokens + other.cached_tokens,
        )


@dataclass(frozen=True)
class Reply(Generic[T]):
    parsed: T
    usage: Usage
    model: str  # the model that was asked for, not the dated name the provider may answer with


class AiError(Exception):
    """A call that gave no answer. ``retryable`` says whether the same call later might give one; ``usage`` is what
    the call was billed when the provider says so (a refusal and a cut-off answer are billed), None otherwise."""

    def __init__(self, message: str, *, retryable: bool, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.usage = usage


class AiRefused(AiError):
    """The model refused, or gave nothing that fits the schema."""

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message, retryable=False, usage=usage)


class AiOutOfQuota(AiError):
    """The account or the project has no money or quota left."""

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message, retryable=False, usage=usage)


class Ai(Protocol):
    def model_for(self, step: Step) -> str:
        """The model a call of this step would use."""
        ...

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]: ...
