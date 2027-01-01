"""The exercises a level test leaves out, although they look like its own questions.

The test takes it that learners two levels below a question mostly cannot answer it. Some exercises they can: one whose
right answer is an older form, written so that in practice the form just taught is not always right, and one whose wrong
options all break rules learned long before. In a test those would place people too high. Every exercise on a topic from
A2 up that looks like one of the test's questions was read for this (2027-01-01); five stand here because another option
could be right as well, or a second reading found them too easy.

``level_test.json`` beside this module holds their numbers by theme. An exercise written later is asked until it is added
there."""

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

_LEFT_OUT: Mapping[str, Sequence[int]] = json.loads(
    Path(__file__).resolve().with_name("level_test.json").read_text(encoding="utf-8")
)


def left_out(themes: Iterable[str]) -> list[str]:
    """The keys of the exercises on ``themes`` that a level test does not ask."""
    return [f"demo-{theme}-{number:02d}" for theme in themes for number in _LEFT_OUT.get(theme, ())]
