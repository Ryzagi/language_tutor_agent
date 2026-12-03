"""The day's question slots."""

from coach.engine.notebook import Notebook
from coach.engine.rules import RULES, Rules


def effective_questions(nb: Notebook, rules: Rules = RULES) -> int:
    """The questions a day in force: ``fast_start_questions`` until the last day of a fast start, else his setting."""
    if nb.fast_start_until is not None and nb.day <= nb.fast_start_until:
        return rules.fast_start_questions
    return nb.questions_per_day
