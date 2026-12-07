"""Every interface text of the bot, in Russian.

UPPER_SNAKE ``str`` constants; a template takes named fields through ``str.format``. Each task appends its own section
under a ``# Task N`` comment. The voice: informal "ты", plain and friendly, no guilt. Messages use HTML parse mode, so a
text holds no ``<``, ``>`` or ``&`` outside the tags Telegram knows; content placed into a template is escaped first."""

# Task 14

TOAST_OLD_BUTTON = "Эта кнопка уже ничего не делает."
TOAST_ALREADY_ANSWERED = "На этот вопрос ответ уже есть. Вот объяснение ещё раз."
TOAST_EXPIRED = "Этот вопрос устарел. Сегодняшние вопросы ждут тебя в /today."
TOAST_PRESS_START = "Нажми /start, чтобы начать."
TOAST_DAY_DONE = "На сегодня всё сделано. Следующий вопрос придёт в твоё обычное время."
TOAST_ONE_MOMENT = "Секунду, вопрос уже в пути."
REPLY_USE_BUTTONS = (
    "Сообщения, написанные текстом, я пока не читаю. Отвечай кнопками под вопросом, а список команд есть в /help."
)
REPLY_PRESS_START = "Отправь /start, чтобы начать."

BUTTON_DONT_KNOW = "Не знаю"
BUTTON_RULE = "Правило"
BUTTON_NEXT = "Дальше"
BUTTON_LATER = "Позже сегодня"
BUTTON_REPORT = "Сообщить о проблеме"

EXPLAIN_RIGHT = "Верно, так держать."
EXPLAIN_WRONG = "В этот раз не совсем так. Вот правильный ответ:"
EXPLAIN_DONT_KNOW = "Не знать — это нормально. Вот ответ:"
EXPLAIN_YOUR_CHOICE = "Твой вариант «{option}»: {why}"
EXPLAIN_OTHERS = "Другие варианты:"
EXPLAIN_OPTION_LINE = "• «{option}»: {why}"
EXPLAIN_THEME = "Тема: {title}"
EXPLAIN_THEME_TERM = "Тема: {title} ({term})"
EXPLAIN_GLOSS = "Слово на заметку: {gloss}"
QUESTION_EXPIRED = "Этот вопрос устарел и больше не засчитывается."
RULE_CARD_TITLE = "<b>Правило: {title}</b>"

# Task 16

WELCOME_BACK = "С возвращением, рад тебя видеть. Вот вопрос на сегодня."
STREAK_NOTE_BROKEN = "Серия начинается заново. Твой рекорд: {longest} дн. подряд."
STREAK_NOTE_FREEZE = "Заморозка сохранила твою серию в пропущенный день."
RUN_COUNTER = "Вопрос {n}/{total}"
RUN_ENDED_NO_STOCK = (
    "Проверку пришлось остановить: новых вопросов по этой теме пока нет. Попытка не потрачена, попробуй ещё раз позже."
)
DAY_DONE = "На сегодня всё готово. Следующий вопрос придёт в {time}. Если хочешь ещё, нажми «Ещё один»."
BUTTON_ONE_MORE = "Ещё один"

# Task 17

COUNTER_UP = "+1 → {counter}/{top}"
COUNTER_DOWN = "−1 → {counter}/{top}"
COUNTER_HELD = "{counter}/{top}"
COUNTER_DAYS_LEFT = " · ещё {days} дн. с ответами, и тема будет выучена"
THEME_PASSED = "🎉 Тема выучена: {title}"
THEME_PASSED_NEXT = "Дальше в твоём плане: {title}"
THEME_PASSED_ASK = "Что делать с выученной темой?"
BUTTON_REPEAT = "Повторять время от времени"
BUTTON_DROP = "Убрать"
MOVE_DOWN_OFFER = "Давай сначала укрепим {to}, а {level} тебя подождёт."
BUTTON_MOVE_DOWN = "Перейти на {to}"
BUTTON_STAY = "Остаться на {level}"
LEVEL_UP_OFFER = (
    "Похоже, тебе может подойти уровень повыше. Хочешь проверку? Пять вопросов по темам {to}: "
    "если три ответа будут верными, перейдёшь на {to}."
)
BUTTON_TAKE_CHECK = "Пройти проверку"
BUTTON_NOT_NOW = "Не сейчас"
TEST_OUT_OFFER = (
    "Первые пять ответов по теме «{title}» верные. Можно сдать её сразу: пять верных ответов подряд, и тема засчитана."
)
BUTTON_TEST_OUT = "Сдать тему"
THEME_STUCK = "Тема «{title}» пока не идёт. Давай укрепим основу."
HOLE_FOUND = "Проверка показала, что тему «{title}» стоит подтянуть. Она добавлена в твой план."
THEME_REOPENED = "Тема «{title}» ненадолго возвращается: ошибка из неё продолжает попадаться."
DROPPED_THEME_REVIEW = "Завтра будет один вопрос на повторение темы «{title}»: ошибка из неё снова попадается."
LEVEL_CHECK_PASSED = "Проверка пройдена. Твой уровень в этом боте теперь {new}."
LEVEL_FINISHED = "Все темы {old} в этом боте пройдены. Дальше занимаемся темами {new}."
LEVEL_MOVED_DOWN = "Теперь твой уровень в этом боте {new}. Укрепим основу, и дальше пойдёт легче."
LEVEL_SET = "Готово, твой уровень в этом боте теперь {new}."
MAP_FINISHED = "Вся карта тем пройдена. Повторения и практика продолжаются."
TEST_OUT_FAILED = "В этот раз не вышло, и это нормально. Тема «{title}» остаётся в плане, разберём её как обычно."
LEVEL_UP_CHECK_FAILED = "Пока остаёмся на {level}. Это нормально, позже я предложу проверку ещё раз."

# Task 18

DAY_CARD_DONE = "На сегодня всё. Вопросов пройдено: {done}"
DAY_CARD_EXTRAS_WAITING = "Вопросы по сегодняшней ошибке ещё ждут: {left}"
BUTTON_EXTRAS = "Вопросы по моей ошибке"
DAY_CARD_STREAK = "Серия: {days} дн. подряд. Заморозки в запасе: {freezes}"
DAY_CARD_PROGRESS = "{title}: {bar} {counter}/{top}"
BAR_FULL = "■"
BAR_EMPTY = "□"
DAY_CARD_DAYS_TO_GO = "В твоём темпе тема будет выучена примерно через {days} дн."
DAY_CARD_REVIEWS_AT_ONE = (
    "При одном вопросе в день повторения занимают всё больше места, поэтому новые темы идут медленнее. "
    "«Ещё один» добавит вопрос по твоей теме."
)
DAY_CARD_TOMORROW = "Следующий вопрос придёт в {time}."
BUTTON_TOO_HARD = "Слишком сложно"
BUTTON_TOO_EASY = "Слишком легко"

# Task 21

PLACEMENT_QUESTION = "Калибровка {n}/{total}"
PLACEMENT_RESULT = (
    "{level} (оценка). Твоя первая тема начинается прямо сейчас. Со второй недели я буду иногда проверять и основы "
    "ниже твоего уровня и скажу, если что-то стоит подтянуть."
)
PLACEMENT_DECLARED = "По твоей оценке это {declared}, а тест показал {level}. С {level} и начнём."
PLACEMENT_CHOSEN = "{level}. Твоя первая тема начинается прямо сейчас."
PLACEMENT_MISSED_HEADER = "Короткий разбор вопросов, где верный ответ был другим:"
PLACEMENT_MISSED_LINE = "• {sentence} Верно: «{right}». {why}"
PLACEMENT_RETAKE_RESULT = "Тест показал уровень {level}."
PLACEMENT_RETAKE_SAME = "Твой уровень остаётся {level}: тест с ним согласен."
PLACEMENT_RETAKE_DONE = "Ты остаёшься на {current}: темы {level} в этом боте у тебя уже пройдены."
PLACEMENT_RESUME = "Ответов уже {answered} из {total}. Можно закончить тест или начать с уровня по оценке на сейчас."
PLACEMENT_RESUME_EMPTY = "Тест ещё ждёт тебя, ответов пока нет. Выбери, как продолжим."
PLACEMENT_BTN_CONTINUE = "Закончить тест"
PLACEMENT_BTN_ESTIMATE = "Начать с {level} по оценке"
PLACEMENT_BTN_DECLARED = "Начать с {level}"
PLACEMENT_BTN_PICK = "Выбрать уровень"
PLACEMENT_PICK_LEVEL = "С какого уровня начнём?"

# Task 22

ONB_GREETING = (
    "Привет. Я помогаю тренировать английскую грамматику: каждый день несколько коротких вопросов с объяснениями.\n\n"
    "В первую неделю ты разберёшь свою первую тему. Со второй недели я буду иногда проверять и основы ниже твоего "
    "уровня и скажу, если что-то стоит подтянуть.\n\n"
    "Это не полный курс английского, а ежедневная практика, которая помогает закрепить грамматику.\n\n"
    "Упражнения написаны с помощью ИИ и проверены."
)
ONB_GO = "Начать"
ONB_INTERESTS = (
    "О чём должны быть твои предложения?\n\n"
    "Сам план — это грамматика и употребление слов, а от темы зависит только то, о чём будут предложения.\n\n"
    "Выбери одну или несколько тем и нажми «Готово»."
)
ONB_CUSTOM_LINE = "Твоя тема: {custom}"
INTEREST_GENERAL = "Обо всём понемногу"
INTEREST_LOL = "League of Legends"
INTEREST_OVERWATCH = "Overwatch"
INTEREST_MEDICINE = "Медицина"
INTEREST_TECH = "Технологии и IT"
INTEREST_INTERVIEWS = "Собеседования"
INTEREST_CUSTOM = "Своя тема"
ONB_PICKED = "✅ {label}"
ONB_INTERESTS_DONE = "Готово"
TOAST_PICK_INTEREST = "Выбери хотя бы одну тему."
ONB_CUSTOM_PROMPT = (
    "Напиши свою тему в паре слов, до 40 символов. Пока предложения на неё не написаны, будут приходить общие."
)
ONB_LEVEL = "Какой у тебя сейчас уровень английского?"
LEVEL_BEGINNER = "Я начинаю с нуля"
LEVEL_KNOW = "Я знаю свой уровень"
LEVEL_UNSURE = "Не знаю точно"
ONB_DECLARED = "Выбери свой уровень."
ONB_CHECK_OFFER = (
    "Хорошо, {level}. Хочешь проверить его тестом из 10 вопросов? Это займёт несколько минут. "
    "Можно и сразу начать с {level}."
)
CHECK_TAKE = "Пройти тест"
CHECK_SKIP = "Начать без теста"
ONB_RESULT_BEGINNER = "Начнём с самого начала. Твоя первая тема начинается прямо сейчас."
ONB_RESULT_DECLARED = (
    "{level} (с твоих слов). Твоя первая тема начинается прямо сейчас. Со второй недели я буду иногда проверять и "
    "основы ниже твоего уровня и скажу, если что-то стоит подтянуть."
)
ONB_QUESTIONS = (
    "Сколько вопросов в день тебе присылать? Я советую 3 или 5. Поменять это можно в любой момент в /profile."
)
PACE_1 = "1 в день: новая тема примерно раз в 3–5 недель"
PACE_3 = "3 в день: новая тема примерно раз в 8 дней"
PACE_5 = "5 в день: новая тема примерно раз в 4–5 дней"
PACE_10 = "10 в день: новая тема примерно раз в 2–2,5 дня"
QUESTIONS_BUTTON = "{n}"
QUESTIONS_BUTTON_RECOMMENDED = "{n} ⭐"

# Task 23

ONB_FAST_START = (
    "При одном вопросе в день первая тема идёт медленно. Хочешь быстрый старт? Первую неделю я буду присылать "
    "по 3 вопроса в день, а потом по одному."
)
FAST_YES = "Да, быстрый старт"
FAST_NO = "Нет, сразу по одному"
ONB_ZONE = "Нажми на город, где часы сейчас показывают столько же, сколько у тебя."
ZONE_BUTTON = "{time} · {city}"
ZONE_MORE = "Ещё города"
ZONE_BACK = "Назад"
CITY_NEW_YORK = "Нью-Йорк"
CITY_LONDON = "Лондон"
CITY_BERLIN = "Берлин"
CITY_RIGA = "Рига"
CITY_JERUSALEM = "Израиль"
CITY_MOSCOW = "Москва"
CITY_ISTANBUL = "Стамбул"
CITY_TBILISI = "Тбилиси"
CITY_YEREVAN = "Ереван"
CITY_DUBAI = "Дубай"
CITY_SAMARA = "Самара"
CITY_YEKATERINBURG = "Екатеринбург"
CITY_ALMATY = "Алматы"
CITY_NOVOSIBIRSK = "Новосибирск"
CITY_IRKUTSK = "Иркутск"
CITY_VLADIVOSTOK = "Владивосток"
ONB_TIME = "Когда присылать вопрос дня? Завтра в это же время, в {time}?"
TIME_YES = "Да, в {time}"
TIME_OTHER = "Другое время"
ONB_TIME_GRID = "Выбери, во сколько присылать вопрос дня."
ONB_DONE = (
    "Всё готово. Вопрос дня будет приходить в {time} по твоему времени. Время, число вопросов и всё остальное "
    "можно поменять в /profile."
)
CMD_START = "Начать или продолжить"
CMD_TODAY = "Вопрос на сегодня"
CMD_PLAN = "План тем"
CMD_STATS = "Статистика"
CMD_PROFILE = "Профиль и настройки"
CMD_HELP = "Помощь"

# Task 24

TOAST_ONE_MORE_LIMIT = "Все 10 дополнительных вопросов на сегодня уже были. Завтра будут ещё."
TOAST_NOTHING_MORE = "Сейчас больше нечего потренировать. План продолжится завтра."
TOAST_NO_STOCK = "Нового вопроса для этого сейчас нет. Попробуй ещё раз позже."
TOAST_ANSWER_OPEN_FIRST = "Сначала ответь на вопрос, который уже перед тобой, а потом нажми ещё раз."
TOAST_STAY_LEVEL = "Остаёмся на {level}. Кнопка «Слишком сложно» всегда под рукой."
MOVE_DOWN_LEVEL_DONE = (
    "Темы {below} в этом боте у тебя уже пройдены, так что укреплять там нечего. Остаёмся на {level}."
)
TOAST_CHECK_LATER = "Хорошо, без проверки. Возможно, я предложу её снова через пару недель."
LEVEL_UP_NOTHING_TO_ASK = (
    "Все темы {level} уже были в твоей практике, так что новых вопросов для проверки нет. "
    "Перейдёшь выше, когда темы твоего уровня будут пройдены."
)
TOAST_TEST_OUT_LATER = "Хорошо. Кнопка «Я это знаю» остаётся в /plan."
TOAST_REPEAT_KEPT = "Тема будет время от времени возвращаться на повторение."
TOAST_DROPPED = "Повторений этой темы по расписанию больше не будет. Вернуть их можно в /profile."
