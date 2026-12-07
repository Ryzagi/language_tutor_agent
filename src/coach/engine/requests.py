"""The exercise requests the bot serves: the theme of the next main slot, and the request for a main or side slot."""

from collections.abc import Mapping
from types import MappingProxyType

from coach.engine.notebook import AnswerKind, ExerciseRequest, Notebook, Purpose, SideKind, progress_of
from coach.engine.plan import active
from coach.engine.rules import RULES, Rules
from coach.engine.tags import top_tag
from coach.engine.themes import ThemeMap

KIND_FOR: Mapping[Purpose, AnswerKind] = MappingProxyType(
    {
        Purpose.MAIN: AnswerKind.MAIN,
        Purpose.REVIEW: AnswerKind.REVIEW,
        Purpose.SPOT_CHECK: AnswerKind.SPOT_CHECK,
        Purpose.SECOND_CHECK: AnswerKind.SECOND_CHECK,
        Purpose.FOCUS: AnswerKind.FOCUS,
        Purpose.EXTRA: AnswerKind.EXTRA,
        Purpose.ONE_MORE: AnswerKind.ONE_MORE,
        Purpose.TEST_OUT: AnswerKind.TEST_OUT,
        Purpose.LEVEL_UP_CHECK: AnswerKind.LEVEL_UP_CHECK,
    }
)

_SIDE_PURPOSE = {
    SideKind.SECOND_CHECK: Purpose.SECOND_CHECK,
    SideKind.URGENT_CHECK: Purpose.SPOT_CHECK,
    SideKind.PREREQ_CHECK: Purpose.SPOT_CHECK,
    SideKind.SPOT_CHECK: Purpose.SPOT_CHECK,
    SideKind.CONFIRM_CHECK: Purpose.SPOT_CHECK,
    SideKind.REVIEW: Purpose.REVIEW,
}


def next_main_theme(nb: Notebook) -> str | None:
    """The active theme the next main slot serves, taking in turn the active themes not unservable today; each day's
    turn starts one theme further on. None when no active theme is servable today."""
    themes = [theme_id for theme_id in active(nb) if theme_id not in nb.today.unservable]
    if not themes:
        return None
    return themes[(nb.day + nb.today.served_main) % len(themes)]


def main_request(nb: Notebook, tmap: ThemeMap, theme_id: str, rules: Rules = RULES) -> ExerciseRequest:
    """The request for the next main answer on ``theme_id``: the first comes under the rule card; from answer
    ``contrast_from_answer``, every ``contrast_every``-th is a contrast exercise; every ``own_mistake_every``-th that is
    not a contrast prefers his most frequent mistake tag. ``tmap`` is not used."""
    n = progress_of(nb, theme_id).main_answers + 1
    contrast = n >= rules.contrast_from_answer and (n - rules.contrast_from_answer) % rules.contrast_every == 0
    prefer_tag = top_tag(nb) if n % rules.own_mistake_every == 0 and not contrast else None
    return ExerciseRequest(theme_id, Purpose.MAIN, contrast=contrast, prefer_tag=prefer_tag, show_rule_card=n == 1)


def side_request(kind: SideKind, target: str) -> ExerciseRequest:
    """The request for a side slot of ``kind``: ``target`` is the family for a focus slot, else the theme id."""
    if kind is SideKind.FOCUS:
        return ExerciseRequest("", Purpose.FOCUS, family=target, side_kind=kind)
    return ExerciseRequest(target, _SIDE_PURPOSE[kind], side_kind=kind)
