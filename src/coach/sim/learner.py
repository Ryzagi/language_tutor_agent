"""A modelled learner for the simulator: how hard each theme is for him, and how he answers a request."""

import math
import random
from dataclasses import dataclass

from coach.engine.levels import Level
from coach.engine.notebook import Answer, ExerciseRequest, Outcome, Purpose
from coach.engine.requests import KIND_FOR
from coach.engine.themes import ThemeMap

_HOLE_PENALTY = 1.5  # a hole below his placed level starts this much harder
_RULE_CARD_HELP = 0.3  # the first rule card of a theme makes it this much easier
_CONTRAST_PENALTY = 0.3  # a contrast exercise is this much harder
_FLOOR_BELOW_ABILITY = 2.0  # practice lowers a theme's difficulty no further than his ability less this


@dataclass(frozen=True)
class LearnerModel:
    ability: float
    learn: float = 0.15  # difficulty lost per answer, down to the floor
    idk: float = 0.5  # share of the questions he cannot answer that he declines with "I don't know"
    hole_share: float = 0.15  # share of the themes below his placed level that are holes
    forget: float = 0.01  # difficulty regained per day without an answer, up to the theme's start
    options: int = 4  # options of a question, so a guess is right one time in this many
    slope: float = 1.3


class SimLearner:
    """A learner whose chance of a right answer falls with the theme's difficulty above his ability. A theme starts
    at its level plus a half, give or take; practice makes it easier and time away harder again."""

    def __init__(self, model: LearnerModel, tmap: ThemeMap, placed: Level, seed: int) -> None:
        self._model = model
        self._tmap = tmap
        self._rng = random.Random(seed)
        ids = sorted(tmap.themes)
        self._start = {tid: tmap.get(tid).level + 0.5 + self._rng.gauss(0, 0.3) for tid in ids}
        lower = [tid for tid in ids if tmap.get(tid).level < placed]
        for tid in self._rng.sample(lower, round(model.hole_share * len(lower))):
            self._start[tid] += _HOLE_PENALTY
        self._difficulty = dict(self._start)
        self._last_day: dict[str, int] = {}
        self._cards_seen: set[str] = set()
        self._last_wrong: dict[str, str] = {}  # family -> theme he last answered wrong in it
        self._first_of_family: dict[str, str] = {}  # family -> its first theme in map order
        for level in Level:
            for theme in tmap.at(level):
                for tag in theme.tags:
                    family = tmap.family(tag)
                    if family is not None:
                        self._first_of_family.setdefault(family, theme.id)

    def answer(self, request: ExerciseRequest, day: int) -> Answer:
        """His answer to ``request`` on ``day``. A focus request is answered on the theme of its family he last got
        wrong, else the family's first theme, and the answer names that theme."""
        m = self._model
        theme = self._tmap.get(self._theme_for(request))
        d = self._difficulty[theme.id]
        if theme.id in self._last_day:
            d = min(self._start[theme.id], d + m.forget * (day - self._last_day[theme.id]))
        if request.show_rule_card and theme.id not in self._cards_seen:
            self._cards_seen.add(theme.id)
            d -= _RULE_CARD_HELP
        x = d + _CONTRAST_PENALTY if request.contrast else d
        s = _sigmoid(m.slope * (m.ability - x))
        p_right = s + (1 - s) * (1 - m.idk) / m.options
        p_idk = (1 - s) * m.idk
        u = self._rng.random()
        chosen_tag = None
        if u < p_right:
            outcome = Outcome.RIGHT
        elif u < p_right + p_idk:
            outcome = Outcome.DONT_KNOW
        else:
            outcome = Outcome.WRONG
            chosen_tag = theme.tags[0] if theme.tags else None
        self._difficulty[theme.id] = max(d - m.learn, min(d, m.ability - _FLOOR_BELOW_ABILITY))
        self._last_day[theme.id] = day
        if chosen_tag is not None and (family := self._tmap.family(chosen_tag)) is not None:
            self._last_wrong[family] = theme.id
        return Answer(theme.id, KIND_FOR[request.purpose], outcome, chosen_tag)

    def _theme_for(self, request: ExerciseRequest) -> str:
        """The theme he answers ``request`` on."""
        if request.purpose is not Purpose.FOCUS:
            return request.theme_id
        assert request.family is not None
        return self._last_wrong.get(request.family) or self._first_of_family[request.family]


def _sigmoid(z: float) -> float:
    """The logistic function, without overflow for large ``|z|``."""
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)
