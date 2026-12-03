"""The day's question slots."""

from coach.engine.notebook import DayState, Notebook
from coach.engine.plan import in_first_theme_period
from coach.engine.reviews import days_overdue
from coach.engine.rules import RULES, Rules


def effective_questions(nb: Notebook, rules: Rules = RULES) -> int:
    """The questions a day in force: ``fast_start_questions`` until the last day of a fast start, else his setting."""
    if nb.fast_start_until is not None and nb.day <= nb.fast_start_until:
        return rules.fast_start_questions
    return nb.questions_per_day


def overdue_reviews(nb: Notebook) -> list[str]:
    """The ids of the themes whose review was due before today, the most overdue first, then by id."""
    overdue = [(-days_overdue(p, nb.day), p.theme_id) for p in nb.progress.values() if days_overdue(p, nb.day) >= 1]
    return [theme_id for _, theme_id in sorted(overdue)]


def day_slots(nb: Notebook, rules: Rules = RULES) -> DayState:
    """A fresh day's main, side and overflow slots. The first theme's period is all main slots. At one question a day,
    days ``side_days_at_one`` of each week since the setting took effect have a side slot instead of the main one;
    otherwise ``side_slots`` of the questions are side slots and the rest main. Overflow slots are main slots that
    serve overdue reviews."""
    questions = effective_questions(nb, rules)
    if in_first_theme_period(nb):
        return DayState(main_slots=questions)
    if questions == 1:
        week_day = (nb.day - nb.setting_since) % 7 + 1
        side = 1 if week_day in rules.side_days_at_one else 0
    else:
        side = rules.side_slots[questions]
    main = questions - side
    return DayState(main_slots=main, side_slots=side, overflow_slots=_overflow(nb, main, rules))


def _overflow(nb: Notebook, main: int, rules: Rules) -> int:
    """How many of ``main`` slots serve overdue reviews: ``overflow_slots_at_one`` at ``overflow_one_at`` overdue
    reviews, ``overflow_slots_at_two`` from ``overflow_two_at``; a returning learner who is catching up gets
    ``catch_up_slots`` instead, never more than are overdue."""
    overdue = len(overdue_reviews(nb))
    if nb.catching_up:
        return min(rules.catch_up_slots, main, overdue)
    if overdue < rules.overflow_one_at:
        return 0
    if overdue < rules.overflow_two_at:
        return min(rules.overflow_slots_at_one, main)
    return min(rules.overflow_slots_at_two, main)
