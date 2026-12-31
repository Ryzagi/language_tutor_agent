"""The messages the engine's effects bring: a theme passed (§11), the offers of a move down, a level-up check and a
test-out, a level change by its cause (§13, §16) and the plain news of a theme stuck, a hole found, a theme reopened, a
dropped theme's review and the end of the map. The card that ends his day, and the level offer that still stands.

Every theme title goes through ``html.escape``; levels are shown by their labels. Each one is drawn for the learner of
the transaction it is given, in his interface language (``texts.of``), theme titles too."""

import html
from math import ceil
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.content.languages import level_label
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
from coach.engine.level_evidence import too_easy_allowed, too_hard_allowed
from coach.engine.levels import above, below
from coach.engine.notebook import LevelUpCheck, Notebook, Purpose, SideKind, progress_of
from coach.engine.plan import active, effective_questions
from coach.engine.rules import RULES
from coach.engine.streak import close_day
from coach.flow.out import BLUE, Button, Screen, Send
from coach.render import markup, texts
from coach.render.callbacks import Down, Easy, Hard, More, PassChoice, TestOut, Up, Wd
from coach.store.learners import LearnerTx


def _level_changed(cause: str, t: ModuleType) -> str:
    """The message of a level change by ``cause``."""
    messages: dict[str, str] = {
        "check_passed": t.LEVEL_CHECK_PASSED,
        "level_finished": t.LEVEL_FINISHED,
        "move_down": t.LEVEL_MOVED_DOWN,
        "set_level": t.LEVEL_SET,
    }
    return messages[cause]


def _theme_news(effect: ThemeStuck | HoleFound | ThemeReopened | DroppedThemeReview, t: ModuleType) -> str:
    """The message of a piece of plain news about one theme."""
    news: dict[type, str] = {
        ThemeStuck: t.THEME_STUCK,
        HoleFound: t.HOLE_FOUND,
        ThemeReopened: t.THEME_REOPENED,
        DroppedThemeReview: t.DROPPED_THEME_REVIEW,
    }
    return news[type(effect)]


def effect_screen(tx: LearnerTx, effect: Effect, *, cause: str) -> Screen | None:
    """The message ``effect`` brings; None for one the learner is not told about (extras due, the day complete, a
    streak change, a pattern noticed, a focus thread started). ``cause`` picks a level change's message: one of
    "check_passed", "level_finished", "move_down" and "set_level"."""
    t = _texts(tx)
    if isinstance(effect, ThemePassed):
        parts = [t.THEME_PASSED.format(title=_title(tx, effect.theme_id))]
        if effect.next_theme is not None:
            parts.append(t.THEME_PASSED_NEXT.format(title=_title(tx, effect.next_theme)))
        parts.append(t.THEME_PASSED_ASK)
        return Screen(
            "\n\n".join(parts),
            _row(
                Button(t.BUTTON_REPEAT, PassChoice(th=effect.theme_id, v=1).pack()),
                Button(t.BUTTON_DROP, PassChoice(th=effect.theme_id, v=0).pack()),
            ),
        )
    if isinstance(effect, MoveDownOffer):
        to, level = level_label(tx.learner.lang, effect.to), _level(tx)
        return Screen(
            t.MOVE_DOWN_OFFER.format(to=to, level=level),
            _row(
                Button(t.BUTTON_MOVE_DOWN.format(to=to), Down(v=1).pack()),
                Button(t.BUTTON_STAY.format(level=level), Down(v=0).pack()),
            ),
        )
    if isinstance(effect, LevelUpCheckOffer):
        return Screen(
            t.LEVEL_UP_OFFER.format(to=level_label(tx.learner.lang, effect.to)),
            _row(
                Button(t.BUTTON_TAKE_CHECK, Up(v=1).pack()),
                Button(t.BUTTON_NOT_NOW, Up(v=0).pack()),
            ),
        )
    if isinstance(effect, TestOutOffer):
        return Screen(
            t.TEST_OUT_OFFER.format(title=_title(tx, effect.theme_id)),
            _row(
                Button(t.BUTTON_TEST_OUT, TestOut(th=effect.theme_id, v=1).pack()),
                Button(t.BUTTON_NOT_NOW, TestOut(th=effect.theme_id, v=0).pack()),
            ),
        )
    if isinstance(effect, ThemeStuck | HoleFound | ThemeReopened | DroppedThemeReview):
        return Screen(_theme_news(effect, t).format(title=_title(tx, effect.theme_id)))
    if isinstance(effect, LevelChanged):
        return Screen(
            _level_changed(cause, t).format(
                old=level_label(tx.learner.lang, effect.old), new=level_label(tx.learner.lang, effect.new)
            )
        )
    if isinstance(effect, MapFinished):
        return Screen(t.MAP_FINISHED)
    return None


def day_card(tx: LearnerTx, *, words_due: int = 0) -> Screen:
    """The card that ends his day, under its title: the questions done, the extras his mistake still owes, the streak
    and the freezes as they will stand once the day closes (they move only at ``begin_day``); the active theme with the
    highest counter, its bar and the days it still needs at his pace; why new themes come slower at 1 a day when the
    day's question was a review (§16); and when the next question comes. Under it One more (labelled for the extras
    while they are owed), then Too hard and Too easy when the engine allows them, then his words to review when
    ``words_due`` of them are due."""
    nb, t = _nb(tx), _texts(tx)
    today = nb.today
    counts = [t.DAY_CARD_DONE.format(done=today.answered)]
    if today.extras_left > 0:
        counts.append(t.DAY_CARD_EXTRAS_WAITING.format(left=today.extras_left))
    streak = close_day(nb.streak, completed=True, day=nb.day, paused=nb.paused)[0]
    counts.append(t.DAY_CARD_STREAK.format(days=streak.current))
    counts.append(t.DAY_CARD_FREEZES.format(freezes=streak.freezes))
    parts = [t.DAY_CARD_TITLE, "\n".join(counts)]
    themes = active(nb)
    if themes:
        theme_id = max(themes, key=lambda t: progress_of(nb, t).counter)  # the first in plan order on a tie
        p = progress_of(nb, theme_id)
        progress = t.DAY_CARD_PROGRESS.format(
            title=_title(tx, theme_id), bar=markup.bar(p.counter, RULES.pass_at), counter=p.counter, top=RULES.pass_at
        )
        per_day = max(1, today.main_slots // len(themes))
        days = max(RULES.min_answer_days - len(p.answer_days), ceil((RULES.pass_at - p.counter) / per_day))
        parts.append("\n".join([progress, t.DAY_CARD_DAYS_TO_GO.format(days=days)]))
    if effective_questions(nb) == 1 and today.answered > 0 and _review_planned(nb):
        parts.append(t.DAY_CARD_REVIEWS_AT_ONE)
    parts.append(t.DAY_CARD_TOMORROW.format(time=_next_time(tx)))
    more = Button(t.BUTTON_EXTRAS if today.extras_left > 0 else t.BUTTON_ONE_MORE, More().pack(), colour=BLUE)
    level: list[Button] = []
    if too_hard_allowed(nb, tx.content.tmap):
        level.append(Button(t.BUTTON_TOO_HARD, Hard().pack()))
    if too_easy_allowed(nb, tx.content.tmap):
        level.append(Button(t.BUTTON_TOO_EASY, Easy().pack()))
    rows: tuple[tuple[Button, ...], ...] = ((more,), tuple(level)) if level else ((more,),)
    if words_due:
        rows = (*rows, (Button(t.BUTTON_WORDS_DAY_CARD.format(n=words_due), Wd(k="day").pack()),))
    return Screen("\n\n".join(parts), rows)


def standing_offer(tx: LearnerTx) -> list[Send]:
    """The level offers that still stand (``offers``), shown at most once a learner-day."""
    return [] if tx.learner.offer_day >= _nb(tx).day else offers(tx)


def offers(tx: LearnerTx) -> list[Send]:
    """The level offers that still stand: the move down while it is offered, then the level-up check while it is
    offered and its first question is not open. Each is marked shown on his day once Telegram has accepted it."""
    nb = _nb(tx)
    outs: list[Send] = []
    if nb.move_down_offered:
        to = below(nb.level)
        assert to is not None, "no move down is offered at the lowest level"
        outs.append(_offer(tx, MoveDownOffer(to)))
    check_open = nb.today.open is not None and nb.today.open.purpose is Purpose.LEVEL_UP_CHECK
    if nb.level_up_check == LevelUpCheck() and not check_open:
        to = above(nb.level)
        assert to is not None, "no level-up check is offered at the highest level"
        outs.append(_offer(tx, LevelUpCheckOffer(to)))
    return outs


def _offer(tx: LearnerTx, effect: MoveDownOffer | LevelUpCheckOffer) -> Send:
    """The offer's message, marked shown on his day."""
    screen = effect_screen(tx, effect, cause="level_finished")
    assert screen is not None, "an offer always has its message"
    return Send(screen, marks={"offer_day": _nb(tx).day})


def _review_planned(nb: Notebook) -> bool:
    """The day's planned question was a review: its one main slot served an overdue review, or its side slot a review.
    The notebook does not keep an answered question's purpose; these fields tell it."""
    return nb.today.overflow_slots > 0 or (nb.today.side_slots > 0 and nb.recent_side[-1:] == (SideKind.REVIEW,))


def _next_time(tx: LearnerTx) -> str:
    """His next day's boundary on his own clock, as HH:MM."""
    boundary, zone = tx.learner.next_boundary_at, tx.learner.zone
    assert boundary is not None and zone is not None, "a learner past onboarding has a boundary and a zone"
    return boundary.astimezone(ZoneInfo(zone)).strftime("%H:%M")


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "the day's end comes only to a learner with a notebook"
    return tx.nb


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def _title(tx: LearnerTx, theme_id: str) -> str:
    """A theme's title in his interface language, escaped."""
    return html.escape(tx.content.title(theme_id, texts.lang(tx.learner.language_code)))


def _level(tx: LearnerTx) -> str:
    """His level's label."""
    assert tx.nb is not None, "an effect comes only to a learner with a notebook"
    return level_label(tx.learner.lang, tx.nb.level)


def _row(*buttons: Button) -> tuple[tuple[Button, ...], ...]:
    """One row of ``buttons``."""
    return (buttons,)
