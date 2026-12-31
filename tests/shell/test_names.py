"""The names of games, and what a learner is shown where they are hidden (``coach.content.names``,
``COACH_HIDE_GAME_NAMES``): in the bot and in the app, or in the app alone while the bot shows them."""

import json
import re
from dataclasses import asdict, replace
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.model import GAMES, INTERESTS, Exercise
from coach.content.names import PATTERN, named, names_in
from coach.content.packs import pack_content, pack_languages, read_pack
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.engine.rules import RULES
from coach.engine.session import new_notebook, start_test_out
from coach.render import day_tails, texts_en, texts_ru
from coach.render.callbacks import Ans, Next, Onb, Prof, Wd
from coach.store import stock, words
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, Harness, make_learner
from tests.shell.phone import App
from tests.shell.test_stock import drain, stage, theme

UID = 1001
LABELS = {"INTEREST_LOL", "INTEREST_OVERWATCH", "INTEREST_MARVEL_RIVALS"}

# ------------------------------------------------------------------------------------------------- the list

NAMED = [
    "Overwatch",
    "We play Overwatch.",
    "Mercy's wings are bright.",
    "Two Reinhardts and three Hulks!",
    '"Ashe" is on our team',
    "T1 won, and Gen.G lost.",
    "Is Cho'Gath big? Or Cho’Gath?",
    "D.Va is here",
    "We took the nexus!",
    "I am GrootBoy",
    "Ben is the Thing.",
    "We need a Strategist and two Duelists",
    "Our Luna healed nobody",
    "So much owed to one raccoon",
    "Играю в Лигу каждый вечер",
    "Мы с Человеком-пауком",
    "Роковая Вдова на крыше",
    "Наш нексус упал",
    "我们玩漫威争锋。",
    "漫威争锋 Mànwēi Zhēngfēng — игра",
]
ORDINARY = [
    "A strange storm, a rogue and a rocket",
    "take the blue buff before the team fight",
    "Kiran is from Nepal",
    "la luna",
    "have mercy, said the echo",
    "Angelica and Vienna are thorough",
    "The thing is, we lost.",
    "Лигатура и барокко",
    "в лиге чемпионов",
    "лунный свет",
    "我们赢了。",
    "Phoebe, Diamond, Tokyo and the Kings",
    "",
]


@pytest.mark.parametrize("text", NAMED)
def test_a_name_is_found_wherever_it_stands(text):
    assert names_in(text)


@pytest.mark.parametrize("text", ORDINARY)
def test_an_ordinary_word_is_no_name(text):
    assert not names_in(text)


@pytest.fixture(scope="module")
def everything():
    """The themes, the exercises and the level tests' questions of every language, as the content's files hold them."""
    themes, _ = demo_themes()
    exercises, questions = list(demo_exercises(themes)), list(demo_placement(themes))
    for lang in pack_languages():
        pack = pack_content(read_pack(lang))
        themes, exercises, questions = themes + pack.themes, exercises + pack.exercises, questions + pack.placement
    return themes, exercises, questions


async def test_the_database_finds_what_python_finds(pool, everything):
    """One pattern is read by both: by the database when it picks an exercise, and by Python for one already asked."""
    on_games = [exercise for exercise in everything[1] if exercise.interest in GAMES]
    texts = [*NAMED, *ORDINARY, *(written(exercise) for exercise in on_games[::25])]
    async with pool.connection() as conn:
        asked = "select t ~ %s as found from unnest(%s::text[]) with ordinality as x (t, n) order by n"
        rows = await (await conn.execute(asked, (PATTERN, texts))).fetchall()
    found = [row["found"] for row in rows]
    assert found == [names_in(text) for text in texts]
    assert 50 < sum(found) < len(found) - 50


# Ordinary words and first names of the list, as the exercises on other topics and the rules use them. A name that is
# not here stands for a game there, and nothing hides it: write the exercise without it.
OF_PEOPLE = {"Ana", "Emma", "Luna", "Quinn", "Strange", "Vi", "Viktor", "Zeus", "Zoe"}
RUN = re.compile(r"[A-ZА-ЯЁ][\w.'’&-]*(?: [A-ZА-ЯЁ][\w.'’&-]*)*|[nNpPнНпП][eoео][xrкр]\w+|[\u4e00-\u9fff]+")


def written(thing: Any) -> str:
    return json.dumps(asdict(thing), ensure_ascii=False, default=str)


def found_in(text: str) -> set[str]:
    """The names in ``text``, looked for in its words in capitals alone, each run of them once: much sooner done."""
    runs = " | ".join(sorted(set(RUN.findall(text))))
    return {re.sub(r"^\W+|\W+$", "", hit) for hit in re.findall(PATTERN, runs)}


def test_only_the_exercises_on_games_are_about_a_game(everything):
    """They alone are looked at when names are hidden. So no other exercise, no theme and no question of a level test
    may name a game."""
    themes, exercises, questions = everything
    others = [exercise for exercise in exercises if exercise.interest not in GAMES]
    assert len(others) > 20_000 and found_in(" | ".join(map(written, others))) <= OF_PEOPLE
    shown = [
        json.dumps([info.title_ru, info.title_en, asdict(info.rule_card_ru)], ensure_ascii=False) for info in themes
    ]
    assert found_in(" | ".join([*shown, *map(written, questions)])) <= OF_PEOPLE


# What stands in capitals in the exercises on games that name nothing, and in no exercise on anything else: people,
# places, invented teams, ranks, roles, and words at the start of a sentence.
KNOWN = """
BigBossKing Bravo Caímos Chopin Conseguiste CuteSpiderKid DPS Diamond Dilya Déjalelo Déjalose Dǎmǎn Elif Elige Elijan
Exacto Ganasteis Guardo Gèrén Gōngxǐ Handlebars Iker Invita Iris Jae Jake Jiùsuàn Jonas Kings Korea LAN Lu MVP Marek
Michigan Mike Mina Nadir Nova Nura Oksana Onega Orlovs PCs Pavlo Pessimism Phew Platinum Rafael Raisa Rashid Redfox
Rob Ryota Samir Seguid Selim Shanghais Silver Sven Tigres Timofey Tomasz Xiànxià Yep Yuki Zhàndào Zhànzǒu Zǒngjuésài
"""
LATIN = re.compile(r"[A-Za-zÀ-ɏ]+")


def test_a_word_in_capitals_of_an_exercise_on_a_game_that_names_nothing_is_no_name(everything):
    """A new hero's name would not be hidden. One that fails here goes into ``coach.content.names`` when it is a name
    of a game's, else into ``KNOWN``."""
    on_games = [exercise for exercise in everything[1] if exercise.interest in GAMES]
    nameless = [exercise for exercise in on_games if not named(exercise)]
    assert len(nameless) > 2_500
    used = set(LATIN.findall(" ".join(written(e) for e in everything[1] if e.interest not in GAMES)))
    used |= {word for word in LATIN.findall(" ".join(map(written, on_games))) if word[0].islower()}
    ordinary = {word.lower() for word in used}
    seen = LATIN.findall(" ".join(text for exercise in nameless for text in texts_of(exercise)))
    new = {word for word in seen if word[0].isupper() and word.lower() not in ordinary}
    assert new <= set(KNOWN.split())


def texts_of(exercise: Exercise) -> list[str]:
    options = [text for option in exercise.options for text in asdict(option).values() if isinstance(text, str)]
    own = (exercise.sentence, exercise.full_sentence, exercise.gloss, exercise.term_en, exercise.reading)
    return [text for text in (*own, *options, *exercise.tiles, *exercise.also) if text]


@pytest.mark.parametrize("t", [texts_ru, texts_en])
def test_the_interface_names_games_in_their_labels_alone(t):
    said = {
        name: json.dumps(value, ensure_ascii=False, default=str) for name, value in vars(t).items() if name.isupper()
    }
    assert {name for name, text in said.items() if names_in(text)} == LABELS
    assert not any(
        names_in(json.dumps(day_tails.TAILS[topic], ensure_ascii=False)) for topic in set(INTERESTS) - {*GAMES}
    )


# ------------------------------------------------------------------------------------------------- the exercises


async def say(pool: Any, exercise_id: int, **body: Any) -> None:
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set body = body || %s where id = %s", (Jsonb(body), exercise_id))


async def test_an_exercise_on_a_game_that_names_anything_is_not_picked(pool, content, contents):
    """Wherever the name stands. A sentence on another topic with a Viktor in it is, and so is one on a game that names
    nothing."""
    await make_learner(pool, content, interests=["lol", "tech"])
    lol, tech = {"interest": "lol"}, {"interest": "tech"}
    ids = await stage(pool, theme(content), lol, lol, lol, lol, tech)
    await say(pool, ids[0], sentence="Mercy ___ here.")
    await say(pool, ids[1], gloss="ward — вард, видит врагов в Лиге")
    await say(pool, ids[2], translation_ru="Наш Нексус цел.")
    await say(pool, ids[4], sentence="Viktor ___ a bug.")
    for given, served in [(contents.hiding_names(), {ids[3], ids[4]}), (contents, set(ids))]:
        async with learner_tx(pool, given, UID, T0) as tx:
            assert set(await drain(tx, theme(content))) == served
            await tx.conn.execute("delete from coach.sent")


async def test_the_games_are_one_topic_and_have_one_turn(pool, content, contents):
    """He gets the exercises of all the games for the one he chose, and no more of them than of his other topic."""
    await make_learner(pool, content, interests=["lol", "overwatch", "tech"])
    t = theme(content)
    await stage(
        pool, t, *[{"interest": name} for name in ("marvel_rivals", "lol", "overwatch", "tech", "tech", "tech")]
    )

    async def served(given: Any) -> list[str]:
        async with learner_tx(pool, given, UID, T0) as tx:
            tx.update(interest_cursor=0)
            requests = [ExerciseRequest(t, Purpose.MAIN, serial=serial) for serial in range(1, 7)]
            got = [(await stock.reserve(tx, request)).exercise.interest for request in requests]
            await tx.conn.execute("delete from coach.sent")
        return got

    assert await served(contents.hiding_names()) == ["marvel_rivals", "tech", "lol", "tech", "overwatch", "tech"]
    assert (await served(contents))[:3] == ["lol", "overwatch", "tech"]


async def test_the_share_of_his_topics_counts_what_can_be_picked(pool, content, contents):
    """Past his first day exercises of his topics are spread by how many there are: named ones are none."""
    nb = replace(new_notebook(Level.B1, content.tmap), day=2)
    await make_learner(pool, content, interests=["lol"], nb=nb)
    t = theme(content)
    ids = await stage(pool, t, *[{"interest": "lol"}] * 6, *[{}] * 6)
    for exercise_id in ids[1:6]:
        await say(pool, exercise_id, sentence="Ahri ___ here.")
    async with learner_tx(pool, contents.hiding_names(), UID, T0) as tx:
        got = [
            (await stock.reserve(tx, ExerciseRequest(t, Purpose.MAIN, serial=n))).exercise.interest for n in range(1, 8)
        ]
    assert got == ["lol", *["general"] * 6]


# ------------------------------------------------------------------------------------------------- a question open already


async def fetch(harness: Harness, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def name_all(harness: Harness, *, but: int = 0) -> None:
    """Every exercise is on a game and names it, ``but`` the first few of each theme."""
    async with harness.pool.connection() as conn:
        await conn.execute(
            "update coach.exercise e set interest = 'lol', body = e.body || case when o.n <= %s then '{}'::jsonb"
            """ else '{"gloss": "Ahri — героиня League of Legends"}' end"""
            " from (select id, row_number() over (partition by theme_id order by id desc) as n from coach.exercise) o"
            " where o.id = e.id",
            (but,),
        )


def serial_of(harness: Harness) -> int:
    return next(Ans.unpack(data).s for data in harness.last(UID).buttons if data.startswith("a:"))


async def test_a_question_asked_before_the_switch_gives_way_to_another(harness):
    """In the chat too, once names are hidden everywhere. What he answers under the old message still counts for
    nothing, as with any question that has expired."""
    await name_all(harness, but=6)
    await make_learner(harness.pool, harness.content, interests=["lol"])
    await harness.say(UID, "/today")
    old = harness.last(UID)
    assert serial_of(harness) == 1
    harness.contents = harness.deps.contents = harness.contents.hiding_names()
    await harness.tap(UID, Next().pack(), message_id=old.message_id)
    assert serial_of(harness) == 2
    [first, second] = await fetch(harness, "select expired, exercise_id from coach.sent order by serial")
    assert first["expired"] and not second["expired"] and first["exercise_id"] != second["exercise_id"]
    [body] = await fetch(harness, "select body::text as said from coach.exercise where id = %s", second["exercise_id"])
    assert not names_in(body["said"])
    await harness.tap(UID, Ans(s=1, o=0).pack(), message_id=old.message_id)
    assert await fetch(harness, "select 1 from coach.sent where answered_at is not null") == []
    await harness.tap(UID, Ans(s=2, o=0).pack(), message_id=harness.last(UID).message_id)
    assert len(await fetch(harness, "select 1 from coach.sent where outcome = 'right'")) == 1
    assert len(await fetch(harness, "select 1 from coach.engine_call where name = 'ask_anew'")) == 1


@pytest.mark.parametrize("left", [6, 0], ids=["another is there", "none is"])
async def test_a_short_test_goes_on_with_another_question_or_ends_unused(harness, left):
    await name_all(harness, but=left)
    nb, req = start_test_out(new_notebook(Level.B1, harness.content.tmap), harness.content.tmap, theme(harness.content))
    assert req is not None
    learner = await make_learner(harness.pool, harness.content, nb=nb, interests=["lol"])
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert named((await stock.reserve(tx, req)).exercise)
    phone = await App(harness, contents=harness.contents.hiding_names()).phone_of(learner.id)
    served = await phone.post("/next")
    if left:
        assert (
            served["question"]["run"] == {"n": 1, "of": RULES.test_out_length}
            and served["question"]["serial"] == req.serial + 1
        )
    else:
        assert served["question"] is None or served["question"]["run"] is None


async def test_the_app_hides_the_names_while_the_bot_shows_them(harness):
    await name_all(harness, but=6)
    learner = await make_learner(harness.pool, harness.content, interests=["lol"])
    await harness.say(UID, "/today")
    asked = harness.last(UID)
    phone = await App(harness, contents=harness.contents.hiding_names()).phone_of(learner.id)
    # what his app may have open from before: it is told that the question has expired, and asks for the next
    for path, said in [("answer", {"option": 0}), ("cannot-listen", None), ("report", None)]:
        assert await phone.post(f"/questions/1/{path}", said, status=410) == {"error": "expired"}
    assert await phone.get("/questions/1/rule", status=410) == {"error": "expired"}
    question = await phone.next()
    assert question["serial"] == 2 and (await phone.next())["serial"] == 2
    answered = await phone.answer(question)
    assert not names_in(json.dumps([question, answered], ensure_ascii=False))
    await harness.tap(UID, Ans(s=1, o=0).pack(), message_id=asked.message_id)
    assert (
        answered["today"]["done"]
        == 1
        == len(await fetch(harness, "select 1 from coach.sent where outcome is not null"))
    )
    await harness.say(UID, "/today")  # the bot asks its own, with names
    assert serial_of(harness) == 3
    await harness.tap(UID, Ans(s=3, o=0).pack(), message_id=harness.last(UID).message_id)
    assert any("League of Legends" in shown.text for shown in harness.chat(UID))
    assert await phone.post("/questions/3/answer", {"option": 0}, status=410) == {"error": "expired"}  # nor his answer


# ------------------------------------------------------------------------------------------------- his words


async def test_a_word_that_is_a_name_is_left_out_with_its_sentence(harness):
    learner = await make_learner(harness.pool, harness.content)
    on_game, other = await stage(harness.pool, theme(harness.content), {"interest": "lol"}, {"interest": "tech"})
    await say(harness.pool, on_game, sentence="Ahri ___ a lane.", full_sentence="Ahri wards a lane.")
    await say(harness.pool, other, sentence="Viktor ___ a bug.", full_sentence="Viktor fixes a bug.")
    his = [("Ahri", "Ари, героиня", on_game), ("ward", "вард", on_game), ("bug", "ошибка", other)]
    his.append(("champion", "чемпион в League of Legends", None))
    async with harness.pool.connection() as conn:
        for word, translation, exercise_id in his:
            await conn.execute(
                "insert into coach.word (learner_id, word, translation, exercise_id, added_at, due_day)"
                " values (%s, %s, %s, %s, %s, 1)",
                (learner.id, word, translation, exercise_id, T0),
            )
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert await words.counts(tx) == words.Counts(4, 4)
        named_id = (await words.next_due(tx)).id
    hiding = harness.contents.hiding_names()
    async with learner_tx(harness.pool, hiding, UID, T0) as tx:
        assert await words.counts(tx) == words.Counts(2, 2)
        assert [word.word for word in await words.page(tx, 0, 15)] == ["bug", "ward"]
        assert [word.word for word in await words.due(tx, 10)] == ["ward", "bug"]
        assert await words.get_due(tx, named_id, 1) is None
    phone = await App(harness, contents=hiding).phone_of(learner.id)
    shown = await phone.get("/words")
    assert (shown["total"], shown["due"]) == (2, 2)
    examples = {word["word"]: word["example"] for word in shown["words"]}
    assert examples == {"ward": None, "bug": "Viktor fixes a bug."}
    harness.contents = harness.deps.contents = hiding
    await harness.say(UID, "/today")
    await harness.tap(UID, Wd(k="go").pack(), message_id=harness.last(UID).message_id)
    front = harness.last(UID).text
    assert "ward" in front and "Ahri" not in front


# ------------------------------------------------------------------------------------------------- his topics


def pressed(harness: Harness) -> dict[str, str]:
    """The buttons of the bot's last message: what each does, by its label."""
    shown = harness.last(UID)
    return dict(zip(shown.labels, shown.buttons, strict=True))


ONE, ONE_ON = texts_ru.INTEREST_GAMES, texts_ru.ONB_PICKED.format(label=texts_ru.INTEREST_GAMES)


async def test_the_bot_offers_the_games_as_one_topic(harness):
    harness.contents = harness.deps.contents = harness.contents.hiding_names()
    await harness.say(UID, "/start")
    for tap in (Onb(k="greeting", v="go"), Onb(k="language", v="en")):
        await harness.tap(UID, tap.pack(), message_id=harness.last(UID).message_id)
    first = harness.last(UID).message_id

    async def tap(value: str) -> list[str]:
        await harness.tap(UID, Onb(k="interests", v=value).pack(), message_id=first)
        assert harness.last(UID).message_id == first and harness.last(UID).text == texts_ru.ONB_INTERESTS
        assert not names_in(" ".join(harness.last(UID).labels))
        [row] = await fetch(harness, "select interests from coach.learner where tg_user_id = %s", UID)
        return list(row["interests"])

    assert ONE in pressed(harness) and texts_ru.BUTTON_GAMES not in pressed(harness)
    assert await tap("games") == [*GAMES] and ONE_ON in pressed(harness)
    assert await tap("tech") == [*GAMES, "tech"]
    assert await tap("games") == ["tech"] and ONE in pressed(harness)
    assert await tap("lol") == ["lol", "tech"] and ONE_ON in pressed(harness)  # a button of the games' old list
    assert await tap("back") == ["lol", "tech"]
    assert await tap("games") == ["tech"]


async def test_the_profile_names_the_games_as_one_topic(harness):
    await make_learner(harness.pool, harness.content, interests=["lol", "overwatch"])
    harness.contents = harness.deps.contents = harness.contents.hiding_names()
    await harness.say(UID, "/profile")
    shown = harness.last(UID)
    assert shown.text.count(ONE) == 1 and not names_in(shown.text)

    async def tap(value: str) -> list[str]:
        await harness.tap(UID, Prof(k="int", v=value).pack(), message_id=shown.message_id)
        assert not names_in(harness.last(UID).text + " ".join(harness.last(UID).labels))
        [row] = await fetch(harness, "select interests from coach.learner where tg_user_id = %s", UID)
        return list(row["interests"])

    assert await tap("menu") == ["lol", "overwatch"] and pressed(harness)[ONE_ON] == Prof(k="int", v="games").pack()
    assert await tap("games") == ["lol", "overwatch"]  # the last topic stays
    assert await tap("general") == ["general", "lol", "overwatch"]
    assert await tap("games") == ["general"] and ONE in pressed(harness)
    assert await tap("games") == ["general", *GAMES]
    assert await tap("knitting") == ["general", *GAMES]


async def test_the_app_offers_the_games_as_one_topic(harness):
    phone = App(harness, contents=harness.contents.hiding_names()).phone()
    await phone.sign_up()
    start = (await phone.put("/start/language", {"language": "en"}))["start"]
    offered = {each["id"]: each for each in start["interests"]}
    assert [*offered] == ["general", "games", *(name for name in INTERESTS if name not in ("general", *GAMES))]
    assert offered["games"] == {"id": "games", "label": ONE, "game": False}  # no name of a game: nothing to say of it
    assert await phone.put("/start/interests", {"interests": ["lol"]}, status=400) == {"error": "bad"}
    home = await phone.put("/start/interests", {"interests": ["games", "tech"]})
    assert home["start"]["picked"] == ["games", "tech"]
    me = (await phone.post("/start/level", {"level": "zero"}))["me"]
    assert me["interests"] == ["games", "tech"] and "lol" not in {each["id"] for each in me["interests_offered"]}
    assert (await fetch(harness, "select interests from coach.learner"))[0]["interests"] == [*GAMES, "tech"]


@pytest.mark.parametrize(
    "picked, kept",
    [
        (["games", "tech"], ["overwatch", "tech", "custom"]),  # the one he chose in the bot is still the one
        (["tech"], ["tech", "custom"]),
    ],
)
async def test_the_app_keeps_the_game_he_chose_in_the_bot(harness, picked, kept):
    columns = {"interests": ["overwatch", "custom"], "custom_interest": "chess"}
    learner = await make_learner(harness.pool, harness.content, **columns)
    phone = await App(harness, contents=harness.contents.hiding_names()).phone_of(learner.id)
    assert (await phone.get("/home"))["me"]["interests"] == ["games"]
    me = (await phone.patch({"interests": picked}))["me"]
    assert me["interests"] == picked
    assert (await fetch(harness, "select interests from coach.learner"))[0]["interests"] == kept


async def test_the_day_s_line_speaks_of_games_in_general_words(pool, content, contents):
    from tests.shell.test_day_line import line, on_day  # its helpers

    said = {}
    for hidden in (False, True):
        given = contents.hiding_names() if hidden else contents
        async with pool.connection() as conn:
            await conn.execute("delete from coach.learner")
        said[hidden] = await line(pool, content, given, on_day(content, 5), "rrw", interests=["lol"], interest="lol")
    assert said[False].endswith(day_tails.tail("lol", day_tails.MISSED, 5, texts_ru))
    assert said[True].endswith(day_tails.tail("general", day_tails.MISSED, 5, texts_ru))


async def test_both_places_share_one_copy_of_the_content(pool, content, contents):
    """The app may hide names where the bot does not: the content is not fetched a second time for that."""
    await make_learner(pool, content)
    async with learner_tx(pool, contents.hiding_names(), UID, T0) as tx:
        held = tx.content.themes
        assert tx.names_hidden
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx.content.themes is held and not tx.names_hidden
