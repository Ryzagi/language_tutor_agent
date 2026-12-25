"""Opening requests, ending runs and the level offers, shared by the facade and the answers."""

from dataclasses import replace

from coach.engine.effects import Effect, LevelUpCheckOffer, MoveDownOffer
from coach.engine.level_change import can_move_down
from coach.engine.level_evidence import declined, has_level_above, offer_due
from coach.engine.levels import above, below
from coach.engine.notebook import (
    PASSED_STATES,
    ExerciseRequest,
    LevelUpCheck,
    Notebook,
    Purpose,
    progress_of,
    with_progress,
)
from coach.engine.rules import RULES, Rules
from coach.engine.themes import ThemeMap


def _level_offer(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the offer the level counters bring today, and the offer to report: a move down, or a level-up check
    put under way; none when no offer is due, when a move down is due and every theme of the level below is done
    (``can_move_down``), or when a check is due at the map's last level."""
    due = offer_due(nb, rules)
    if due == "down":
        if not can_move_down(nb, tmap):
            return nb, []
        down = below(nb.level)
        assert down is not None
        return replace(nb, move_down_offered=True), [MoveDownOffer(down)]
    if due == "up" and has_level_above(nb, tmap):
        up = above(nb.level)
        assert up is not None
        return replace(nb, level_up_check=LevelUpCheck()), [LevelUpCheckOffer(up)]
    return nb, []


def _end_run(nb: Notebook, req: ExerciseRequest) -> Notebook:
    """``nb`` with the test-out or level-up check that ``req`` belongs to ended without using it up: the test-out's
    theme may be tried again, and the level-up check goes back to offered with nothing asked, so his "Take the check"
    button starts it again. Any other request belongs to no run."""
    if req.purpose is Purpose.TEST_OUT:
        p = progress_of(nb, req.theme_id)
        return replace(with_progress(nb, replace(p, test_out_used=False)), test_out=None)
    if req.purpose is Purpose.LEVEL_UP_CHECK:
        return replace(nb, level_up_check=LevelUpCheck())
    return nb


def _up_declined(nb: Notebook, rules: Rules) -> Notebook:
    """``nb`` with the level-up check declined or failed: it is over, and the Up counter is back at 0 and quiet for
    ``quiet_days``."""
    return replace(nb, level_up_check=None, counters=declined(nb.counters, "up", nb.day, rules))


def _level_up_check_request(nb: Notebook, tmap: ThemeMap) -> ExerciseRequest | None:
    """The next question of the level-up check: with k questions asked, the k-th of the unseen themes of the level
    above his (``_unseen_above``) not unservable today, from the first again when there are fewer of them than
    questions; None when there is none. Callers tell the two cases apart with ``_unseen_above``."""
    servable = [theme_id for theme_id in _unseen_above(nb, tmap) if theme_id not in nb.today.unservable]
    if not servable:
        return None
    assert nb.level_up_check is not None
    return ExerciseRequest(servable[nb.level_up_check.asked % len(servable)], Purpose.LEVEL_UP_CHECK, planned=False)


def _unseen_above(nb: Notebook, tmap: ThemeMap) -> list[str]:
    """The unseen themes of the level above his, in map order. A theme is unseen when it has not passed and has had no
    main answer. A check's own answers do neither, but a late main answer given while its question is open can take
    the last one (``_next_in_run`` then ends the check)."""
    up = above(nb.level)
    assert up is not None
    return [
        p.theme_id
        for p in (progress_of(nb, theme.id) for theme in tmap.at(up))
        if p.state not in PASSED_STATES and p.main_answers == 0
    ]


def _serve(nb: Notebook, req: ExerciseRequest) -> tuple[Notebook, ExerciseRequest]:
    """``nb`` with ``req`` open under the next serial, and that stamped request. The only place a serial is issued."""
    serial = nb.serial + 1
    req = replace(req, serial=serial)
    return replace(nb, serial=serial, today=replace(nb.today, open=req)), req
