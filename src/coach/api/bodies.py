"""What the app may send. A body with a field that is not here, with a value of another type or with a null where the
contract has none is a bad one."""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from coach.engine.rules import QUESTIONS_PER_DAY

_MOST_OPTIONS, _MOST_TILES = 8, 32  # far more than any question has; the flows take 8 and 9 for what is no option
INT, BIGINT = 2**31 - 1, 2**63 - 1


def _offered(questions: int) -> int:
    """Questions a day as he may choose them. A ``Literal`` of the numbers takes true and 1.0 for 1."""
    if questions not in QUESTIONS_PER_DAY:
        raise ValueError("no such number of questions a day")
    return questions


def _said(it: bool) -> bool:
    """A thing that is said with true or not at all."""
    if not it:
        raise ValueError("a field is left out, not false")
    return it


Ui = Literal["ru", "en"]
Zone = Annotated[str, Field(min_length=1, max_length=64)]
Name = Annotated[str, Field(min_length=1, max_length=64)]  # of an interest, a language or a level
Option = Annotated[int, Field(ge=0, lt=_MOST_OPTIONS)]
Said = Annotated[bool, AfterValidator(_said)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Nothing(Body):
    """A request that says all in its path."""


class _Partly(Body):
    """A body whose fields may each be left out, which is not the same as a null."""

    @model_validator(mode="after")
    def _no_nulls(self) -> Self:
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("a field is left out, not null")
        return self


class SignIn(_Partly):
    ui: Ui
    zone: Zone
    code: Annotated[str, Field(max_length=64)] | None = None


class Language(Body):
    language: Name


class Interests(Body):
    interests: Annotated[list[Name], Field(min_length=1, max_length=64)]


class Level(Body):
    level: Name


class TestAnswer(Body):
    __test__ = False  # stops pytest collecting the class in test modules

    run: Annotated[int, Field(ge=1, le=BIGINT)]
    n: Annotated[int, Field(ge=1, le=INT)]
    option: Option | None  # null: "I don't know"


class TestLeave(Body):
    __test__ = False

    run: Annotated[int, Field(ge=1, le=BIGINT)]


class Answer(_Partly):
    """One of the three."""

    option: Option | None = None
    built: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1, max_length=_MOST_TILES)] | None = None
    dont_know: Said | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if len(self.model_fields_set) != 1:
            raise ValueError("an answer is one of the three")
        return self


class Act(Body):
    act: Annotated[str, Field(min_length=1, max_length=64)]  # a button's callback data


class Settings(_Partly):
    ui: Ui | None = None
    explain: Ui | None = None
    sound: bool | None = None
    questions: Annotated[int, AfterValidator(_offered)] | None = None
    time: Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")] | None = None
    zone: Zone | None = None
    interests: Annotated[list[Name], Field(min_length=1, max_length=64)] | None = None
    paused: bool | None = None
    first: Said | None = None


class Review(Body):
    due_day: Annotated[int, Field(ge=0, le=INT)]
    known: bool
