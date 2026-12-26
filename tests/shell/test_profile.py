import html
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery

from coach.content.model import INTERESTS, Content
from coach.content.topics import topic_key
from coach.engine.effects import LevelChanged, ThemePassed
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState, with_progress
from coach.engine.reviews import drop, start_reviews
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.flow import daily, profile
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import cards, texts_ru
from coach.render.callbacks import Misc, Plc, Prof
from coach.store import placement_runs
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

TG = 1001
BACK = Prof(k="menu", v="1").pack()
TONIGHT = datetime(2026, 12, 7, 20, 40, tzinfo=UTC)  # make_learner's boundary: 21:40 Berlin
HOUR_BEFORE = TONIGHT - timedelta(hours=1)
AT_TONIGHT = texts_ru.WHEN_TODAY.format(time="21:40")  # as a learner asked at T0, 07:00 in Berlin, is told


def ids(content: Content, level: Level) -> list[str]:
    return [theme.id for theme in content.tmap.at(level)]


def edit(nb: Notebook, theme_id: str, **fields: Any) -> Notebook:
    return with_progress(nb, replace(nb.progress[theme_id], **fields))


def datas(out: Out) -> list[str]:
    assert isinstance(out, Send)
    return [button.data for row in out.screen.rows for button in row]


def ack(methods: list[Any]) -> str | None:
    (answered,) = [m for m in methods if isinstance(m, AnswerCallbackQuery)]
    return answered.text


async def engine_calls(pool, name: str) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute("select args from coach.engine_call where name = %s order by seq", (name,))
        return [row["args"] for row in await cur.fetchall()]


async def act(pool, contents, now: datetime, flow, *args: Any):
    async with learner_tx(pool, contents, TG, now) as tx:
        assert tx is not None
        outs = await flow(tx, now, *args)
    return outs, tx


@pytest.mark.parametrize("paused, pending", [(False, None), (True, 5)])
async def test_show_lists_every_item(pool, content, contents, paused, pending):
    nb = replace(new_notebook(Level.B1, content.tmap), paused=paused, pending_questions_per_day=pending)
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, TG, T0) as tx:
        (menu,) = await profile.show(tx)
    items = [("int", "menu"), ("q", "menu"), ("time", "menu"), ("tz", "p1")]
    items += [("sound", "0")]  # the recordings, on
    items += [("week", "0"), ("lvl", "menu"), ("retake", "1")]  # the weekly note, on: the tap turns it off
    items += [("lang", "menu"), ("fin", "menu")]
    resume = [Prof(k="pause", v="0").pack()] if paused else []  # §17: no pause, its end
    assert datas(menu) == [
        *(Prof(k=k, v=v).pack() for k, v in items),
        Misc(k="friends", v="1").pack(),  # the friends screen (2026-12-10)
        *resume,
        Misc(k="del", v="ask").pack(),  # §17
    ]
    assert (texts_ru.PROFILE_PENDING.format(n=5, when=AT_TONIGHT) in menu.screen.text) is (pending == 5)
    assert (texts_ru.PROFILE_PAUSED_LINE in menu.screen.text) is paused


@pytest.mark.parametrize("paused", [False, True])
async def test_the_profile_offers_no_pause_and_a_paused_learner_can_resume(pool, content, contents, paused):
    # §17 (founder, 2026-12-08): with a streak and freezes, stopping is not one easy tap in the profile
    await make_learner(pool, content, nb=replace(new_notebook(Level.B1, content.tmap), paused=paused))
    async with learner_tx(pool, contents, TG, T0) as tx:
        (menu,) = await profile.show(tx)
    assert isinstance(menu, Send)
    shown = [(button.data, button.text) for row in menu.screen.rows for button in row]
    assert Prof(k="pause", v="1").pack() not in [data for data, _ in shown]
    assert texts_ru.MISSED_PAUSE not in [text for _, text in shown]
    assert ((Prof(k="pause", v="0").pack(), texts_ru.PROFILE_BUTTON_RESUME) in shown) is paused
    if paused:
        outs, tx = await act(pool, contents, T0, profile.choose, "pause", "0")
        assert outs[0] == Send(Screen(texts_ru.PROFILE_RESUMED)) and not tx.nb.paused


def rows(out: Out) -> list[list[tuple[str, str]]]:
    assert isinstance(out, Send | Edit)
    return [[(button.text, button.data) for button in row] for row in out.screen.rows]


def toggle(name: str, chosen: set[str]) -> tuple[str, str]:
    label = getattr(texts_ru, f"INTEREST_{name.upper()}")
    return (texts_ru.ONB_PICKED.format(label=label) if name in chosen else label), Prof(k="int", v=name).pack()


def interests_rows(
    chosen: set[str], games: str = texts_ru.BUTTON_GAMES, *, topic: bool = False
) -> list[list[tuple[str, str]]]:
    """The profile's interests screen: the games behind one button reading ``games``, his own topic (marked when he
    has one), then the way back to the profile."""
    custom = texts_ru.ONB_PICKED.format(label=texts_ru.INTEREST_CUSTOM) if topic else texts_ru.INTEREST_CUSTOM
    return [
        [toggle("general", chosen), (games, Prof(k="int", v="games").pack())],
        [toggle("chatting", chosen), toggle("travel", chosen)],
        [toggle("medicine", chosen), toggle("tech", chosen)],
        [toggle("interviews", chosen)],
        [(custom, Prof(k="int", v="custom").pack())],
        [(texts_ru.PROFILE_BUTTON_BACK, BACK)],
    ]


def games_rows(chosen: set[str]) -> list[list[tuple[str, str]]]:
    """The profile's games: Back leads to its interests screen."""
    return [
        [toggle("lol", chosen), toggle("overwatch", chosen)],
        [toggle("marvel_rivals", chosen)],
        [(texts_ru.BUTTON_GAMES_BACK, Prof(k="int", v="menu").pack())],
    ]


async def test_interests_toggle_and_one_always_stays(pool, content, contents):
    await make_learner(pool, content, interests=["general"])
    (menu,), _ = await act(pool, contents, T0, profile.choose, "int", "menu")
    assert (menu.screen.text, rows(menu)) == (texts_ru.PROFILE_INTERESTS, interests_rows({"general"}))
    (screen,), tx = await act(pool, contents, T0, profile.choose, "int", "chatting")
    assert list(tx.learner.interests) == ["general", "chatting"]  # INTERESTS order
    assert rows(screen) == interests_rows({"general", "chatting"})
    _, tx = await act(pool, contents, T0, profile.choose, "int", "general")
    assert list(tx.learner.interests) == ["chatting"]
    outs, tx = await act(pool, contents, T0, profile.choose, "int", "chatting")
    assert outs == [Toast(texts_ru.PROFILE_TOAST_ONE_INTEREST)] and list(tx.learner.interests) == ["chatting"]


async def test_the_profile_has_the_games_behind_one_button_and_one_interest_always_stays(pool, content, contents):
    await make_learner(pool, content, interests=["general"])
    (games,), _ = await act(pool, contents, T0, profile.choose, "int", "games")
    assert (games.screen.text, rows(games)) == (texts_ru.ONB_GAMES, games_rows(set()))
    reachable = {Prof.unpack(data).v for data in datas(games)}
    (menu,), _ = await act(pool, contents, T0, profile.choose, "int", "menu")  # Back
    reachable |= {Prof.unpack(data).v for data in datas(menu)}
    assert set(INTERESTS) <= reachable  # every built-in interest has its button on one of the two screens
    (toggled,), tx = await act(pool, contents, T0, profile.choose, "int", "marvel_rivals")
    assert rows(toggled) == games_rows({"marvel_rivals"})  # the games stay open
    assert list(tx.learner.interests) == ["general", "marvel_rivals"]
    _, tx = await act(pool, contents, T0, profile.choose, "int", "general")
    assert list(tx.learner.interests) == ["marvel_rivals"]
    outs, tx = await act(pool, contents, T0, profile.choose, "int", "marvel_rivals")
    assert outs == [Toast(texts_ru.PROFILE_TOAST_ONE_INTEREST)] and list(tx.learner.interests) == ["marvel_rivals"]
    (menu,), _ = await act(pool, contents, T0, profile.choose, "int", "menu")
    assert rows(menu) == interests_rows(set(), games=texts_ru.BUTTON_GAMES_PICKED.format(n=1))
    (shown,), _ = await act(pool, contents, T0, profile.choose, "menu", "1")
    assert f"<b>{texts_ru.INTEREST_MARVEL_RIVALS}</b>" in shown.screen.text


async def test_the_interests_screen_offers_his_own_topic_and_names_it(pool, content, contents):
    await make_learner(pool, content, interests=["general", "custom"], custom_interest="<b>Dota</b> & co")
    (menu,), _ = await act(pool, contents, T0, profile.choose, "int", "menu")
    assert rows(menu) == interests_rows({"general"}, topic=True)
    named = texts_ru.ONB_CUSTOM_LINE.format(custom="&lt;b&gt;Dota&lt;/b&gt; &amp; co")
    assert menu.screen.text == f"{texts_ru.PROFILE_INTERESTS}\n\n{named}"


async def test_his_own_topic_is_asked_for_as_onboarding_asks_and_another_tap_drops_the_question(
    pool, content, contents
):
    await make_learner(pool, content, interests=["general"])
    outs, tx = await act(pool, contents, T0, profile.choose, "int", "custom")
    back = Button(texts_ru.BUTTON_TOPIC_BACK, Prof(k="int", v="menu").pack())
    assert outs == [Send(Screen(texts_ru.ONB_CUSTOM_PROMPT, rows=((back,),)))]
    assert texts_ru.BUTTON_TOPIC_BACK == "‹ Назад"
    assert (tx.learner.waiting_for, tx.learner.custom_interest, tx.learner.interests) == (
        "custom_interest",
        None,
        ("general",),
    )
    _, tx = await act(pool, contents, T0, profile.choose, "int", "menu")
    assert tx.learner.waiting_for is None  # as in onboarding: a tap on anything else stops waiting for the topic


async def stored_learner(harness):
    async with learner_tx(harness.pool, harness.contents, TG, harness.clock()) as tx:
        assert tx is not None
        return tx.learner


async def ask_for_his_topic(harness) -> None:
    """Through the bot: /profile, its interests screen, then his own topic."""
    await harness.say(TG, "/profile")
    await harness.tap(TG, Prof(k="int", v="menu").pack(), message_id=harness.last(TG).message_id)
    await harness.tap(TG, Prof(k="int", v="custom").pack(), message_id=harness.last(TG).message_id)
    assert harness.last(TG).text == texts_ru.ONB_CUSTOM_PROMPT


async def test_he_sets_his_own_topic_in_the_profile_kept_to_40_characters_and_escaped(harness):
    await make_learner(harness.pool, harness.content, interests=["lol", "tech"])
    await ask_for_his_topic(harness)
    typed = "<b>Dota</b> & " + "x" * 50
    await harness.say(TG, typed)
    learner = await stored_learner(harness)
    assert (learner.custom_interest, learner.interests, learner.waiting_for) == (
        typed[:40],
        ("lol", "tech", "custom"),
        None,
    )
    shown = harness.last(TG)  # the interests screen again, his topic named above it and marked
    assert shown.text.startswith(texts_ru.PROFILE_INTERESTS)
    assert html.escape(typed[:40]) in shown.text and "<b>Dota" not in shown.text
    assert Prof(k="int", v="custom").pack() in shown.buttons and BACK in shown.buttons


async def test_back_from_the_topic_step_ends_the_wait_and_shows_the_interests_again(harness):
    await make_learner(harness.pool, harness.content, interests=["lol", "tech"])
    await ask_for_his_topic(harness)
    prompt = harness.last(TG)
    await harness.tap(TG, Prof(k="int", v="menu").pack(), message_id=prompt.message_id)
    assert harness.last(TG).text.startswith(texts_ru.PROFILE_INTERESTS)
    assert (await stored_learner(harness)).waiting_for is None
    await harness.say(TG, "Poker")  # no longer asked for
    assert (await stored_learner(harness)).custom_interest is None


async def test_any_other_tap_of_his_ends_the_wait_for_his_topic(harness):
    await make_learner(harness.pool, harness.content, interests=["lol", "tech"])
    await ask_for_his_topic(harness)
    await harness.tap(TG, Misc(k="del", v="no").pack(), message_id=harness.last(TG).message_id)  # not a profile tap
    assert (await stored_learner(harness)).waiting_for is None
    await harness.say(TG, "Poker")
    assert (await stored_learner(harness)).custom_interest is None


async def test_his_next_question_ends_the_wait_for_his_topic(harness):
    await make_learner(harness.pool, harness.content, tg_user_id=TG, chat_id=TG, interests=["lol", "tech"])
    await ask_for_his_topic(harness)
    harness.clock.advance(timedelta(days=1))  # past his boundary: the worker sends the day's first question
    assert (await harness.tick()).questions == 1
    assert (await stored_learner(harness)).waiting_for is None
    await harness.say(TG, "Poker")
    assert (await stored_learner(harness)).custom_interest is None


async def test_a_new_topic_replaces_his_topic_and_its_key_and_keeps_his_other_interests(harness):
    await make_learner(harness.pool, harness.content, interests=["lol", "tech", "custom"], custom_interest="Dota 2")
    await ask_for_his_topic(harness)
    await harness.say(TG, "  Chess openings  ")
    learner = await stored_learner(harness)
    assert (learner.custom_interest, learner.interests) == ("Chess openings", ("lol", "tech", "custom"))
    assert topic_key(learner.custom_interest) == topic_key("chess openings") != topic_key("Dota 2")
    await harness.say(TG, "Poker")  # no longer asked for: a typed text changes nothing
    assert (await stored_learner(harness)).custom_interest == "Chess openings"


def begun(content: Content, day: int = 4) -> Notebook:
    """Day ``day`` at three a day with the day's first question out."""
    nb = replace(new_notebook(Level.B1, content.tmap), day=day)
    return replace(nb, today=replace(nb.today, served_main=1))


async def test_questions_a_day_chosen_once_the_day_has_begun_apply_from_the_next_question_of_the_day(
    pool, content, contents
):
    """The new number comes with his next day, which opens at his time: tonight, when he chooses in the morning. It
    used to say "from tomorrow", and the founder took tonight's set for unchanged (2026-12-24)."""
    await make_learner(pool, content, nb=begun(content))
    (menu,), _ = await act(pool, contents, T0, profile.choose, "q", "menu")
    assert datas(menu) == [*(Prof(k="q", v=str(n)).pack() for n in (1, 3, 5, 10)), BACK]
    assert menu.screen.text.startswith(texts_ru.PROFILE_QUESTIONS.format(when=AT_TONIGHT))
    outs, tx = await act(pool, contents, T0, profile.choose, "q", "5")
    assert outs == [Send(Screen(texts_ru.PROFILE_QUESTIONS_SET.format(n=5, when=AT_TONIGHT)))]
    assert "сегодня в <b>21:40</b>" in outs[0].screen.text and "завтра" not in outs[0].screen.text
    assert (tx.nb.pending_questions_per_day, tx.nb.questions_per_day, tx.nb.today.main_slots) == (5, 3, 3)  # §11
    assert await engine_calls(pool, "start_setting_today") == []


async def test_questions_a_day_chosen_before_the_days_set_began_are_todays_already(pool, content, contents):
    """Founder, 2026-12-24: a number changed before the day's questions were sent is that day's number."""
    nb = replace(new_notebook(Level.B1, content.tmap), day=4)  # nothing of day 4 has been served
    await make_learner(pool, content, nb=nb)
    (menu,), _ = await act(pool, contents, T0, profile.choose, "q", "menu")
    assert menu.screen.text.startswith(texts_ru.PROFILE_QUESTIONS_TODAY)
    outs, tx = await act(pool, contents, T0, profile.choose, "q", "5")
    assert outs == [Send(Screen(texts_ru.PROFILE_QUESTIONS_SET_TODAY.format(n=5)))]
    assert (tx.nb.pending_questions_per_day, tx.nb.questions_per_day) == (None, 5)
    assert tx.nb.today.main_slots + tx.nb.today.side_slots == 5
    assert await engine_calls(pool, "set_questions") == [{"n": 5, "fast_start": False}]
    assert await engine_calls(pool, "start_setting_today") == [{}]  # logged, so the notebook can be rebuilt
    (shown,), _ = await act(pool, contents, T0, lambda tx, now: profile.show(tx))
    assert "Вопросов в день: <b>5</b>" in shown.screen.text
    assert texts_ru.PROFILE_PENDING.format(n=5, when=AT_TONIGHT) not in shown.screen.text  # nothing is pending


async def test_day_1_keeps_the_first_sessions_three_questions(pool, content, contents):
    await make_learner(pool, content)  # day 1, nothing served: the number still waits for day 2
    outs, tx = await act(pool, contents, T0, profile.choose, "q", "5")
    assert outs == [Send(Screen(texts_ru.PROFILE_QUESTIONS_SET.format(n=5, when=AT_TONIGHT)))]
    assert (tx.nb.pending_questions_per_day, tx.nb.questions_per_day, tx.nb.today.main_slots) == (5, 3, 3)


@pytest.mark.parametrize(
    "now, boundary, when",
    [
        (T0, TONIGHT, texts_ru.WHEN_TODAY.format(time="21:40")),
        (TONIGHT - timedelta(minutes=1), TONIGHT, texts_ru.WHEN_TODAY.format(time="21:40")),
        (T0, TONIGHT + timedelta(hours=10), texts_ru.WHEN_TOMORROW.format(time="07:40")),  # after midnight his time
        (T0, TONIGHT + timedelta(days=1), texts_ru.WHEN_TOMORROW.format(time="21:40")),
        (T0, TONIGHT + timedelta(days=2), texts_ru.WHEN_LATER.format(date="09.12", time="21:40")),
        # 00:30 on the 8th by his clock, still the 7th in UTC: his own calendar counts
        (
            datetime(2026, 12, 7, 23, 30, tzinfo=UTC),
            TONIGHT + timedelta(days=1),
            texts_ru.WHEN_TODAY.format(time="21:40"),
        ),
    ],
)
async def test_the_new_number_is_announced_for_the_day_and_time_his_next_day_opens(
    pool, content, contents, now, boundary, when
):
    await make_learner(pool, content, nb=begun(content), next_boundary_at=boundary)
    async with learner_tx(pool, contents, TG, now) as tx:  # no catch-up here: his clock and his boundary as given
        (out,) = await profile.choose(tx, now, "q", "5")
        (shown,) = await profile.show(tx)
    assert out == Send(Screen(texts_ru.PROFILE_QUESTIONS_SET.format(n=5, when=when)))
    assert texts_ru.PROFILE_PENDING.format(n=5, when=when) in shown.screen.text


@pytest.mark.parametrize(
    "key, value, local, zone, next_at, new",
    [
        ("time", "0730", time(7, 30), "Europe/Berlin", "21:40", "07:30"),
        ("tz", "Europe/Moscow", time(21, 40), "Europe/Moscow", "23:40", "21:40"),  # 20:40 UTC in Moscow
    ],
)
async def test_a_time_or_zone_change_keeps_tonights_boundary_and_says_so(
    pool, content, contents, key, value, local, zone, next_at, new
):
    # Review Focus "The day boundary": a change an hour before the boundary never cancels tonight's question
    learner = await make_learner(pool, content)
    outs, tx = await act(pool, contents, HOUR_BEFORE, profile.choose, key, value)
    assert (tx.learner.local_time, tx.learner.zone) == (local, zone)
    assert tx.learner.next_boundary_at == learner.next_boundary_at == TONIGHT
    assert outs == [Send(Screen(texts_ru.PROFILE_TIME_SET.format(next=next_at, new=new)))]


async def test_the_time_grid_has_every_half_hour(pool, content, contents):
    await make_learner(pool, content)
    (grid,), _ = await act(pool, contents, T0, profile.choose, "time", "menu")
    assert datas(grid) == [*(Prof(k="time", v=f"{h:02d}{m:02d}").pack() for h in range(24) for m in (0, 30)), BACK]


@pytest.mark.parametrize(
    "key, value",
    [("tz", "Mars/Olympus"), ("time", "2530"), ("q", "7"), ("int", "chess"), ("nope", "1")],
)
async def test_a_tap_with_an_unknown_value_is_an_old_button(pool, content, contents, key, value):
    learner = await make_learner(pool, content)
    outs, tx = await act(pool, contents, T0, profile.choose, key, value)
    assert outs == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert (tx.learner.zone, tx.learner.local_time, tx.nb.pending_questions_per_day) == (
        learner.zone,
        learner.local_time,
        None,
    )


async def test_level_by_hand_offers_and_sets_only_allowed_levels(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    for theme_id in ids(content, Level.A2):
        nb = edit(nb, theme_id, state=ThemeState.CHECKED)  # A2 is done
    await make_learner(pool, content, nb=nb)
    (menu,), _ = await act(pool, contents, T0, profile.choose, "lvl", "menu")
    assert datas(menu) == [*(Prof(k="lvl", v=v).pack() for v in ("A0", "A1", "B2", "C1")), BACK]  # can_set_level
    for value in ("A2", "C2", "B1"):  # done, above C1, his own
        outs, tx = await act(pool, contents, T0, profile.choose, "lvl", value)
        assert outs == [Toast(texts_ru.TOAST_OLD_BUTTON)] and tx.nb.level == Level.B1
    async with learner_tx(pool, contents, TG, T0) as tx:
        outs = await profile.choose(tx, T0, "lvl", "B2")
        moved = cards.effect_screen(tx, LevelChanged(Level.B1, Level.B2), cause="set_level")
    assert tx.nb.level == Level.B2 and outs == [Send(moved)]


@pytest.mark.parametrize("days_ago", [RULES.retake_every_days - 1, RULES.retake_every_days])
async def test_a_retake_once_per_retake_every_days(pool, content, contents, days_ago):
    await make_learner(pool, content, last_placement_at=T0 - timedelta(days=days_ago))
    async with learner_tx(pool, contents, TG, T0) as tx:
        outs = await profile.choose(tx, T0, "retake", "1")
        run = await placement_runs.open_run(tx)
    if days_ago < RULES.retake_every_days:  # open again at T0 + 1 day, 07:00 in Berlin
        assert run is None
        assert outs == [Send(Screen(texts_ru.PROFILE_RETAKE_WAIT.format(date="08.12.2026")))]
    else:
        assert run is not None and run.kind == "retake" and tx.learner.last_placement_at == T0
        assert Plc(r=run.id, q=1, o=9).pack() in [d for o in outs if isinstance(o, Send) for d in datas(o)]
        assert tx.learner.onboarding_step == "done"  # a retake is not onboarding


async def test_a_retake_left_open_is_resumed_not_refused(pool, content, contents):
    await make_learner(pool, content, last_placement_at=T0 - timedelta(days=RULES.retake_every_days))
    async with learner_tx(pool, contents, TG, T0) as tx:
        await profile.choose(tx, T0, "retake", "1")  # he starts a retake and answers nothing
    later = T0 + timedelta(days=1)
    async with learner_tx(pool, contents, TG, later) as tx:
        outs = await profile.choose(tx, later, "retake", "1")
        run = await placement_runs.open_run(tx)
    assert run is not None
    assert [d for o in outs for d in datas(o)] == [Plc(r=run.id, q=0, o=0).pack()]  # the resume menu, not the wait


async def test_a_profile_screen_edits_the_tapped_message(pool, content, contents):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, TG, T0) as tx:
        (sent,) = await profile.choose(tx, T0, "q", "menu")
        (edited,) = await profile.choose(tx, T0, "q", "menu", message_id=40)
        (toggled,) = await profile.choose(tx, T0, "int", "lol", message_id=40)
        (games,) = await profile.choose(tx, T0, "int", "games", message_id=40)
        (back,) = await profile.choose(tx, T0, "int", "menu", message_id=40)
        (confirmed,) = await profile.choose(tx, T0, "q", "5", message_id=40)
    assert isinstance(sent, Send) and edited == Edit(40, sent.screen)
    assert all(isinstance(out, Edit) and out.message_id == 40 for out in (toggled, games, back))
    confirmation = texts_ru.PROFILE_QUESTIONS_SET.format(n=5, when=AT_TONIGHT)
    assert confirmed == Send(Screen(confirmation))  # a confirmation is a new message


async def test_explanation_language(pool, content, contents):
    await make_learner(pool, content)
    (menu,), _ = await act(pool, contents, T0, profile.choose, "lang", "menu")
    assert datas(menu) == [Prof(k="lang", v="ru").pack(), Prof(k="lang", v="en").pack(), BACK]
    outs, tx = await act(pool, contents, T0, profile.choose, "lang", "en")
    assert outs == [Toast(texts_ru.PROFILE_TOAST_LANG_SET)] and tx.learner.explain_lang == "en"


async def test_repeat_and_drop_per_finished_theme(pool, content, contents):
    b1 = ids(content, Level.B1)
    nb = new_notebook(Level.B1, content.tmap)
    nb = with_progress(nb, start_reviews(nb.progress[b1[1]], 1))  # repeating
    nb = with_progress(nb, drop(start_reviews(nb.progress[b1[2]], 1)))  # dropped
    await make_learner(pool, content, nb=nb)
    (menu,), _ = await act(pool, contents, T0, profile.choose, "fin", "menu")
    assert datas(menu) == [Prof(k="drop", v=b1[1]).pack(), Prof(k="rep", v=b1[2]).pack(), BACK]
    outs, tx = await act(pool, contents, T0, profile.choose, "rep", b1[2])  # after_pass would refuse this
    p = tx.nb.progress[b1[2]]
    assert outs == [Toast(texts_ru.TOAST_REPEAT_KEPT)]
    assert (p.state, p.review_due, p.last_review_on) == (ThemeState.PASSED_REPEATING, 1 + RULES.review_gaps[0], 1)
    outs, tx = await act(pool, contents, T0, profile.choose, "drop", b1[1])
    assert outs == [Toast(texts_ru.TOAST_DROPPED)] and tx.nb.progress[b1[1]].state == ThemeState.PASSED_DROPPED
    again, _ = await act(pool, contents, T0, profile.choose, "drop", b1[1])
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]


@pytest.mark.parametrize("served, question", [(0, True), (1, False)])
async def test_pause_then_resume(pool, content, contents, served, question):
    nb = new_notebook(Level.B1, content.tmap)
    nb = replace(nb, today=replace(nb.today, served_main=served, answered=served))
    await make_learner(pool, content, nb=nb, notified_day=1)  # the worker marks a paused day handled (Task 28)
    outs, tx = await act(pool, contents, T0, profile.choose, "pause", "1")
    assert outs == [Send(Screen(texts_ru.PROFILE_PAUSED))] and tx.nb.paused
    again, _ = await act(pool, contents, T0 + timedelta(minutes=1), profile.choose, "pause", "1")
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    outs, tx = await act(pool, contents, T0 + timedelta(minutes=2), profile.choose, "pause", "0")
    assert outs[0] == Send(Screen(texts_ru.PROFILE_RESUMED)) and not tx.nb.paused
    assert any(isinstance(o, Send) and o.sent_serial is not None for o in outs) is question  # today's question


@pytest.mark.parametrize("choice, key", [("time", "time"), ("fewer", "q")])
async def test_missed_choice_opens_the_time_or_questions_screen(pool, content, contents, choice, key):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, TG, T0) as tx:
        assert await profile.missed_choice(tx, T0, choice) == await profile.choose(tx, T0, key, "menu")


async def test_missed_choice_pause(pool, content, contents):
    await make_learner(pool, content)
    outs, tx = await act(pool, contents, T0, profile.missed_choice, "pause")
    assert outs == [Send(Screen(texts_ru.PROFILE_PAUSED))] and tx.nb.paused


@pytest.mark.parametrize("accept", [True, False])
async def test_english_offer_answers(pool, content, contents, accept):
    await make_learner(pool, content, english_offered=True)
    outs, tx = await act(pool, contents, T0, profile.english_offer, accept)
    assert tx.learner.explain_lang == ("en" if accept else "ru")
    assert outs == ([Send(Screen(texts_ru.ENGLISH_ON))] if accept else [Toast(texts_ru.ENGLISH_TOAST_NO)])


@pytest.mark.parametrize("level, offered", [(Level.B1, False), (Level.B2, True), (Level.C1, True)])
async def test_the_first_passed_theme_from_b2_up_brings_the_english_offer_once(pool, content, contents, level, offered):
    theme = ids(content, level)[0]
    english = [Misc(k="en", v="1").pack(), Misc(k="en", v="0").pack()]
    await make_learner(pool, content)
    async with learner_tx(pool, contents, TG, T0) as tx:
        outs = await daily.present_effects(tx, [ThemePassed(theme, None)], cause="level_finished")
    assert (datas(outs[-1]) == english) is offered and tx.learner.english_offered is offered
    async with learner_tx(pool, contents, TG, T0) as tx:
        again = await daily.present_effects(tx, [ThemePassed(theme, None)], cause="level_finished")
    assert all(datas(o) != english for o in again)  # §14: offered once


async def test_profile_and_a_setting_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(TG, "/profile")
    menu = harness.last(TG)
    assert menu.buttons[-1] == Misc(k="del", v="ask").pack()
    methods = await harness.tap(TG, Prof(k="q", v="5").pack(), message_id=menu.message_id)
    assert any(isinstance(m, AnswerCallbackQuery) for m in methods)
    assert harness.last(TG).text == texts_ru.PROFILE_QUESTIONS_SET.format(n=5, when=AT_TONIGHT)


async def test_missed_and_english_buttons_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.tap(TG, Misc(k="missed", v="pause").pack(), message_id=1)
    assert harness.last(TG).text == texts_ru.PROFILE_PAUSED
    methods = await harness.tap(TG, Misc(k="en", v="0").pack(), message_id=1)
    assert ack(methods) == texts_ru.ENGLISH_TOAST_NO


async def test_profile_mid_onboarding_returns_the_current_step(harness):
    await make_learner(harness.pool, harness.content, onboarding_step="interests")
    await harness.say(TG, "/start")
    step = harness.last(TG)
    await harness.say(TG, "/profile")
    assert (harness.last(TG).text, harness.last(TG).buttons) == (step.text, step.buttons)
