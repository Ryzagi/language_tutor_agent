"""The rules of the ``wider<N>_*`` files: more exercises in an interest for every theme such a file holds, so that a
learner who picked the interest meets it in most of a theme's questions."""

from collections import Counter
from collections.abc import Collection, Sequence

from coach.content.course import CourseTheme
from coach.content.model import Exercise, ExerciseKind
from coach.engine.levels import Level

PER_INTEREST = 8  # the exercises a file adds to a theme in each of its interests
CONTRASTS = 2  # how many of those are contrast exercises, where the theme's notes list a contrast
GAP_KINDS = (ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD)


def wider_faults(
    theme: CourseTheme, before: Sequence[Exercise], added: Sequence[Exercise], interests: Collection[str] | None = None
) -> list[tuple[str, str]]:
    """The rules the exercises ``added`` to ``theme`` by one file break, each as (rule, where); empty when they keep
    them all. ``before`` holds the theme's exercises numbered before them; ``interests``, when given, are the file's.

    PER_INTEREST in each interest ("count"), CONTRASTS of them contrast exercises when the notes list a contrast, else
    none ("contrast"), each of which offers a listed contrast's tag ("contrast-tag"); in each interest at least two
    kinds, and no kind the theme never used ("kinds"); 3 options at A0 to A2, 3 or 4 above ("options"); each wrong
    option on a tag of the notes ("tags"), in a gap all of one slot ("slot"); in each interest the right option in at
    least three places, in none more than half the time ("right-place")."""
    slot_of = {m.tag: m.slot for m in theme.notes.mistakes}
    contrast_tags = {c.tag for c in theme.notes.contrast}
    found = []
    counts = Counter(e.interest for e in added)
    if interests is not None and set(counts) != set(interests):
        found.append(("interests", str(sorted(counts))))
    for interest, count in counts.items():
        ours = [e for e in added if e.interest == interest]
        where = f"{theme.id} {interest}"
        if count != PER_INTEREST:
            found.append(("count", f"{where}: {count}"))
        if sum(e.contrast for e in ours) != (CONTRASTS if contrast_tags else 0):
            found.append(("contrast", where))
        if len({e.kind for e in ours}) < min(2, len({e.kind for e in before})):
            found.append(("kinds", where))
        places = Counter(next(n for n, o in enumerate(e.options) if o.right) for e in ours)
        if len(places) < 3 or max(places.values()) > PER_INTEREST // 2:
            found.append(("right-place", f"{where}: {dict(places)}"))
    for e in added:
        wrong = [o.tag for o in e.options if not o.right]
        if e.kind not in {b.kind for b in before}:
            found.append(("kinds", f"{e.key}: {e.kind}"))
        if len(e.options) not in ((3,) if theme.level <= Level.A2 else (3, 4)):
            found.append(("options", e.key))
        if not set(wrong) <= set(slot_of):
            found.append(("tags", f"{e.key}: {wrong}"))
        elif e.kind in GAP_KINDS and len({slot_of[tag] for tag in wrong if tag is not None}) > 1:
            found.append(("slot", f"{e.key}: {wrong}"))
        if e.contrast and contrast_tags.isdisjoint(wrong):
            found.append(("contrast-tag", e.key))
    return found
