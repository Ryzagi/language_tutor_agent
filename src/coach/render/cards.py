"""The messages the engine's effects bring: a theme passed (§11), the offers of a move down, a level-up check and a
test-out, a level change by its cause (§13, §16) and the plain news of a theme stuck, a hole found, a theme reopened, a
dropped theme's review and the end of the map.

Every theme title goes through ``html.escape``; levels are shown by their labels."""

import html

from coach.engine.effects import (
    DroppedThemeReview,
    Effect,
    HoleFound,
    LevelChanged,
    LevelUpCheckOffer,
    MapFinished,
    MoveDownOffer,
    TestOutOffer,
    ThemePassed,
    ThemeReopened,
    ThemeStuck,
)
from coach.flow.out import Button, Screen
from coach.render import texts_ru
from coach.render.callbacks import Down, PassChoice, TestOut, Up
from coach.store.learners import LearnerTx

_LEVEL_CHANGED = {  # the cause of a level change: its message
    "check_passed": texts_ru.LEVEL_CHECK_PASSED,
    "level_finished": texts_ru.LEVEL_FINISHED,
    "move_down": texts_ru.LEVEL_MOVED_DOWN,
    "set_level": texts_ru.LEVEL_SET,
}
_THEME_NEWS = {
    ThemeStuck: texts_ru.THEME_STUCK,
    HoleFound: texts_ru.HOLE_FOUND,
    ThemeReopened: texts_ru.THEME_REOPENED,
    DroppedThemeReview: texts_ru.DROPPED_THEME_REVIEW,
}


def effect_screen(tx: LearnerTx, effect: Effect, *, cause: str) -> Screen | None:
    """The message ``effect`` brings; None for one the learner is not told about (extras due, the day complete, a
    streak change, a pattern noticed, a focus thread started). ``cause`` picks a level change's message: one of
    "check_passed", "level_finished", "move_down" and "set_level"."""
    if isinstance(effect, ThemePassed):
        parts = [texts_ru.THEME_PASSED.format(title=_title(tx, effect.theme_id))]
        if effect.next_theme is not None:
            parts.append(texts_ru.THEME_PASSED_NEXT.format(title=_title(tx, effect.next_theme)))
        parts.append(texts_ru.THEME_PASSED_ASK)
        return Screen(
            "\n\n".join(parts),
            _row(
                Button(texts_ru.BUTTON_REPEAT, PassChoice(th=effect.theme_id, v=1).pack()),
                Button(texts_ru.BUTTON_DROP, PassChoice(th=effect.theme_id, v=0).pack()),
            ),
        )
    if isinstance(effect, MoveDownOffer):
        to, level = effect.to.label, _level(tx)
        return Screen(
            texts_ru.MOVE_DOWN_OFFER.format(to=to, level=level),
            _row(
                Button(texts_ru.BUTTON_MOVE_DOWN.format(to=to), Down(v=1).pack()),
                Button(texts_ru.BUTTON_STAY.format(level=level), Down(v=0).pack()),
            ),
        )
    if isinstance(effect, LevelUpCheckOffer):
        return Screen(
            texts_ru.LEVEL_UP_OFFER.format(to=effect.to.label),
            _row(
                Button(texts_ru.BUTTON_TAKE_CHECK, Up(v=1).pack()),
                Button(texts_ru.BUTTON_NOT_NOW, Up(v=0).pack()),
            ),
        )
    if isinstance(effect, TestOutOffer):
        return Screen(
            texts_ru.TEST_OUT_OFFER.format(title=_title(tx, effect.theme_id)),
            _row(
                Button(texts_ru.BUTTON_TEST_OUT, TestOut(th=effect.theme_id, v=1).pack()),
                Button(texts_ru.BUTTON_NOT_NOW, TestOut(th=effect.theme_id, v=0).pack()),
            ),
        )
    if isinstance(effect, ThemeStuck | HoleFound | ThemeReopened | DroppedThemeReview):
        return Screen(_THEME_NEWS[type(effect)].format(title=_title(tx, effect.theme_id)))
    if isinstance(effect, LevelChanged):
        return Screen(_LEVEL_CHANGED[cause].format(old=effect.old.label, new=effect.new.label))
    if isinstance(effect, MapFinished):
        return Screen(texts_ru.MAP_FINISHED)
    return None


def _title(tx: LearnerTx, theme_id: str) -> str:
    return html.escape(tx.content.title(theme_id))


def _level(tx: LearnerTx) -> str:
    """His level's label."""
    assert tx.nb is not None, "an effect comes only to a learner with a notebook"
    return tx.nb.level.label


def _row(*buttons: Button) -> tuple[tuple[Button, ...], ...]:
    """One row of ``buttons``."""
    return (buttons,)
