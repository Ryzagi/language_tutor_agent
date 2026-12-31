"""A learner's state as the JSON the app reads, in the shapes of ``app/src/api/types.ts``. Nothing here changes it.

A question says neither which of its options is right nor what theme it is of, nor anything else that gives its answer
away. The one exception is the bot's own: a new theme's rule card, which comes before its first question.

The bot's texts are used as they are, in his interface language. The app has no commands and is no bot, so what names
either is left out (``rich``), and where it shows a line without any markup the tags are too (``plain``)."""

import html
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

from coach.content import tiles
from coach.content.languages import level_label
from coach.content.model import GAMES, GAMES_TOPIC, INTERESTS, Option
from coach.engine import plan as plan_order
from coach.engine.level_evidence import too_easy_allowed, too_hard_allowed
from coach.engine.notebook import PASSED_STATES, Notebook, Outcome, Purpose, ThemeState, progress_of
from coach.engine.rules import RULES
from coach.engine.session import can_one_more, can_test_out, day_completed, next_request
from coach.flow import daily, onboarding, placement, profile, screens
from coach.flow import words as words_flow
from coach.flow.day_line import day_line
from coach.flow.out import BLUE, Screen
from coach.render import exercise as render
from coach.render import markup, texts
from coach.render import words as words_render
from coach.render.callbacks import Easy, Hard, TestOut
from coach.store import stock, words
from coach.store.learners import LearnerTx
from coach.store.placement_runs import Run
from coach.store.stock import SentExercise
from coach.store.words import Word

Json = dict[str, Any]

_TAG = re.compile(r"<[^>]*>")
_STEPS = {  # the steps of the bot's start as the app names them; every other one is behind the start
    "greeting": "language",
    "language": "language",
    "interests": "interests",
    "level": "level",
    "declared": "level",
    "placement": "test",
}
_PURPOSES = {
    Purpose.MAIN: "main",
    Purpose.EXTRA: "extra",
    Purpose.ONE_MORE: "one_more",
    Purpose.REVIEW: "review",
    Purpose.SPOT_CHECK: "check",
    Purpose.SECOND_CHECK: "check",
    Purpose.FOCUS: "check",
    Purpose.TEST_OUT: "test_out",
    Purpose.LEVEL_UP_CHECK: "level_check",
}
_BUILD = "build"  # the kind of a question whose sentence he builds from words


@dataclass(frozen=True)
class Place:
    """What an answer holds beside his state."""

    min_version: str  # the oldest app still served
    audio_url: str | None  # where the recordings are, as this phone reaches it; None: nowhere


def ui_texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def rich(text: str, t: ModuleType) -> str:
    """A text of the bot for the app, its markup kept. ``html.escape`` writes an apostrophe as an entity too, which the
    app need not know."""
    return text.replace(t.IN_MENU, "").replace(t.IN_BOT, "").replace("&#x27;", "'")


def plain(text: str, t: ModuleType) -> str:
    """A text of the bot as a line without markup."""
    return html.unescape(_TAG.sub("", rich(text, t)))


def step(tx: LearnerTx) -> str:
    """Where he stands in the start. One whose language has lost its course picks another."""
    return "language" if onboarding.course_gone(tx) else _STEPS.get(tx.learner.onboarding_step, "done")


async def home(tx: LearnerTx, place: Place, cards: Sequence[Json] = ()) -> Json:
    """Everything the first screen shows, with ``cards``, the offers that still stand."""
    at = step(tx)
    if at != "done":
        return {
            "step": at,
            "start": await _start(tx, picked=at != "language"),
            "me": None,
            "today": None,
            "learning": [],
            "words_due": 0,
            "cards": [],
            "min_version": place.min_version,
        }
    return {
        "step": at,
        "start": None,
        "me": me(tx),
        "today": await today(tx),
        "learning": [_bar(tx, theme_id) for theme_id in plan_order.active(_nb(tx))],
        "words_due": (await words.counts(tx)).due,
        "cards": list(cards),
        "min_version": place.min_version,
    }


async def _start(tx: LearnerTx, *, picked: bool) -> Json:
    """What the start offers. ``picked``: he has picked his language, so it is not only the one he would have."""
    lang = tx.learner.lang
    return {
        "languages": [
            {"code": code, "name": name, "ready": ready} for code, name, ready in onboarding.languages_offered(tx)
        ],
        "language": lang if picked else None,
        "interests": _offered(tx),
        "picked": _picked(tx),
        "levels": [{"code": level.label, "label": level_label(lang, level)} for level in onboarding.levels_offered(tx)],
        "test": await placement.length(tx),
    }


def _offered(tx: LearnerTx) -> list[Json]:
    """The interests to pick from. A topic of his own is told to the bot alone. ``game``: its label is the name of a game,
    so the app says whose it is; the games as one topic have a name of our own."""
    named = onboarding.interests_named(tx)
    return [{"id": name, "label": label, "game": name in GAMES} for name, label in named.items()]


def _picked(tx: LearnerTx) -> list[str]:
    return [topic for topic in tx.topics if topic in INTERESTS or topic == GAMES_TOPIC]


def me(tx: LearnerTx) -> Json:
    learner, nb = tx.learner, _nb(tx)
    assert learner.local_time is not None and learner.zone is not None, "a learner past the start has both"
    questions, chosen = plan_order.effective_questions(nb), nb.pending_questions_per_day
    return {
        "guest": learner.tg_user_id is None,
        "ui": texts.lang(learner.language_code),
        "explain": learner.explain_lang,
        "course": learner.lang,
        "course_name": texts.language(learner.lang, ui_texts(tx)),
        "level": level_label(learner.lang, nb.level),
        "interests": _picked(tx),
        "interests_offered": _offered(tx),
        "questions": questions,
        "questions_next": None if chosen == questions else chosen,
        "time": learner.local_time.strftime("%H:%M"),
        "zone": learner.zone,
        "sound": learner.sound,
        "paused": nb.paused,
        "levels": [{"label": button.text, "act": button.data} for button in profile.level_buttons(tx)],
    }


async def today(tx: LearnerTx) -> Json:
    """His day. ``more`` is true while a question outside the set stands open too, so that he finds his way back to
    it. The settings are due once his first set is done, on whatever day, and for as long as the bot asks for them:
    until a day's end has been shown, and in his first days after that."""
    learner, nb, tmap = tx.learner, _nb(tx), tx.content.tmap
    assert learner.next_boundary_at is not None and learner.zone is not None, "a learner past the start has both"
    day, finished = nb.today, day_completed(nb)
    counts, streak = await stock.answer_counts(tx, nb.day, learner.lang), screens.streak_now(tx)
    return {
        "day": nb.day,
        "total": day.main_slots + day.side_slots - day.skipped,
        "done": day.answered,
        "finished": finished,
        "extras": day.extras_left,
        "more": can_one_more(nb, tmap) or (finished and day.open is not None),
        "answered": counts.today,
        "right": counts.today_right,
        "line": await _line(tx),
        "next_at": learner.next_boundary_at.astimezone(ZoneInfo(learner.zone)).isoformat(),
        "streak": streak.current,
        "record": streak.longest,
        "freezes": streak.freezes,
        "settings_due": learner.setup_step in onboarding.SETTINGS
        and (nb.day <= daily.SETTINGS_ASKED_UNTIL or learner.day_card_day == 0),
        "hard": Hard().pack() if too_hard_allowed(nb, tmap) else None,
        "easy": Easy().pack() if too_easy_allowed(nb, tmap) else None,
    }


async def _line(tx: LearnerTx) -> str | None:
    """What opens his day until its first question is asked. That question is not drawn yet, so the line is about the
    one the engine would ask now, whatever topic its exercise turns out to be of."""
    nb = _nb(tx)
    if tx.learner.notified_day >= nb.day:
        return None
    req = next_request(nb, tx.content.tmap)[1]
    return None if req is None else rich(await day_line(tx, req, "general"), ui_texts(tx)) or None


def _ref(tx: LearnerTx, theme_id: str) -> Json:
    return {"id": theme_id, "title": tx.content.title(theme_id, texts.lang(tx.learner.language_code))}


def _bar(tx: LearnerTx, theme_id: str) -> Json:
    return {**_ref(tx, theme_id), "counter": progress_of(_nb(tx), theme_id).counter, "top": RULES.pass_at}


def card(screen: Screen, t: ModuleType, allowed: Callable[[str], bool]) -> Json:
    """News of the coach. Of its buttons those stay that the app may tap (``allowed``); the one that goes on is the
    blue one, or else the first."""
    buttons = [button for row in screen.rows for button in row if button.data and allowed(button.data)]
    main = next((button for button in buttons if button.colour == BLUE), buttons[0] if buttons else None)
    return {
        "text": rich(screen.text, t),
        "buttons": [{"label": button.text, "act": button.data, "main": button is main} for button in buttons],
    }


def question(tx: LearnerTx, place: Place, sent: SentExercise, note: str = "") -> Json:
    """The question ``sent`` to him, not answered yet. ``note`` stands over it."""
    nb, ex, builds = _nb(tx), sent.exercise, sent.built is not None
    recording = ex.audio if builds else ex.asked  # the sentence he is to build, or the one with its gap
    asked = "" if sent.by_ear else ex.sentence  # he builds what he hears: what it says in Russian would tell him
    cue = markup.cue(asked)
    run = daily.run_place(nb, sent.purpose)
    return {
        "serial": sent.serial,
        "purpose": _PURPOSES[sent.purpose],
        "kind": _BUILD if builds else ex.kind.value,
        "lang": tx.content.themes[ex.theme_id].lang,
        "sentence": asked,
        "cue": None if cue is None else {"lead": cue[0], "say": cue[1]},
        "reading": None if builds else ex.reading,
        "reading_open": render.reading_open(nb.level),
        "translation": None if builds else render.translation_hint(ex, nb.level),
        "options": [] if builds else _options(ex.options),
        "tiles": list(ex.tiles) if builds else [],
        "fewest": tiles.fewest(ex) if builds else 0,
        "spare": builds and tiles.spare(ex),
        "sound": _sound(place, recording) if sent.heard else None,
        "repeated": sent.repeated,
        "rule": sent.purpose in daily.RULE_PURPOSES,
        "card": rule_card(tx, ex.theme_id) if sent.request.show_rule_card else None,
        "run": None if run is None else {"n": run[0], "of": run[1]},
        "note": rich(note, ui_texts(tx)) or None,
    }


def _options(options: Sequence[Option]) -> list[Json]:
    return [{"text": option.text, "reading": option.reading} for option in options]


def _sound(place: Place, path: str | None) -> str | None:
    """The address of the recording at ``path`` in the storage bucket."""
    return None if path is None or place.audio_url is None else f"{place.audio_url}/{path}"


async def answered(
    tx: LearnerTx, place: Place, sent: SentExercise, *, again: bool, run: Json | None, cards: Sequence[Json]
) -> Json:
    """The explanation of the question ``sent``, which he has answered, by the rules of the bot's own
    (``render.exercise.explanation_screen``), and what the answer moved."""
    assert sent.outcome is not None, "an answered question has its outcome"
    nb, ex, built, chosen, titled_in = _nb(tx), sent.exercise, sent.handed_in, sent.option_index, daily.title_lang(tx)
    right = next(option for option in ex.options if option.right)
    english = tx.learner.explain_lang == "en"

    def wrong(option: Option) -> Json:
        return {**_options([option])[0], "why": option.why_en if english else option.why_ru}

    mine = None
    if chosen is not None and not ex.options[chosen].right:
        mine = wrong(ex.options[chosen])
    elif built is not None and built.option is None:
        mine = {"text": built.text, "reading": None, "why": None}
    before, filled, after = markup.filled_gap(ex.sentence, ex.full_sentence, right.text) or (ex.full_sentence, None, "")
    gloss = words.split_gloss(ex.gloss) if ex.gloss else None
    carded = day_completed(nb) and sent.request.planned  # the day's end follows, which offers the extras itself
    return {
        "serial": sent.serial,
        "outcome": sent.outcome.value,
        "again": again,
        "theme": {
            "id": ex.theme_id,
            "title": tx.content.title(ex.theme_id, titled_in),
            "term": render.term_beside(ex, nb.level, titled_in),
        },
        "full": {"before": before, "filled": filled, "after": after},
        "full_reading": ex.full_reading,
        "why": right.why_en if english else right.why_ru,
        "mine": mine,
        "others": [wrong(option) for option in render.unchosen(ex, chosen)],
        "also": built.text if built is not None and built.also else None,
        "meaning": render.meaning(ex) if sent.by_ear else None,
        "heard_miss": sent.by_ear and sent.outcome is not Outcome.RIGHT,
        "gloss": None if gloss is None else {"word": gloss[0], "translation": gloss[1]},
        "sound": _sound(place, await daily.sound(tx, sent)),
        "counter": _counter(nb, sent),
        "run": run,
        "extras": nb.today.extras_left > 0 and not nb.today.extras_deferred and not carded,
        "cards": list(cards),
        "today": await today(tx),
    }


def _counter(nb: Notebook, sent: SentExercise) -> Json | None:
    """How the answer moved its theme's counter; None when it moved none."""
    before, after = sent.counter_before, sent.counter_after
    if before is None or after is None:
        return None
    days_left = daily.answer_days_left(nb, sent.exercise.theme_id, after)
    return {"before": before, "after": after, "top": RULES.pass_at, "days_left": days_left}


def rule_card(tx: LearnerTx, theme_id: str) -> Json:
    """A theme's rule card. It is Russian through and through, its title too, as in the bot."""
    info = tx.content.themes[theme_id]
    rule = info.rule_card_ru
    forms, inline = render.rule_forms(rule)
    return {
        "theme": theme_id,
        "title": info.title_ru,
        "summary": rule.summary,
        "forms": forms,
        "inline": inline,
        "examples": list(rule.examples),
        "trap": rule.trap or None,
    }


def test(asked: placement.OpenQuestion) -> Json:
    """The question his level test waits to have answered."""
    question = asked.question
    return {
        "test": {
            "run": asked.run_id,
            "n": asked.n,
            "of": asked.total,
            "sentence": question.sentence,
            "reading": question.reading,
            "reading_open": render.reading_open(question.item.level),
            "options": _options(question.options),
        },
        "result": None,
    }


def test_result(tx: LearnerTx, run: Run, text: str) -> Json:
    """The level the test ended at and what the bot says of it, without the first line, which names the level too."""
    assert run.result_level is not None, "a run that has ended has its result"
    level, below = level_label(tx.learner.lang, run.result_level), text.partition("\n")[2].strip()
    return {"test": None, "result": {"level": level, "text": rich(below, ui_texts(tx))}}


async def plan(tx: LearnerTx) -> Json:
    """His plan and his numbers, as the bot's two screens of them count them."""
    nb, tmap = _nb(tx), tx.content.tmap
    of_level, upcoming = [theme.id for theme in tmap.at(nb.level)], screens.upcoming(nb, tmap)
    counts = await stock.answer_counts(tx, nb.day, tx.learner.lang)
    mistakes = screens.common_mistakes(nb, RULES.tag_window_days)[: screens.STATS_TOP]
    return {
        "level": level_label(tx.learner.lang, nb.level),
        "passed": sum(progress_of(nb, theme_id).state in PASSED_STATES for theme_id in of_level),
        "total": len(of_level),
        "active": [_bar(tx, theme_id) for theme_id in plan_order.active(nb)],
        "paused": [_bar(tx, theme_id) for theme_id in screens.paused_themes(nb, tmap)],
        "gaps": [_ref(tx, theme.id) for theme in screens.gaps(nb, tmap)],
        "themes": [_cell(tx, theme_id, upcoming) for theme_id in of_level],
        "stats": {
            "answers": counts.total,
            "right": counts.total_right,
            "mistakes": [{"title": _ref(tx, owner)["title"], "hits": hits} for owner, hits in mistakes],
        },
    }


def _cell(tx: LearnerTx, theme_id: str, upcoming: Collection[str]) -> Json:
    nb = _nb(tx)
    state = progress_of(nb, theme_id).state
    if state in PASSED_STATES:
        shown = "passed"
    elif state in screens.CHECKED_STATES:
        shown = "known"
    elif state in (ThemeState.ACTIVE, ThemeState.PAUSED):
        shown = state.value
    else:
        shown = "next" if theme_id in upcoming else "ahead"
    test_out = TestOut(th=theme_id, v=1).pack() if can_test_out(nb, tx.content.tmap, theme_id) else None
    return {**_ref(tx, theme_id), "state": shown, "test_out": test_out}


async def words_page(tx: LearnerTx, page: int) -> Json:
    """His words, the newest first; a page past the last one shows the last, as in the bot."""
    counts = await words.counts(tx)
    pages = max(1, -(-counts.total // words_flow.PAGE_SIZE))
    shown = await words.page(tx, min(page, pages - 1), words_flow.PAGE_SIZE)
    return {"total": counts.total, "due": counts.due, "pages": pages, "words": await _words(tx, shown)}


async def words_due(tx: LearnerTx) -> Json:
    return {"words": await _words(tx, await words.due(tx, words_flow.SESSION_SIZE))}


async def _words(tx: LearnerTx, shown: Sequence[Word]) -> list[Json]:
    met_in = await words.met_in(tx, shown)

    def example(word: Word) -> str | None:
        found = None if word.exercise_id is None else met_in.get(word.exercise_id)
        return None if found is None else "\n".join(words_render.example(*found)).strip()

    return [
        {
            "id": word.id,
            "word": word.word,
            "translation": word.translation,
            "learned": word.learned,
            "stage": word.stage,
            "stages": words.STAGES,
            "due_day": word.due_day,
            "example": example(word),
        }
        for word in shown
    ]


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "a learner past the start has a notebook"
    return tx.nb
