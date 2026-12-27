"""Synthetic fixture content for tests and development: 26 themes from A0 to C2 with their structured rule cards,
generated exercises and a placement pool. The rule cards are written for the fixture; every exercise and placement text
is made up. Sentences, titles and explanations hold ``<``, ``>`` or ``&``, so a screen that shows content without
``html.escape`` fails its test."""

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from coach.content.model import Exercise, ExerciseKind, Option, PlacementQuestion, RuleCard, ThemeInfo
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
    rule_card_ru: RuleCard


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
        RuleCard(
            "Am, is и are — это глагол to be, «быть». В русском его в настоящем времени пропускают, в английском — нет.",
            "I — am · he/she/it — is · we/you/they — are",
            ("I *am* tired.", "She *is* a doctor.", "They *are* at home."),
            "«She doctor» или «I tired» — без am, is или are так не говорят.",
        ),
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
        RuleCard(
            "Перед одним предметом, о котором говорят впервые, и перед профессией ставь a или an. An — перед гласным"
            " звуком, a — перед согласным звуком.",
            "an + гласный звук · a + согласный звук",
            ("*an* apple, *an* hour", "*a* cat, *a* university", "She is *an* engineer."),
            "В русском артиклей нет, поэтому их легко забыть («I have cat») или поставить a вместо an.",
        ),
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
        RuleCard(
            "Если предметов больше одного, к слову обычно добавляется -s или -es.",
            "слово + -s/-es",
            ("two *cats*", "three *boxes*", "many *books*"),
            "После числа или many окончание всё равно нужно — «two book» так не говорят.",
        ),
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
        RuleCard(
            "Present Simple — для привычек и того, что верно всегда. После he, she и it к глаголу добавляется -s или"
            " -es.",
            "I/you/we/they — work · he/she/it — works · go → goes · watch → watches · have → has",
            ("She *works* here.", "He *likes* tea.", "It *rains* a lot."),
            "«He work» — окончание легко потерять, ведь в других лицах его нет.",
        ),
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
        RuleCard(
            "В вопросах и отрицаниях Present Simple нужен помощник do или does. После does глагол идёт без -s.",
            "Do you work…? · Does she work…? · I don't work · she doesn't work",
            ("*Do* you like coffee?", "*Does* she work here?", "I *don't* know."),
            "В русском вопросе и отрицании нет помощника, поэтому тянет сказать «Where you live?» или «He not like"
            " coffee».",
        ),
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
        RuleCard(
            "The ставят, когда и ты, и собеседник понимаете, о каком именно предмете речь: о нём уже говорили, он один"
            " или ясен из ситуации.",
            None,
            ("I saw a dog. *The* dog was huge.", "Close *the* door, please."),
            (
                "Когда предмет уже знаком, по привычке повторяют a: «I saw a dog. A dog was huge». Нужно The dog "
                "was huge."
            ),
        ),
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
        RuleCard(
            "There is и there are говорят, что что-то где-то есть.",
            "there is + один предмет · there are + несколько",
            ("*There is* a cafe near my house.", "*There are* two chairs in the room."),
            "Русское «есть» тянет к have — «Near my house have a cafe» так не говорят.",
        ),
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
        RuleCard(
            "Past Simple — для законченных действий в прошлом. Правильные глаголы получают -ed, неправильные надо"
            " знать.",
            "правильные: work → worked · неправильные: go → went",
            ("*worked*, *played*", "go → *went*, see → *saw*, buy → *bought*"),
            "«I goed» или «Yesterday I go» — форма прошедшего времени обязательна.",
        ),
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
        RuleCard(
            (
                "В вопросах и отрицаниях о прошлом с обычным глаголом нужен did, а сам глагол остаётся в базовой "
                "форме, как в словаре: go, see. С was и were did не ставят."
            ),
            "Did you go…? · Where did you go? · I didn't go",
            ("*Did* you *see* it?", "I *didn't go*.", "Where *did* she *work*?"),
            "Двойное прошедшее — «Did you saw?» или «I didn't went».",
        ),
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
        RuleCard(
            "Короткие прилагательные сравнивают через -er, длинные — через more. У good и bad свои формы.",
            "короткие: cheap → cheaper · длинные: more expensive · good → better · bad → worse",
            ("*bigger*, *faster*, *cheaper*", "*more interesting*, *more expensive*", "good → *better*, bad → *worse*"),
            "Смешивают оба способа: «more bigger». Нужно просто bigger.",
        ),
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
        RuleCard(
            (
                "At — для точного времени, on — для дней и дат, in — для месяцев, лет и частей дня. Но «ночью» — "
                "at night."
            ),
            "at + время · on + день · in + месяц, год",
            ("*at* 5 o'clock, *at* night", "*on* Monday, *on* May 5th", "*in* July, *in* 2020, *in* the morning"),
            "Русское «в» тянет к in — «in Monday» так не говорят.",
        ),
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
        RuleCard(
            "Present Perfect связывает прошлое с настоящим: опыт за жизнь, результат, который виден сейчас, и то, что"
            " длится до сих пор (since, for).",
            "have/has + третья форма",
            ("I *have been* to London.", "She *has lost* her keys.", "I *haven't seen* him since Monday."),
            "В русском одно прошедшее время, поэтому с since тянет к Past Simple: «I didn't see him since Monday».",
        ),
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
        RuleCard(
            "Если названо законченное время — yesterday, last year, in 2019, ago, вопрос when, — нужен Past Simple. С"
            " since и for, когда действие длится до сих пор, нужен Present Perfect. С today и this week годятся обе"
            " формы.",
            None,
            ("I *saw* him yesterday.", "I *haven't seen* him since Monday."),
            "В русском одно прошедшее время, и have тянет оставить даже при законченном времени: «I have seen him"
            " yesterday».",
        ),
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
        RuleCard(
            "Первое условное — о реальном будущем. После if ставь настоящее время, а will — в другой части.",
            "if + настоящее время, will + глагол",
            ("If it *rains*, I *will stay* home.", "*I'll call* you if I *have* time."),
            "В русском «если пойдёт дождь» — будущее, поэтому тянет сказать «if it will rain».",
        ),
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
        RuleCard(
            "Пассив нужен, когда важно действие, а не тот, кто его делает.",
            "be + третья форма",
            ("The bridge *was built* in 1900.", "Cheese *is made* from milk."),
            "Потерять be — «The bridge built in 1900».",
        ),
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
        RuleCard(
            "Used to + глагол — о привычках и состояниях, которые были раньше, а теперь нет.",
            "used to + глагол",
            ("I *used to play* football.", "She *used to live* in Kazan."),
            "Used to — только о прошлом. О том, что ты делаешь сейчас, говорят без него: I usually drink tea.",
        ),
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
        RuleCard(
            (
                "После enjoy, finish, mind глагол стоит с -ing: enjoy reading. После want, decide, hope — to + "
                "глагол: want to read."
            ),
            "enjoy + doing · want + to do",
            ("I *enjoy reading*.", "I *want to read*."),
            "Русский инфинитив тянет к to — «I enjoy to read» так не говорят.",
        ),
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
        RuleCard(
            "Who — о людях, which — о вещах, that — о тех и других.",
            "who — люди · which — вещи · that — и те, и другие",
            ("the man *who* called", "the book *which* I bought", "the film *that* we saw"),
            "Русское «что» тянет к what — «the book what I bought» так не говорят.",
        ),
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
        RuleCard(
            "Третье условное — о прошлом, которое уже не изменить.",
            "условие: if + had + третья форма · итог: would have + третья форма",
            ("If I *had known*, I *would have come*.", "If she *had asked*, I *would have helped*."),
            "Поставить would в часть с if — «If I would have known».",
        ),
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
        RuleCard(
            "Когда пересказываешь чужие слова после said или told, время обычно сдвигается на шаг назад.",
            "am/is → was · will → would",
            ("«I am tired» → He said he *was* tired.", "«I will help» → She said she *would* help."),
            (
                "В русском время не сдвигается («сказала, что поможет»), поэтому шаг забывают: «She said she "
                "will help, but she didn't». Нужно She said she would help."
            ),
        ),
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
        RuleCard(
            "I wish + прошедшее время — о том, чего хочется сейчас, но нет.",
            "I wish + прошедшее время",
            ("I wish I *knew* the answer.", "I wish I *had* more time."),
            "Русское «жаль, что я не знаю» тянет к настоящему времени — «I wish I know».",
        ),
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
        RuleCard(
            "Когда говоришь о чём-то вообще — о понятиях, веществах, о людях или вещах во множественном числе, —"
            " артикль не нужен. Если слово уточнено, нужен the: the history of Russia.",
            None,
            ("*Life* is short.", "I like *music*.", "*Dogs* are loyal."),
            "Поставить the по привычке — «The life is short».",
        ),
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
        RuleCard(
            "Если never, rarely, not only или little в начале фразы относятся ко всему действию, дальше порядок слов"
            " как в вопросе.",
            "Never + have I + третья форма · Not only + did he + глагол",
            ("Never *have I* seen such a mess.", "Not only *did he* lie, he also left."),
            "Оставить обычный порядок — «Never I have seen».",
        ),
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
        RuleCard(
            (
                "Смешанное условное соединяет разное время. Условие в прошлом, результат сейчас: had + третья "
                "форма, потом would + глагол. Условие сейчас, результат в прошлом: Past Simple, потом would have "
                "+ третья форма."
            ),
            None,
            ("If I *had studied* medicine, I *would be* a doctor now.", "If I *were* braver, I *would have said* it."),
            "Поставить would have, хотя результат сейчас: «If I had studied medicine, I would have been a doctor now».",
        ),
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
        RuleCard(
            "Чтобы выделить главное, начни с what или it.",
            "What I need is + главное · It was + главное + who called",
            ("*What* I need *is* time.", "*It was* Anna *who* called."),
            "Потерять is — «What I need time».",
        ),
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
        RuleCard(
            "Когда suggest, insist, recommend или demand + that выражают совет или требование, глагол стоит в базовой"
            " форме для всех лиц. Верно и should + глагол, а в британском английском — и обычное время.",
            "suggest/insist that he + be/leave",
            ("I suggest he *be* on time.", "They insisted that she *leave*."),
            "Русское «чтобы» тянет к прошедшему времени — «I suggest he was on time».",
        ),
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
