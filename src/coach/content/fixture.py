"""Synthetic fixture content for tests and development: 26 themes from A0 to C2 with their rule cards, generated
exercises and a placement pool. The rule cards are written for the fixture; every exercise and placement text is made
up. Sentences, titles and explanations hold ``<``, ``>`` or ``&``, so a screen that shows content without
``html.escape`` fails its test."""

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from coach.content.model import Exercise, ExerciseKind, Option, PlacementQuestion, ThemeInfo
from coach.engine.levels import Level
from coach.engine.placement import PlacementItem
from coach.engine.themes import Risk, Theme

PLACEMENT_PER_THEME = 3  # the last one is held back (§10)
_KINDS = tuple(ExerciseKind)
_INTERESTS = ("general", "lol", "tech")
_LONG_KINDS = frozenset({ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_MEANING})  # options listed A to D (§14)
_WRONG_MARKS = "bcd"
_PROMPTS = {
    ExerciseKind.FILL_GAP: "He ___ every day & night.",
    ExerciseKind.PICK_SENTENCE: "Which sentence is right & sounds natural?",
    ExerciseKind.PICK_WORD: "Which word fits here & why?",
    ExerciseKind.PICK_REPLY: "Pick the best reply & send it.",
    ExerciseKind.PICK_MEANING: "What does this mean & when is it said?",
}


class _Row(NamedTuple):
    id: str
    level: Level
    order: int
    prerequisites: tuple[str, ...]
    risk: Risk
    tags: tuple[tuple[str, str], ...]  # (tag, family), sorted by tag
    title_ru: str
    title_en: str
    rule_card_ru: str


_ROWS = (
    _Row(
        "a0-to-be",
        Level.A0,
        1,
        (),
        Risk.HIGH,
        (("be-omitted", "be"),),
        "Глагол to be: am, is & are",
        "To be: am, is & are",
        "Am, is и are — это глагол to be, «быть». В русском его в настоящем времени пропускают, в английском — нет."
        " I am tired. She is a doctor. They are at home. Ловушка: «She doctor» или «I tired» — без am, is или are"
        " так не говорят.",
    ),
    _Row(
        "a0-a-an",
        Level.A0,
        2,
        (),
        Risk.HIGH,
        (("a-for-an", "articles"), ("no-article", "articles")),
        "Артикли a & an",
        "A & an",
        "Перед одним предметом, о котором говорят впервые, ставь a или an. An — перед гласным звуком: an apple,"
        " an hour. A — перед согласным звуком: a cat, a university. Ловушка: в русском артиклей нет, поэтому их легко"
        " забыть («I have cat») или поставить a вместо an.",
    ),
    _Row(
        "a0-plural-s",
        Level.A0,
        3,
        (),
        Risk.LOW,
        (("no-plural-s", "noun-forms"),),
        "Множественное число: -s & -es",
        "Plurals: -s & -es",
        "Если предметов больше одного, к слову обычно добавляется -s или -es: two cats, three boxes, many books."
        " Ловушка: после числа или many окончание всё равно нужно — «two book» так не говорят.",
    ),
    _Row(
        "a1-present-simple",
        Level.A1,
        1,
        ("a0-to-be",),
        Risk.HIGH,
        (("no-third-s", "agreement"),),
        "Present Simple: -s после he, she & it",
        "Present Simple: -s after he, she & it",
        "Present Simple — для привычек и того, что верно всегда. После he, she и it к глаголу добавляется -s: She"
        " works here. He likes tea. It rains a lot. Ловушка: «He work» — окончание легко потерять, ведь в других лицах"
        " его нет.",
    ),
    _Row(
        "a1-do-questions",
        Level.A1,
        2,
        ("a1-present-simple",),
        Risk.HIGH,
        (("no-do", "auxiliary-do"), ("q-word-order", "word-order")),
        "Вопросы & отрицания с do и does",
        "Questions & negatives with do/does",
        "В вопросах и отрицаниях Present Simple нужен помощник do или does: Do you like coffee? Does she work here?"
        " I don't know. После does глагол идёт без -s. Ловушка: русский вопрос строится интонацией, поэтому тянет"
        " сказать «You like coffee?» или «Where you live?».",
    ),
    _Row(
        "a1-the",
        Level.A1,
        3,
        ("a0-a-an",),
        Risk.HIGH,
        (("the-for-a", "articles"),),
        "Артикль the: знакомое & единственное",
        "The: known & one of a kind",
        "The ставят, когда и ты, и собеседник понимаете, о каком именно предмете речь: о нём уже говорили, он один"
        " или ясен из ситуации. I saw a dog. The dog was huge. Close the door, please. Ловушка: оставить a там, где"
        " предмет уже знаком.",
    ),
    _Row(
        "a1-there-is",
        Level.A1,
        4,
        (),
        Risk.MEDIUM,
        (("have-for-there", "literal"),),
        "There is & there are",
        "There is & there are",
        "There is и there are говорят, что что-то где-то есть: There is a cafe near my house. There are two chairs in"
        " the room. Ловушка: русское «у нас есть» тянет к have — «Near my house have a cafe» так не говорят.",
    ),
    _Row(
        "a2-past-simple",
        Level.A2,
        1,
        ("a1-present-simple",),
        Risk.MEDIUM,
        (("past-form", "tense"),),
        "Past Simple: worked & went",
        "Past Simple: worked & went",
        "Past Simple — для законченных действий в прошлом. Правильные глаголы получают -ed: worked, played."
        " Неправильные надо знать: go — went, see — saw, buy — bought. Ловушка: «I goed» или «Yesterday I go» — форма"
        " прошедшего времени обязательна.",
    ),
    _Row(
        "a2-past-questions",
        Level.A2,
        2,
        ("a2-past-simple", "a1-do-questions"),
        Risk.MEDIUM,
        (("did-past", "auxiliary-do"),),
        "Вопросы о прошлом: did & базовая форма",
        "Past questions: did & the base form",
        "В вопросах и отрицаниях о прошлом нужен did, а глагол остаётся в базовой форме: Did you see it? I didn't go."
        " Where did she work? Ловушка: двойное прошедшее — «Did you saw?» или «I didn't went».",
    ),
    _Row(
        "a2-comparatives",
        Level.A2,
        3,
        (),
        Risk.LOW,
        (("more-er", "comparison"),),
        "Сравнение: bigger & more interesting",
        "Comparatives: bigger & more interesting",
        "Короткие прилагательные сравнивают через -er: bigger, faster, cheaper. Длинные — через more: more"
        " interesting, more expensive. Ловушка: смешать оба способа — «more bigger».",
    ),
    _Row(
        "a2-time-prepositions",
        Level.A2,
        4,
        (),
        Risk.HIGH,
        (("in-for-on", "prepositions"),),
        "In, on & at со временем",
        "In, on & at for time",
        "At — для точного времени: at 5 o'clock, at night. On — для дней и дат: on Monday, on May 5th. In — для"
        " месяцев, лет и частей дня: in July, in 2020, in the morning. Ловушка: русское «в» тянет к in — «in Monday»"
        " так не говорят.",
    ),
    _Row(
        "b1-present-perfect",
        Level.B1,
        1,
        ("a2-past-simple",),
        Risk.HIGH,
        (("ps-for-pp", "tense"),),
        "Present Perfect: опыт & результат",
        "Present Perfect: experience & results",
        "Present Perfect (have или has + третья форма) связывает прошлое с настоящим: опыт за жизнь и результат,"
        " который виден сейчас. I have been to London. She has lost her keys. Ловушка: в русском одно прошедшее время,"
        " поэтому тянет сказать «I was in London» там, где речь об опыте.",
    ),
    _Row(
        "b1-perfect-or-past",
        Level.B1,
        2,
        ("b1-present-perfect",),
        Risk.HIGH,
        (("pp-past-time", "tense"),),
        "Present Perfect & Past Simple со словами времени",
        "Present Perfect & Past Simple with time words",
        "Если время названо и оно закончилось — yesterday, last year, in 2019, ago, — нужен Past Simple: I saw him"
        " yesterday. Если период ещё идёт — today, this week — или время не важно, часто нужен Present Perfect: I have"
        " seen him today. Ловушка: «I have seen him yesterday».",
    ),
    _Row(
        "b1-first-conditional",
        Level.B1,
        3,
        ("a1-present-simple",),
        Risk.MEDIUM,
        (("will-after-if", "tense"),),
        "Первое условное: if & will",
        "First conditional: if & will",
        "Первое условное — о реальном будущем. После if ставь настоящее время, а will — в другой части: If it rains,"
        " I will stay home. I'll call you if I have time. Ловушка: в русском «если пойдёт дождь» — будущее, поэтому"
        " тянет сказать «if it will rain».",
    ),
    _Row(
        "b1-passive",
        Level.B1,
        4,
        ("a2-past-simple",),
        Risk.MEDIUM,
        (("passive-no-be", "be"),),
        "Пассив: is made & was built",
        "Passive: is made & was built",
        "Пассив нужен, когда важно действие, а не тот, кто его делает: be + третья форма. The bridge was built in"
        " 1900. Cheese is made from milk. Ловушка: потерять be — «The bridge built in 1900».",
    ),
    _Row(
        "b1-used-to",
        Level.B1,
        5,
        (),
        Risk.LOW,
        (("used-to-now", "tense"),),
        "Used to: привычки & состояния в прошлом",
        "Used to: past habits & states",
        "Used to + глагол — о привычках и состояниях, которые были раньше, а теперь нет: I used to play football. She"
        " used to live in Kazan. Ловушка: used to — только о прошлом. О том, что ты делаешь сейчас, говорят без него:"
        " I usually drink tea.",
    ),
    _Row(
        "b1-verb-patterns",
        Level.B1,
        6,
        (),
        Risk.MEDIUM,
        (("to-after-enjoy", "verb-patterns"),),
        "Глагол + doing & to do",
        "Verb patterns: doing & to do",
        "После одних глаголов идёт -ing, после других — to + глагол. Enjoy, finish, mind → doing: I enjoy reading."
        " Want, decide, hope → to do: I want to read. Ловушка: русский инфинитив тянет к to — «I enjoy to read» так не"
        " говорят.",
    ),
    _Row(
        "b1-relative-clauses",
        Level.B1,
        7,
        ("a0-to-be",),
        Risk.LOW,
        (("what-for-which", "clauses"),),
        "Who, which & that",
        "Relative clauses: who, which & that",
        "Who — о людях, which — о вещах, that — о тех и других: the man who called, the book which I bought, the film"
        " that we saw. Ловушка: русское «что» тянет к what — «the book what I bought» так не говорят.",
    ),
    _Row(
        "b2-third-conditional",
        Level.B2,
        1,
        ("b1-first-conditional",),
        Risk.MEDIUM,
        (("would-in-if", "tense"),),
        "Третье условное: had known & would have",
        "Third conditional: had known & would have",
        "Третье условное — о прошлом, которое уже не изменить: if + had + третья форма, would have + третья форма."
        " If I had known, I would have come. Ловушка: поставить would в часть с if — «If I would have known».",
    ),
    _Row(
        "b2-reported-speech",
        Level.B2,
        2,
        ("b1-perfect-or-past",),
        Risk.MEDIUM,
        (("no-backshift", "tense"),),
        "Косвенная речь: said & сдвиг времён",
        "Reported speech: said & backshift",
        "Когда пересказываешь чужие слова после said или told, время обычно сдвигается на шаг назад: «I am tired» →"
        " He said he was tired. «I will help» → She said she would help. Ловушка: в русском время не сдвигается,"
        " и в английском этот шаг легко забыть.",
    ),
    _Row(
        "b2-wish",
        Level.B2,
        3,
        (),
        Risk.LOW,
        (("wish-present", "tense"),),
        "I wish: желания & сожаления",
        "I wish: wishes & regrets",
        "I wish + прошедшее время — о том, чего хочется сейчас, но нет: I wish I knew the answer. I wish I had more"
        " time. Ловушка: русское «хотел бы» тянет к настоящему времени — «I wish I know».",
    ),
    _Row(
        "b2-general-articles",
        Level.B2,
        4,
        ("a1-the",),
        Risk.HIGH,
        (("the-general", "articles"),),
        "Без артикля: общее & абстрактное",
        "Zero article: general & abstract nouns",
        "Когда говоришь о чём-то вообще — о понятиях, веществах, людях или вещах в целом, — артикль не нужен: Life is"
        " short. I like music. Dogs are loyal. Ловушка: поставить the по привычке — «The life is short».",
    ),
    _Row(
        "c1-inversion",
        Level.C1,
        1,
        ("b1-present-perfect",),
        Risk.LOW,
        (("no-inversion", "word-order"),),
        "Инверсия: never & not only",
        "Inversion: never & not only",
        "Если фраза начинается с never, rarely, not only или little, дальше порядок слов как в вопросе: Never have I"
        " seen such a mess. Not only did he lie, he also left. Ловушка: оставить обычный порядок — «Never I have"
        " seen».",
    ),
    _Row(
        "c1-mixed-conditionals",
        Level.C1,
        2,
        ("b2-third-conditional",),
        Risk.MEDIUM,
        (("mixed-tense", "tense"),),
        "Смешанные условные: прошлое & настоящее",
        "Mixed conditionals: past & present",
        "Смешанное условное связывает прошлое условие с настоящим результатом: If I had studied medicine, I would be a"
        " doctor now. Или настоящее условие с прошлым результатом: If I were braver, I would have said it. Ловушка:"
        " взять для обеих частей одно время по шаблону.",
    ),
    _Row(
        "c1-cleft",
        Level.C1,
        3,
        (),
        Risk.LOW,
        (("no-is-cleft", "clauses"),),
        "Выделение: what & it",
        "Cleft sentences: what & it",
        "Чтобы выделить главное, начни с what или it: What I need is time. It was Anna who called. Ловушка: потерять"
        " is — «What I need time».",
    ),
    _Row(
        "c2-subjunctive",
        Level.C2,
        1,
        ("c1-mixed-conditionals",),
        Risk.LOW,
        (("should-subj", "verb-patterns"),),
        "Сослагательное после suggest & insist",
        "Subjunctive after suggest & insist",
        "После suggest, insist, recommend или demand + that глагол стоит в базовой форме для всех лиц: I suggest he be"
        " on time. They insisted that she leave. Ловушка: русское «чтобы» тянет к прошедшему времени — «I suggest he"
        " was on time».",
    ),
)


def fixture_themes() -> tuple[list[ThemeInfo], dict[str, str]]:
    """The 26 fixture themes in map order, and the family of each of their tags."""
    themes = [
        ThemeInfo(
            Theme(row.id, row.level, row.order, row.prerequisites, row.risk, tuple(tag for tag, _family in row.tags)),
            row.title_ru,
            row.title_en,
            row.rule_card_ru,
        )
        for row in _ROWS
    ]
    families = {tag: family for row in _ROWS for tag, family in row.tags}
    return themes, families


def fixture_exercises(themes: Sequence[ThemeInfo], per_theme: int = 40) -> list[Exercise]:
    """``per_theme`` exercises for each theme. Exercise ``i`` of a theme depends only on the theme, its position in
    ``themes`` and ``i``, so a smaller ``per_theme`` gives a part of a larger one."""
    by_id = {info.theme.id: info for info in themes}
    return [
        _exercise(info, position, i, by_id) for position, info in enumerate(themes) for i in range(1, per_theme + 1)
    ]


def fixture_placement(themes: Sequence[ThemeInfo]) -> list[PlacementQuestion]:
    """Three placement questions for every theme below C2, the third held back."""
    return [
        _placement_question(info, k)
        for info in themes
        if info.theme.level < Level.C2
        for k in range(1, PLACEMENT_PER_THEME + 1)
    ]


def _exercise(info: ThemeInfo, position: int, i: int, by_id: Mapping[str, ThemeInfo]) -> Exercise:
    theme = info.theme
    kind = _KINDS[(position + i) % len(_KINDS)]
    wrong_count = 2 if theme.level <= Level.A2 and i % 2 == 1 else 3  # three options preferred at A0 to A2 (§14)
    tags = [theme.tags[(i + n) % len(theme.tags)] for n in range(wrong_count)]
    prerequisite = by_id.get(theme.prerequisites[0]) if theme.prerequisites else None
    if i % 3 == 0 and prerequisite is not None:
        tags[-1] = prerequisite.theme.tags[0]  # a mistake that points at an easier theme
    long = kind in _LONG_KINDS
    right = _right_option(info, f"{i}", long)
    options = (right, *(_wrong_option(tag, f"{i}{mark}", long) for tag, mark in zip(tags, _WRONG_MARKS)))
    sentence = f"<{theme.id} #{i}> {_PROMPTS[kind]}"
    full_sentence = sentence.replace("___", right.text) if kind is ExerciseKind.FILL_GAP else right.text
    return Exercise(
        0,
        f"{theme.id}-{i:02d}",
        theme.id,
        kind,
        _INTERESTS[i % len(_INTERESTS)],
        i % 5 == 0,
        sentence,
        full_sentence,
        options,
        f"Он делает это каждый день & каждую ночь (#{i})." if theme.level <= Level.A1 else None,
        "routine — привычный распорядок дня" if i % 7 == 0 else None,
        info.title_en,
    )


def _placement_question(info: ThemeInfo, k: int) -> PlacementQuestion:
    theme = info.theme
    tags = [theme.tags[(k + n) % len(theme.tags)] for n in range(len(_WRONG_MARKS))]
    options = (
        _right_option(info, f"{k}", long=False),
        *(_wrong_option(tag, f"{k}{mark}", long=False) for tag, mark in zip(tags, _WRONG_MARKS)),
    )
    return PlacementQuestion(
        PlacementItem(f"pl-{theme.id}-{k}", theme.id, theme.level),
        f"<{theme.id} placement {k}> She ___ here & there.",
        options,
        held_back=k == PLACEMENT_PER_THEME,
    )


def _right_option(info: ThemeInfo, label: str, long: bool) -> Option:
    text = f"right: a whole sentence, number {label}" if long else f"right {label}"
    return Option(text, True, None, f"Так верно: {info.title_ru}.", f"This is right: {info.title_en}.")


def _wrong_option(tag: str, label: str, long: bool) -> Option:
    text = f"{tag}: a whole sentence, number {label}" if long else f"{tag} {label}"
    return Option(
        text,
        False,
        tag,
        f"Это ошибка {tag}: правило & форма здесь не совпадают.",
        f"This is the {tag} mistake: the rule & the form do not match here.",
    )
