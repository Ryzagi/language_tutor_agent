"""What a learner is told while the stored content holds no live theme of the language he learns
(``LearnerTx.course_away``), whatever he asked for that needs its course: that the course is being updated. His notebook
stays as it is and his days stand still until the language is back (``days.advance``)."""

from coach.flow.out import Out, Screen, Send
from coach.render import texts
from coach.store.learners import LearnerTx


def told(tx: LearnerTx) -> list[Out]:
    """The one message, with the language named."""
    t = texts.of(tx.learner.language_code)
    return [Send(Screen(t.COURSE_AWAY.format(language=texts.language_of(tx.learner.lang, t))))]
