"""Ready-made inputs for the pipeline's tests, built on the fixture content."""

from dataclasses import replace
from typing import Any, NamedTuple

from coach.content.model import Content, Contrast, Exercise, ExerciseKind, Mistake, ThemeInfo, ThemeType, WriterNotes
from coach.engine.levels import Level
from coach.pipeline.candidate import CandidateDraft, OptionDraft
from coach.pipeline.orders import Order
from coach.store.notes import MISTAKES, usable_tags


def notes_for(content: Content, theme_id: str) -> WriterNotes:
    """Valid notes for the live theme ``theme_id``: a mistake on each of its own tags, then on the other usable tags in
    map order, two more mistakes than the fewest: four, one more than an order from B1 takes, so a test can leave one
    out of an order, or drop one other than the first and still hold valid notes; and one contrast entry, tied to the
    first mistake. All in one slot, ``MAIN_SLOT``, as notes stored before slots existed read."""
    own = content.tmap.get(theme_id).tags
    tags = [*own, *(tag for tag in usable_tags(content, theme_id) if tag not in own)][: MISTAKES[0] + 2]
    return WriterNotes(
        ThemeType.GRAMMAR,
        f"Whether the learner picks the form the theme {theme_id} teaches.",
        tuple(_mistake(tag, n) for n, tag in enumerate(tags)),
        (Contrast("the past simple", tags[0]),),
        ("I got / I have gotten",),
    )


def info_with_notes(content: Content, theme_id: str, **changes: Any) -> ThemeInfo:
    """The live theme ``theme_id`` holding the notes of ``notes_for``: ``changes`` replace fields of those notes, and
    ``level`` replaces the theme's level."""
    info = content.themes[theme_id]
    level = changes.pop("level", info.theme.level)
    notes = replace(notes_for(content, theme_id), **changes)
    return replace(info, theme=replace(info.theme, level=level), notes=notes)


def order_for(info: ThemeInfo, kind: ExerciseKind = ExerciseKind.FILL_GAP, **changes: Any) -> Order:
    """An order of ``kind`` on the theme of ``info``, which holds notes, shaped as ``plan_orders`` shapes one: three
    options up to A2 and four from B1, the wrong ones on the first different tags of the notes, set in "general", no
    contrast; ``changes`` replace its fields. The first tag is that of the contrast entry of ``notes_for``, so the
    order made a contrast order can serve as one."""
    assert info.notes is not None
    options = 3 if info.theme.level <= Level.A2 else 4
    tags = tuple(dict.fromkeys(mistake.tag for mistake in info.notes.mistakes))[: options - 1]
    return replace(Order(info.theme.id, kind, "general", options, tags, False), **changes)


class _Shape(NamedTuple):
    """A good exercise of one kind, as the demo pack writes that kind."""

    sentence: str
    full_sentence: str
    right: str
    wrong: tuple[str, str, str]  # the first ``options - 1`` are taken
    translation_ru: str | None  # given at A0 and A1; None for pick_meaning, whose translation would be its answer
    gloss: str


_SHAPES = {
    ExerciseKind.FILL_GAP: _Shape(
        "She ___ to work every day.",
        "She walks to work every day.",
        "walks",
        ("walk", "is walk", "walking"),
        "Она каждый день ходит на работу пешком.",
        "walk — ходить пешком",
    ),
    ExerciseKind.PICK_WORD: _Shape(
        "We ___ a lot of photos there.",
        "We took a lot of photos there.",
        "took",
        ("made", "did", "wrote"),
        "Мы там много фотографировали.",
        "photo — фотография",
    ),
    ExerciseKind.PICK_SENTENCE: _Shape(
        "Как сказать: «Она ходит на работу пешком»?",
        "She walks to work.",
        "She walks to work.",
        ("She walk to work.", "She is walk to work.", "She walking to work."),
        "Она ходит на работу пешком.",
        "walk — ходить пешком",
    ),
    ExerciseKind.PICK_REPLY: _Shape(
        "Do you walk to work?",
        "Yes, I do.",
        "Yes, I do.",
        ("Yes, I walk to.", "Yes, I am.", "Yes, I does."),
        "— Ты ходишь на работу пешком? — Да.",
        "walk — ходить пешком",
    ),
    ExerciseKind.PICK_MEANING: _Shape(
        "She walks to work.",
        "She walks to work. — Она ходит на работу пешком.",
        "Она ходит на работу пешком.",
        ("Она идёт на работу сейчас.", "Она ходила на работу пешком.", "Она любит гулять."),
        None,
        "walk — ходить пешком",
    ),
}


def draft_for(order: Order, info: ThemeInfo) -> CandidateDraft:
    """A draft that passes the free checks for ``order`` on the theme of ``info``: the right option first, then a
    wrong option on each of the order's mistakes in turn; a translation at A0 and A1 only and never for pick_meaning,
    and a gloss."""
    shape = _SHAPES[order.kind]
    right = OptionDraft(
        text=shape.right,
        right=True,
        tag=None,
        why_ru="Так верно: здесь нужна форма этой темы.",
        why_en="This is right: the form of this theme fits here.",
    )
    wrong = [
        OptionDraft(
            text=text,
            right=False,
            tag=tag,
            why_ru=f"Ошибка {tag}: эта форма здесь не подходит.",
            why_en=f"The {tag} mistake: this form does not fit here.",
        )
        for tag, text in zip(order.mistakes, shape.wrong[: len(order.mistakes)], strict=True)
    ]
    return CandidateDraft(
        sentence=shape.sentence,
        full_sentence=shape.full_sentence,
        options=[right, *wrong],
        translation_ru=shape.translation_ru if info.theme.level <= Level.A1 else None,
        gloss=shape.gloss,
    )


def written(exercise: Exercise) -> tuple[Order, CandidateDraft]:
    """A demo exercise as the writer would have handed it back, with the order it answers: its own kind, interest,
    contrast and number of options, and the tags of its wrong options."""
    order = Order(
        exercise.theme_id,
        exercise.kind,
        exercise.interest,
        len(exercise.options),
        tuple(o.tag for o in exercise.options if o.tag is not None),
        exercise.contrast,
    )
    options = [
        OptionDraft(text=o.text, right=o.right, tag=o.tag, why_ru=o.why_ru, why_en=o.why_en) for o in exercise.options
    ]
    draft = CandidateDraft(
        sentence=exercise.sentence,
        full_sentence=exercise.full_sentence,
        options=options,
        translation_ru=exercise.translation_ru,
        gloss=exercise.gloss,
    )
    return order, draft


def _mistake(tag: str, n: int) -> Mistake:
    return Mistake(
        tag,
        f"Ошибка {tag}: не та форма.",
        f"The {tag} mistake: the wrong form.",
        f"She go there every day ({tag}).",
        f"She goes there every day ({tag}).",
        "В русском здесь другая форма." if n % 2 else None,
    )
