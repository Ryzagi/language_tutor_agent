"""Notes that hold a mistake more than any order on their theme takes, for the tests that need one left out."""

from coach.content.model import Content, Mistake
from coach.store.notes import usable_tags
from tests.pipeline.samples import notes_for

SPARE = 4  # more than the 3 wrong options of an order from B1


def with_spare_mistakes(content: Content, theme_id: str) -> tuple[Mistake, ...]:
    """The mistakes of ``notes_for`` on the live theme ``theme_id``, then more in their shape, on the next tags the
    theme may use, until there are ``SPARE``: since the fewest mistakes became 2, ``notes_for`` holds 3, which an order
    from B1 takes whole. The fourth has a reason from Russian, as the sample's even-numbered ones (from 0) have none."""
    mistakes = list(notes_for(content, theme_id).mistakes)
    taken = {mistake.tag for mistake in mistakes}
    spare = (tag for tag in usable_tags(content, theme_id) if tag not in taken)
    while len(mistakes) < SPARE:
        tag = next(spare)
        mistakes.append(
            Mistake(
                tag,
                f"Ошибка {tag}: не та форма.",
                f"The {tag} mistake: the wrong form.",
                f"She go there every day ({tag}).",
                f"She goes there every day ({tag}).",
                "В русском здесь другая форма." if len(mistakes) % 2 else None,
            )
        )
    return tuple(mistakes)
