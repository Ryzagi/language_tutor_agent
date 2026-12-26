"""The JSON codec: a stored notebook, request or placement loads back with the same values and the same types."""

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import replace

import pytest

import coach.sim.run as sim_run
from coach.engine import placement as P
from coach.engine.codec import (
    CODEC_VERSION,
    CodecError,
    notebook_from_json,
    notebook_to_json,
    placement_from_json,
    placement_to_json,
    request_from_json,
    request_to_json,
)
from coach.engine.levels import Level
from coach.engine.notebook import (
    ExerciseRequest,
    FocusThread,
    LevelCounters,
    LevelUpCheck,
    Outcome,
    Purpose,
    SideKind,
    TagHit,
    TestOut,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.session import new_notebook
from coach.sim.learner import LearnerModel
from coach.sim.run import Run, simulate
from tests.fixtures.maps import full_map

TMAP = full_map(0)
DAYS = (1, 2, 8, 15, 30, 60)
JSON_TYPES = (dict, list, str, int, float, bool, type(None))


def same(a, b, path="nb"):
    """``a`` equals ``b`` with the same type at every level. ``==`` alone takes "active" for ThemeState.ACTIVE and
    3 for Level.B1, and skips ExerciseRequest.serial (compare=False); dataclasses.fields lists it all the same."""
    assert type(a) is type(b), f"{path}: {type(a).__name__} is not {type(b).__name__}"
    if dataclasses.is_dataclass(a):
        for f in dataclasses.fields(a):
            same(getattr(a, f.name), getattr(b, f.name), f"{path}.{f.name}")
    elif isinstance(a, Mapping):
        assert set(a) == set(b), path
        for key in a:
            same(a[key], b[key], f"{path}[{key!r}]")
    elif isinstance(a, (tuple, list)):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]")
    elif isinstance(a, frozenset):
        same(sorted(a), sorted(b), path)
    else:
        assert a == b, path


def json_native(value, path="data"):
    assert type(value) in JSON_TYPES, f"{path}: {type(value).__name__}"
    if type(value) is dict:
        for key, item in value.items():
            assert type(key) is str, path
            json_native(item, f"{path}[{key!r}]")
    elif type(value) is list:
        for i, item in enumerate(value):
            json_native(item, f"{path}[{i}]")


def stored(data):
    """``data`` as the database gives it back: through JSON text."""
    return json.loads(json.dumps(data))


@pytest.fixture(scope="module")
def simulated():
    """Every notebook the simulator's next_request returned on DAYS: a correctly placed B1 learner at 5 a day."""
    seen = {}
    real = sim_run.next_request

    def spy(*args):
        nb, req = real(*args)
        if nb.day in DAYS:
            seen.setdefault(nb.day, []).append(nb)
        return nb, req

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sim_run, "next_request", spy)
        simulate(Run(60, 5, Level.B1, LearnerModel(ability=3.5), seed=1), TMAP)
    return seen


@pytest.mark.parametrize("day", DAYS)
def test_a_simulated_notebook_loads_back_with_the_same_types(simulated, day):
    notebooks = simulated[day]
    assert any(nb.today.open is not None and nb.today.open.serial > 0 for nb in notebooks)
    for nb in notebooks:
        data = notebook_to_json(nb)
        json_native(data)
        loaded = notebook_from_json(stored(data))
        same(nb, loaded)
        assert loaded.serial == nb.serial
        if nb.today.open is not None:
            assert loaded.today.open.serial == nb.today.open.serial
        assert notebook_to_json(loaded) == data


def rich():
    """A B1 notebook with every optional part filled, which the simulator never produces (it answers every question
    and never meets an empty stock). Not a state the engine would reach: the codec only carries values."""
    nb = new_notebook(Level.B1, TMAP)
    late = ExerciseRequest("a2-03", Purpose.SPOT_CHECK, side_kind=SideKind.PREREQ_CHECK, serial=7)
    focus = ExerciseRequest("", Purpose.FOCUS, family="f10", prefer_tag="t-a2-03", serial=8)
    return replace(
        nb,
        serial=8,
        pending_questions_per_day=5,
        counters=LevelCounters(down=2, up=1, down_quiet_until=20, too_easy_on=1),
        recent_side=(SideKind.FOCUS,),
        urgent_checks=("a2-03",),
        tag_hits=(TagHit("t-a2-03", "f10", "a2-03", "b1-01", 1),),
        tag_triggered_on={"a2-03": 1},
        focus=FocusThread("f10", started_on=1, last_slot_on=1),
        test_out=TestOut("b1-02", right=2),
        level_up_check=LevelUpCheck(asked=1, right=1),
        today=replace(
            nb.today,
            open=focus,
            late=late,
            unservable=frozenset({"family:f4", "b1-03"}),
            extras_theme="b1-01",
            extras_left=1,
            extras_avoid_kind="fill_gap",
        ),
    )


def test_every_optional_part_survives():
    nb = rich()
    data = notebook_to_json(nb)
    json_native(data)
    assert (data["v"], CODEC_VERSION) == (1, 1)
    assert (data["level"], data["progress"]["b1-01"]["state"]) == (3, "active")  # enum values; a Level as its int
    assert data["today"]["unservable"] == ["b1-03", "family:f4"]  # a frozenset as a sorted list
    # defaults too, in every part but the themes
    assert set(data["counters"]) == {f.name for f in dataclasses.fields(LevelCounters)}
    loaded = notebook_from_json(stored(data))
    same(nb, loaded)
    assert (loaded.today.open.serial, loaded.today.late.serial) == (8, 7)


def test_a_string_where_an_enum_belongs_is_caught():
    nb = new_notebook(Level.B1, TMAP)
    # what a decoder that forgets the types gives back: == cannot tell it from the original
    naive = replace(with_progress(nb, replace(progress_of(nb, "b1-01"), state="active")), level=3)
    assert naive == nb
    with pytest.raises(AssertionError):
        same(nb, naive)
    data = stored(notebook_to_json(nb))
    data["progress"]["b1-01"]["state"] = "actve"
    with pytest.raises(CodecError, match="state"):
        notebook_from_json(data)


MALFORMED = {  # a change to the stored data -> what the CodecError message names
    "unknown version": (lambda d: d.update(v=2), "version"),
    "no version": (lambda d: d.pop("v"), "version"),
    "a level as its label": (lambda d: d.update(level="B1"), "level"),
    "a required field missing": (lambda d: d.pop("questions_per_day"), "questions_per_day"),
    "an int as a string": (lambda d: d["progress"]["b1-01"].update(counter="5"), "counter"),
    "a frozenset as an int": (lambda d: d["progress"]["b1-01"].update(answer_days=3), "answer_days"),
    "a frozenset as a string": (lambda d: d["today"].update(unservable="b1-03"), "unservable"),
    "a bool for an int": (lambda d: d["today"].update(answered=True), "answered"),
    "an unknown field": (lambda d: d.update(colour="red"), "colour"),
}


@pytest.mark.parametrize("case", list(MALFORMED))
def test_a_malformed_notebook_raises_codec_error(case):
    change, named = MALFORMED[case]
    data = stored(notebook_to_json(rich()))
    change(data)
    with pytest.raises(CodecError, match=named):
        notebook_from_json(data)


def test_a_missing_field_takes_its_default():
    # a notebook stored before a field existed, such as Task 2's serials or Task 4's unservable
    data = stored(notebook_to_json(rich()))
    for part, key in [
        (data, "serial"),
        (data, "counters"),
        (data["today"], "unservable"),
        (data["today"]["open"], "serial"),
        (data["progress"]["b1-01"], "started_on"),
    ]:
        del part[key]
    nb = notebook_from_json(data)
    assert (nb.serial, nb.today.open.serial, progress_of(nb, "b1-01").started_on) == (0, 0, None)
    same(nb.today.unservable, frozenset())
    same(nb.counters, LevelCounters())


def test_a_stored_theme_leaves_out_the_fields_that_hold_their_default():
    # a notebook has a theme for every theme of the map and most are untouched: storing every default made it 130 KB,
    # read from the database on every tap
    nb = replace(
        new_notebook(Level.B1, TMAP),
        progress={
            "x": ThemeProgress("x", ThemeState.ASSUMED_KNOWN),
            "y": ThemeProgress("y", ThemeState.ACTIVE, counter=3, answer_days=frozenset({2, 1}), signals=(True, False)),
            "z": ThemeProgress("z", ThemeState.PASSED_REPEATING, review_step=0, review_due=0, opening_broken=True),
        },
    )
    data = notebook_to_json(nb)
    assert data["progress"] == {
        "x": {"theme_id": "x", "state": "assumed_known"},
        "y": {"theme_id": "y", "state": "active", "counter": 3, "answer_days": [1, 2], "signals": [True, False]},
        # 0 is not the default None of review_due, and is kept
        "z": {"theme_id": "z", "state": "passed_repeating", "opening_broken": True, "review_due": 0},
    }
    same(notebook_from_json(stored(data)), nb)
    # the notebook's own fields are all stored, defaults too: SQL reads paused, level and questions_per_day there
    assert {"paused", "level", "questions_per_day", "pending_questions_per_day", "missed_days"} <= set(data)
    assert data["today"]["answered"] == 0  # and so are the other parts


def test_the_defaults_a_stored_theme_leaves_out_are_these():
    # a left-out field loads as its default, so these defaults are part of what is stored: changing one would change
    # every stored notebook. A new field with its own default is fine; add it here.
    defaults = {f.name: f.default for f in dataclasses.fields(ThemeProgress) if f.default is not dataclasses.MISSING}
    assert defaults == {
        "origin": "level",
        "counter": 0,
        "answer_days": frozenset(),
        "main_answers": 0,
        "opening_right": 0,
        "opening_broken": False,
        "answers_since_start": 0,
        "started_on": None,
        "test_out_used": False,
        "entry_check": False,
        "paused_on": None,
        "resume_ready": False,
        "paused_by_move_down": False,
        "passed_on": None,
        "repeat_chosen": False,
        "review_step": 0,
        "review_due": None,
        "last_review_on": None,
        "signals": (),
        "checked_right_on": None,
        "checked_kind": None,
        "suspect_on": None,
    }


def test_a_request_round_trips_with_its_serial():
    req = ExerciseRequest(
        "b1-01",
        Purpose.SPOT_CHECK,
        contrast=True,
        prefer_tag="t-a2-03",
        avoid_kind="fill_gap",
        show_rule_card=True,
        side_kind=SideKind.CONFIRM_CHECK,
        serial=12,
    )
    data = request_to_json(req)
    json_native(data)
    assert (data["v"], data["purpose"], data["serial"]) == (CODEC_VERSION, "spot_check", 12)
    loaded = request_from_json(stored(data))
    same(req, loaded)
    assert replace(loaded, serial=0) == req  # == ignores the serial: only the walk above compares it


def test_a_placement_round_trips_with_its_answers_and_float_weights():
    a2 = P.PlacementItem("a2-03-1", "a2-03", Level.A2)
    b1 = P.PlacementItem("b1-02-1", "b1-02", Level.B1)
    pl = P.record(P.record(P.start(), a2, Outcome.WRONG, "t-a2-03"), b1, Outcome.DONT_KNOW)
    data = placement_to_json(pl)
    json_native(data)
    assert data["v"] == CODEC_VERSION
    loaded = placement_from_json(stored(data))
    same(pl, loaded)
    assert P.result(loaded) is P.result(pl)
    data["weights"][0] = 0  # a JSON integer where a float belongs
    assert type(placement_from_json(data).weights[0]) is float
