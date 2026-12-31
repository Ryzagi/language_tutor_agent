"""Every interface text of the bot, in Russian.

UPPER_SNAKE ``str`` constants; a template takes named fields through ``str.format``. Each task appends its own section
under a ``# Task N`` comment. The voice: informal "ты", plain and friendly, no guilt. Messages use HTML parse mode, so a
text holds no ``<``, ``>`` or ``&`` outside the tags Telegram knows; content placed into a template is escaped first.
Toasts, button labels and command descriptions are plain text and hold no tag."""

# Task 14

TOAST_OLD_BUTTON = "Эта кнопка уже ничего не делает."
TOAST_ALREADY_ANSWERED = "На этот вопрос ответ уже есть. Вот объяснение ещё раз."
TOAST_EXPIRED = "Этот вопрос устарел. Сегодняшний вопрос ждёт тебя в /menu."
TOAST_PRESS_START = "Нажми /start, чтобы начать."
TOAST_ONE_MOMENT = "Секунду, вопрос уже в пути."
REPLY_USE_BUTTONS = (
    "Сообщения, написанные текстом, я пока не читаю. Отвечай кнопками под вопросом, а всё остальное есть в /menu."
)
REPLY_PRESS_START = "Отправь /start, чтобы начать."

BUTTON_DONT_KNOW = "🤷 Не знаю"
BUTTON_RULE = "📖 Правило"
BUTTON_NEXT = "➡️ Дальше"
BUTTON_LATER = "⏳ Позже сегодня"
BUTTON_REPORT = "⚠️ Сообщить о проблеме"

EXPLAIN_RIGHT = "✅ <b>Верно, так держать.</b>"
EXPLAIN_WRONG = "❌ <b>В этот раз не совсем так.</b> Вот правильный ответ:"
EXPLAIN_DONT_KNOW = "🤝 <b>Не знать — это нормально.</b> Вот ответ:"
EXPLAIN_WRONG_OPTION = "❌ {option}"
EXPLAIN_YOUR_CHOICE = "<b>Твой вариант.</b> {why}"
EXPLAIN_OTHERS = "<b>Почему не подходят другие варианты</b>"
EXPLAIN_OTHER = "<b>Почему не подходит другой вариант</b>"  # when one is left
EXPLAIN_OTHER_OPTION = "• <b>{option}</b>\n{why}"
EXPLAIN_THEME = "📚 <b>Тема:</b> {title}"
EXPLAIN_THEME_TERM = "📚 <b>Тема:</b> {title} ({term})"
EXPLAIN_GLOSS = "📝 <b>Слово на заметку:</b> {gloss}"
QUESTION_EXPIRED = "<i>Этот вопрос устарел и больше не засчитывается.</i>"
RULE_CARD_TITLE = "📘 <b>{title}</b>"

# Task 16

WELCOME_BACK = "👋 <b>С возвращением, рад тебя видеть.</b>\nВот вопрос на сегодня."
STREAK_NOTE_BROKEN = "🥵 Серия начинается заново. Твой рекорд: <b>{longest}</b> дн. подряд."
STREAK_NOTE_FREEZE = "🥶 <b>Заморозка сохранила твою серию</b> в пропущенный день."
RUN_COUNTER = "Вопрос <b>{n}/{total}</b>"
QUESTION_REPEATED = "🔁 Этот вопрос уже был. Попробуй ещё раз."
RUN_ENDED_NO_STOCK = (
    "<b>Проверку пришлось остановить</b>: новых вопросов по этой теме пока нет. "
    "Попытка не потрачена, попробуй ещё раз позже."
)
COURSE_AWAY = (
    "🛠 <b>Курс {language} сейчас обновляется.</b>\nВопросов пока нет, но весь твой прогресс сохранён. "
    "Загляни сюда немного позже."
)
DAY_DONE = (
    "🏁 <b>На сегодня всё готово.</b>\nСледующий вопрос придёт в <b>{time}</b>. Если хочешь ещё, нажми «Ещё один»."
)
DAY_DONE_NO_MORE = (
    "🏁 <b>На сегодня всё готово.</b>\nДополнительных вопросов на сегодня больше нет. "
    "Следующий вопрос придёт в <b>{time}</b>."
)
BUTTON_ONE_MORE = "➕ Ещё один"

# Task 17

COUNTER_UP = "📈 {bar} +1 → <b>{counter}/{top}</b>"
COUNTER_DOWN = "📈 {bar} −1 → <b>{counter}/{top}</b>"
COUNTER_HELD = "📈 {bar} <b>{counter}/{top}</b>"
COUNTER_DAYS_LEFT = " · ещё {days} дн. с ответами, и тема будет выучена"
THEME_PASSED = "🎉 <b>Тема выучена: {title}</b>"
THEME_PASSED_NEXT = "Дальше в твоём плане: <b>{title}</b>"
THEME_PASSED_ASK = "<i>Что делать с выученной темой?</i>"
BUTTON_REPEAT = "Повторять время от времени"
BUTTON_DROP = "Убрать"
MOVE_DOWN_OFFER = "<b>Давай сначала укрепим {to}</b>, а {level} тебя подождёт."
BUTTON_MOVE_DOWN = "Перейти на {to}"
BUTTON_STAY = "Остаться на {level}"
LEVEL_UP_OFFER = (
    "📈 <b>Похоже, тебе может подойти уровень повыше.</b>\nХочешь проверку? Пять вопросов по темам {to}: "
    "если три ответа будут верными, перейдёшь на {to}."
)
BUTTON_TAKE_CHECK = "Пройти проверку"
BUTTON_NOT_NOW = "Не сейчас"
TEST_OUT_OFFER = (
    "<b>Первые пять ответов по теме «{title}» верные.</b>\n"
    "Можно сдать её сразу: пять верных ответов подряд, и тема засчитана."
)
BUTTON_TEST_OUT = "Сдать тему"
THEME_STUCK = "<b>Тема «{title}» пока не идёт.</b>\nДавай укрепим основу."
HOLE_FOUND = "<b>Проверка показала, что тему «{title}» стоит подтянуть.</b>\nОна добавлена в твой план."
THEME_REOPENED = "<b>Тема «{title}» ненадолго возвращается</b>: ошибка из неё продолжает попадаться."
DROPPED_THEME_REVIEW = "<b>Завтра будет один вопрос на повторение темы «{title}»</b>: ошибка из неё снова попадается."
LEVEL_CHECK_PASSED = "📈 <b>Проверка пройдена.</b>\nТвой уровень в этом боте теперь <b>{new}</b>."
LEVEL_FINISHED = "📈 <b>Все темы {old} в этом боте пройдены.</b>\nДальше занимаемся темами <b>{new}</b>."
LEVEL_MOVED_DOWN = "<b>Теперь твой уровень в этом боте {new}.</b>\nУкрепим основу, и дальше пойдёт легче."
LEVEL_SET = "Готово, твой уровень в этом боте теперь <b>{new}</b>."
MAP_FINISHED = "🏆 <b>Вся карта тем пройдена.</b>\nПовторения и практика продолжаются."
TEST_OUT_FAILED = (
    "<b>В этот раз не вышло, и это нормально.</b>\nТема «{title}» остаётся в плане, разберём её как обычно."
)
LEVEL_UP_CHECK_FAILED = "<b>Пока остаёмся на {level}.</b>\nЭто нормально, позже я предложу проверку ещё раз."

# Task 18

DAY_CARD_DONE = "Вопросов пройдено: <b>{done}</b>"
DAY_CARD_EXTRAS_WAITING = "Вопросы по сегодняшней ошибке ещё ждут: <b>{left}</b>"
BUTTON_EXTRAS = "Вопросы по моей ошибке"
DAY_CARD_STREAK = "🥵 Серия: <b>{days}</b> дн. подряд"
DAY_CARD_PROGRESS = "📈 <b>{title}</b>\n{bar} <b>{counter}/{top}</b>"
DAY_CARD_DAYS_TO_GO = "В твоём темпе тема будет выучена примерно через <b>{days}</b> дн."
DAY_CARD_REVIEWS_AT_ONE = (
    "<i>При одном вопросе в день повторения занимают всё больше места, поэтому новые темы идут медленнее. "
    "«Ещё один» добавит вопрос по твоей теме.</i>"
)
DAY_CARD_TOMORROW = "⏰ Следующий вопрос придёт в <b>{time}</b>."
BUTTON_TOO_HARD = "Слишком сложно"
BUTTON_TOO_EASY = "Слишком легко"

# Task 21

PLACEMENT_QUESTION = "🧭 <b>Калибровка</b> · {n}/{total}"
PLACEMENT_RESULT = (
    "🧭 <b>Твой уровень: {level}</b> (оценка)\nСо второй недели я буду иногда проверять и знания с уровней ниже твоего "
    "и скажу, если что-то стоит подтянуть."
)
PLACEMENT_DECLARED = "По твоей оценке это {declared}, а тест показал <b>{level}</b>. С {level} и начнём."
PLACEMENT_CHOSEN = "🎯 <b>Твой уровень: {level}</b>"
PLACEMENT_MISSED_HEADER = "<b>Короткий разбор вопросов, где верный ответ был другим</b>"
PLACEMENT_MISSED_LINE = "• <i>{sentence}</i> Верно: <b>{right}</b>. {why}"
PLACEMENT_RETAKE_RESULT = "🧭 <b>Тест показал уровень {level}.</b>"
PLACEMENT_RETAKE_SAME = "Твой уровень остаётся <b>{level}</b>: тест с ним согласен."
PLACEMENT_RETAKE_DONE = "Ты остаёшься на <b>{current}</b>: темы {level} в этом боте у тебя уже пройдены."
PLACEMENT_RESUME = (
    "🧭 <b>Ответов уже {answered} из {total}.</b>\nМожно закончить тест или начать с уровня по оценке на сейчас."
)
PLACEMENT_RESUME_EMPTY = "🧭 <b>Тест ещё ждёт тебя, ответов пока нет.</b>\nВыбери, как продолжим."
PLACEMENT_BTN_CONTINUE = "Закончить тест"
PLACEMENT_BTN_ESTIMATE = "Начать с {level} по оценке"
PLACEMENT_BTN_DECLARED = "Начать с {level}"
PLACEMENT_BTN_PICK = "Выбрать уровень"
PLACEMENT_PICK_LEVEL = "<b>С какого уровня начнём?</b>"
PLACEMENT_DROPPED = "🧭 <b>Вопросы теста обновились</b>, поэтому начатый тест закрыт. Его можно пройти заново."

# Task 22

ONB_GREETING = (
    "👋 <b>Привет! Я помогаю учить английский ежедневно</b>\n\n"
    "• Несколько коротких вопросов с объяснениями в удобное тебе время\n\n"
    "• <b>Нахожу пробелы, о которых ты не знаешь.</b> Со второй недели также проверяю знания с уровней ниже текущего. "
    "Если что-то забылось, скажу и добавлю это в твой план.\n\n"
    "Давай выберем язык, твои интересы и уровень"
)
# the greeting once more than English is taught: it comes before he picks the language, so it promises none
ONB_GREETING_LANGUAGES = (
    "👋 <b>Привет! Я помогаю учить языки ежедневно</b>\n\n"
    "• Несколько коротких вопросов с объяснениями в удобное тебе время\n\n"
    "• <b>Нахожу пробелы, о которых ты не знаешь.</b> Со второй недели также проверяю знания с уровней ниже текущего. "
    "Если что-то забылось, скажу и добавлю это в твой план.\n\n"
    "Давай выберем язык, твои интересы и уровень"
)
ONB_GO = "Начать"
BUTTON_OTHER_LANGUAGE = "🌐 Interface in English"  # to the other interface language, said in that language
ONB_INTERESTS = "🎯 <b>О чём должны быть твои предложения?</b>\n<i>Выбери одну или несколько тем и нажми «Готово».</i>"
ONB_CUSTOM_LINE = "Твоя тема: <b>{custom}</b>"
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
    "✍️ <b>Напиши свою тему в паре слов, до 40 символов.</b>\n"
    "Пока предложения на неё не написаны, будут приходить общие."
)
TOPIC_REJECTED = "Тему «{topic}» я не смогу взять для предложений, поэтому они будут на общие темы."
ONB_COURSE_AWAY = (
    "🛠 <b>Курс {language} сейчас обновляется.</b>\nВыбери пока другой язык или загляни сюда немного позже."
)
ONB_LEVEL = "📶 <b>Какой у тебя сейчас уровень {language}?</b>\nОт него зависит, с чего начнём."
LEVEL_BEGINNER = "Я начинаю с нуля"
LEVEL_KNOW = "Я знаю свой уровень ({levels})"
LEVELS_RANGE = "{first}–{last}"  # the levels he may name, when there are several
LEVEL_UNSURE = "Не знаю точно (пройти мини-тест)"
ONB_DECLARED = "📶 <b>Выбери свой уровень.</b>\nПотом его можно будет проверить тестом."
QUESTIONS_ONE = "{n} вопрос"  # a number of questions: 1, 21; then 2 to 4, 22; then the rest (texts.questions)
QUESTIONS_FEW = "{n} вопроса"
QUESTIONS_MANY = "{n} вопросов"
ONB_CHECK_OFFER = (
    "🧭 <b>Хорошо, {level}. Хочешь проверить его тестом?</b>\n"
    "В тесте {questions}, это займёт несколько минут. Можно и сразу начать с {level}."
)
CHECK_TAKE = "Пройти тест"
CHECK_SKIP = "Начать без теста"
ONB_RESULT_BEGINNER = "🎯 <b>Начнём с самого начала.</b>"
ONB_RESULT_DECLARED = (
    "🎯 <b>Твой уровень: {level}</b> (с твоих слов)\nСо второй недели я буду иногда проверять и знания с уровней ниже "
    "твоего и скажу, если что-то стоит подтянуть."
)
ONB_QUESTIONS = (
    "📬 <b>Сколько вопросов в день тебе присылать?</b>\n"
    "Я советую 3 или 5. Поменять это можно в любой момент в профиле: он в /menu."
)
PACE_TITLE = "Чем больше вопросов, тем чаще новая тема по грамматике:"
PACE_1 = "1️⃣ примерно раз в <b>3–5 недель</b>"
PACE_3 = "3️⃣ примерно раз в <b>8 дней</b>"
PACE_5 = "5️⃣ примерно раз в <b>4–5 дней</b>"
PACE_10 = "🔟 примерно раз в <b>2–3 дня</b>"

# Task 23

ONB_FAST_START = (
    "<b>При одном вопросе в день первая тема по грамматике идёт медленно.</b>\nХочешь быстрый старт? Первую неделю я буду "
    "присылать по 3 вопроса в день, а потом по одному."
)
FAST_YES = "Да, быстрый старт"
FAST_NO = "Нет, сразу по одному"
ONB_ZONE = (
    "🕐 <b>Который у тебя сейчас час?</b>\nНажми на своё время, чтобы вопросы приходили точно по твоим часам. "
    "Город рядом нужен только для подсказки."
)
ZONE_BUTTON = "{time} · {city}"
ZONE_MORE = "Ещё города"
ZONE_BACK = "Назад"
CITY_LOS_ANGELES = "Калифорния"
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
CITY_OMSK = "Омск"
CITY_NOVOSIBIRSK = "Новосибирск"
CITY_IRKUTSK = "Иркутск"
CITY_YAKUTSK = "Якутск"
CITY_VLADIVOSTOK = "Владивосток"
ONB_TIME = "⏰ <b>Когда присылать вопросы?</b>\nПоменять время можно в любой момент в профиле."
TIME_MORNING = "🌅 Утро, {time}"
TIME_AFTERNOON = "☀️ День, {time}"
TIME_EVENING = "🌆 Вечер, {time}"
TIME_NIGHT = "🌙 Ночь, {time}"
TIME_OTHER = "Другое время"
ONB_TIME_GRID = "⏰ <b>Выбери, во сколько присылать вопросы.</b>"
ONB_DONE = (
    "✅ <b>Всё готово.</b>\nВопрос дня будет приходить в <b>{time}</b> по твоему времени. Время, число вопросов и всё "
    "остальное можно поменять в профиле: он в /menu."
)
CMD_MENU = "Меню: вопрос на сегодня, план, профиль и всё остальное"

# Task 24

TOAST_ONE_MORE_LIMIT = "Все 10 дополнительных вопросов на сегодня уже были. Завтра будут ещё."
TOAST_NOTHING_MORE = "Сейчас больше нечего потренировать. План продолжится завтра."
TOAST_NO_STOCK = "Нового вопроса для этого сейчас нет. Попробуй ещё раз позже."
TOAST_ANSWER_OPEN_FIRST = "Сначала ответь на вопрос, который уже перед тобой, а потом нажми ещё раз."
TOAST_STAY_LEVEL = "Остаёмся на {level}. Кнопка «Слишком сложно» всегда под рукой."
MOVE_DOWN_LEVEL_DONE = (
    "<b>Темы {below} в этом боте у тебя уже пройдены</b>, так что укреплять там нечего. Остаёмся на {level}."
)
TOAST_CHECK_LATER = "Хорошо, без проверки. Возможно, я предложу её снова через пару недель."
LEVEL_UP_NOTHING_TO_ASK = (
    "<b>Все темы {level} уже были в твоей практике</b>, так что новых вопросов для проверки нет. "
    "Перейдёшь выше, когда темы твоего уровня будут пройдены."
)
TOAST_TEST_OUT_LATER = "Хорошо. Кнопка «Я это знаю» остаётся в плане тем."
TOAST_REPEAT_KEPT = "Тема будет время от времени возвращаться на повторение."
TOAST_DROPPED = "Повторений этой темы по расписанию больше не будет. Вернуть их можно в профиле."

# Task 25

PLAN_LEVEL = (
    "🗺️ <b>{level} (оценка)</b>\n<i>Это твой уровень в этом боте по грамматике и употреблению слов, а не сертификат.</i>"
)
PLAN_MASTERED = "{level}: тем освоено <b>{passed} из {total}</b>"
PLAN_CHECKED = "Ещё тем этого уровня подтверждено проверками: <b>{count}</b>"
PLAN_GAPS = "Сначала закрываем пробелы из {levels}: <b>{count}</b>"
PLAN_ACTIVE_TITLE = "<b>Сейчас в практике</b>"
PLAN_ACTIVE_LINE = "• {title}\n{bar} <b>{counter}/{target}</b>"
PLAN_PAUSED_LINE = "• {title}: на паузе на <b>{counter}/{target}</b>, вернётся позже"
PLAN_NEXT_TITLE = "<b>Дальше</b>"
PLAN_NEXT_LINE = "• {title}"
PLAN_PACE = (
    "<i>Сколько времени занимает уровень, написано в «Помощи». Кнопка «Я это знаю» запускает проверку темы из пяти "
    "вопросов: ответишь верно на все, и тема засчитана.</i>"
)
PLAN_TEST_OUT_BUTTON = "Я это знаю: {title}"
PLAN_OTHER_THEMES_BUTTON = "Другие темы: {count}"
PLAN_THEMES = "<b>Я это знаю</b>\nВыбери тему. Проверка из пяти вопросов: ответишь верно на все, и тема засчитана."
BUTTON_PLAN_THEMES_BACK = "‹ Назад"
BUTTON_PLAN_THEMES_MORE = "Ещё ›"
STATS_TITLE = "📊 <b>Статистика</b>"
STATS_TITLE_OF = "📊 <b>Статистика: {language}</b>"  # when he has begun several languages
STATS_STREAK_SHARED = " (одна на все языки)"  # after the streak, then too
STATS_BUTTON_LEARN = "▶️ Учить {language}"
STATS_TODAY = "Сегодня: ответов <b>{answers}</b>, верных <b>{right}</b>"
STATS_TOTAL = "Всего: ответов <b>{answers}</b>, верных <b>{right}</b> ({share}%)"
STATS_NO_ANSWERS = "Ответов пока нет. Цифры появятся после первого вопроса."
STATS_MISTAKES_TITLE = "<b>Частые ошибки за последние две недели</b>"
STATS_LINE = "{rank}. {title}. Ошибок такого рода: <b>{hits}</b>"
STATS_NONE = "За последние две недели повторяющихся ошибок нет."
HELP = (
    "ℹ️ <b>Как всё устроено</b>\n"
    "Первый вопрос дня приходит сам, это и есть уведомление. Ответь на все вопросы дня до прихода следующего, "
    "и серия продолжится.\n\n"
    "<b>Меню</b>\n"
    "Всё остальное открывает одна команда, /menu. Под её сообщением кнопки:\n"
    "• «Вопрос на сегодня» — вопрос дня, если он ещё ждёт ответа\n"
    "• «План тем» — твои темы и кнопки «Я это знаю»\n"
    "• «Статистика» — твои ответы, серия и частые ошибки\n"
    "• «Мои слова» — слова на заметку и их повторение\n"
    "• «Друзья» — друзья и их серии\n"
    "• «Профиль» — настройки и язык, который учим\n"
    "• «Помощь» — эта справка\n"
    "• «Язык» — язык меню и сообщений\n\n"
    "«Не знаю» — честный ответ, выбирай его смело. Если с упражнением что-то не так, нажми «Сообщить о проблеме».\n\n"
    "Это не полный курс {language}, а ежедневная практика, которая помогает закрепить грамматику. "
    "Уровень здесь — это оценка бота по грамматике и употреблению слов, а не сертификат.\n\n"
    "<i>Чтобы бот становился лучше, твои нажатия кнопок, ответы и настройки (уровень, интересы, языки) записываются в "
    "сервис аналитики PostHog под случайным номером: без имени, без аккаунта в Telegram и без того, что ты пишешь. "
    "Туда же записывается, какие сообщения бот тебе прислал (вопрос, напоминание или уведомление), но не их текст."
    "</i>\n\n"
    "<blockquote expandable><b>Сколько занимает уровень</b>\n"
    "Уровень из 40 тем, если отвечать каждый день: при 1 вопросе в день примерно 3,5 года, при 3 — около 11 месяцев, "
    "при 5 — около 6 месяцев, при 10 — около 3 месяцев. Настоящий уровень языка — это примерно 100–200 часов "
    "занятий с преподавателем или по курсу, а несколько минут в день дают 6–30 часов в год.</blockquote>"
)

# Task 26

PROFILE = (
    "👤 <b>Профиль</b>\n"
    "Учим: <b>{course}</b>\n"
    "Темы предложений: <b>{interests}</b>\n"
    "Вопросов в день: <b>{per_day}</b>\n"
    "Время вопроса дня: <b>{time}</b>\n"
    "Часовой пояс: <b>{zone}</b>\n"
    "Уровень в этом боте: <b>{level}</b>\n"
    "Язык объяснений: <b>{lang}</b>"
)
PROFILE_PENDING = "Вопросов в день со следующего вопроса дня ({when}): <b>{n}</b>"
WHEN_TODAY = "сегодня в <b>{time}</b>"
WHEN_TOMORROW = "завтра в <b>{time}</b>"
WHEN_LATER = "{date} в <b>{time}</b>"
PROFILE_PAUSED_LINE = "⏸️ <b>Сейчас пауза</b>: вопросы и напоминания не приходят."
PROFILE_BUTTON_COURSE = "Какой язык учим"
PROFILE_COURSE = (
    "🌐 <b>Какой язык учим?</b>\nУ каждого языка свой уровень и свой прогресс: он сохранится, если перейти на другой. "
    "Серия дней общая."
)
COURSE_BUTTON = "{language} · {level}"  # a language he has begun
COURSE_BUTTON_DUE = "{language} · {level} · повторить: {n}"
TOAST_COURSE_SAME = "Сейчас и так учим {language}."
COURSE_NEW = (
    "🌐 <b>Теперь учим {language}.</b> Уровень: <b>{level}</b>.\nКурс {was} сохранён, вернуться можно в профиле."
)
COURSE_BACK = (
    "🌐 <b>Снова учим {language}.</b> Уровень: <b>{level}</b>, весь прогресс на месте.\n"
    "Курс {was} сохранён, вернуться можно в профиле."
)
COURSE_TEST = (
    "🌐 <b>Теперь учим {language}.</b> Начнём с теста, он покажет твой уровень.\n"
    "Курс {was} сохранён, вернуться можно в профиле."
)
TOAST_OTHER_COURSE = "Этот вопрос из курса {language}. Перейти на него можно в профиле."
PROFILE_BUTTON_INTERESTS = "Темы предложений"
PROFILE_BUTTON_QUESTIONS = "Вопросов в день"
PROFILE_BUTTON_TIME = "Время вопроса дня"
PROFILE_BUTTON_ZONE = "Часовой пояс"
PROFILE_BUTTON_LEVEL = "Уровень"
PROFILE_BUTTON_RETAKE = "Пройти тест уровня заново"
PROFILE_BUTTON_LANG = "Язык объяснений"
PROFILE_BUTTON_FINISHED = "Выученные темы"
PROFILE_BUTTON_RESUME = "Снять с паузы"
PROFILE_BUTTON_DELETE = "Удалить мои данные"
PROFILE_BUTTON_BACK = "В профиль"
PROFILE_INTERESTS = (
    "🎯 <b>О чём должны быть твои предложения?</b>\n<i>Нажми на тему, чтобы включить её или выключить.</i>"
)
PROFILE_TOAST_ONE_INTEREST = "Оставь хотя бы одну тему."
PROFILE_QUESTIONS = (
    "📬 <b>Сколько вопросов в день тебе присылать?</b>\n"
    "Новое число начнёт действовать со следующего вопроса дня: {when}."
)
PROFILE_QUESTIONS_TODAY = (
    "📬 <b>Сколько вопросов в день тебе присылать?</b>\n"
    "Сегодняшние вопросы ещё не начались, так что новое число начнёт действовать сразу."
)
PROFILE_QUESTIONS_SET = (
    "Готово. Вопросов в день: <b>{n}</b>, начиная со следующего вопроса дня: {when}. До этого всё остаётся как было."
)
PROFILE_QUESTIONS_SET_TODAY = "Готово. Вопросов в день: <b>{n}</b>, уже начиная с сегодняшних."
PROFILE_TIME = "⏰ <b>Во сколько присылать вопрос дня?</b>\nСейчас он приходит в <b>{time}</b>."
PROFILE_TIME_SET = (
    "Готово. Следующий вопрос придёт, как и было запланировано, в <b>{next}</b>, "
    "а дальше будет приходить в <b>{new}</b>."
)
PROFILE_LEVEL = (
    "📶 <b>Твой уровень в этом боте сейчас {level}.</b>\nЕсли выбрать другой, он сменится сразу. "
    "Уровни, темы которых у тебя уже пройдены, здесь не предлагаются."
)
PROFILE_NO_TEST = "Для этого языка теста уровня пока нет."
PROFILE_NO_LEVELS = "<i>Сейчас нет уровня, на который можно перейти вручную.</i>"
PROFILE_RETAKE_WAIT = "Тест уровня можно проходить заново раз в три месяца. Следующая попытка откроется <b>{date}</b>."
PROFILE_LANG = "🌐 <b>На каком языке присылать объяснения?</b>"
PROFILE_LANG_RU = "Русский"
PROFILE_LANG_EN = "English"
PROFILE_TOAST_LANG_SET = "Готово, язык объяснений изменён."
PROFILE_FINISHED = "🎉 <b>Твои выученные темы</b>\n<i>Нажми на тему, чтобы убрать её повторения или вернуть их.</i>"
PROFILE_FINISHED_NONE = "Выученных тем пока нет."
PROFILE_BUTTON_REPEAT_THEME = "Повторять: {title}"
PROFILE_BUTTON_DROP_THEME = "Убрать: {title}"
PROFILE_PAUSED = (
    "⏸️ <b>Пауза включена.</b>\nВопросы и напоминания приходить не будут, а серия замрёт и подождёт тебя. "
    "Снять паузу можно в профиле: он в /menu."
)
PROFILE_RESUMED = "▶️ <b>С возвращением.</b>\nВопросы снова включены."
ENGLISH_OFFER = (
    "🌐 <b>Первая тема уровня B2 или выше выучена.</b>\nТеперь объяснения могут приходить на английском. "
    "Переключить их? Решать тебе."
)
ENGLISH_YES = "Да, на английском"
ENGLISH_NO = "Оставить на русском"
ENGLISH_ON = "<b>Готово, объяснения теперь на английском.</b>\nВернуть русский можно в профиле: он в /menu."
ENGLISH_TOAST_NO = "Хорошо, объяснения остаются на русском. Поменять это можно в профиле."

# Task 28

MISSED_NOTICE = (
    "<b>Последние несколько дней вопросы остались без ответа.</b>\nТак бывает. Если сейчас не до них, я могу "
    "поставить паузу, присылать вопрос дня в другое время или задавать меньше вопросов."
)
MISSED_PAUSE = "Поставить на паузу"
MISSED_TIME = "Сменить время"
MISSED_FEWER = "Меньше вопросов в день"
REMINDER = (
    "⏰ <b>Осталось вопросов на сегодня: {left}.</b>\nОтветь на них до прихода следующего вопроса дня, "
    "и день засчитается. Следующий вопрос откроет кнопка под этим сообщением."
)
FOLLOWUP = "<b>Настройка бота осталась незаконченной.</b>\nНажми кнопку, и продолжим с того же места."
FOLLOWUP_CONTINUE = "Продолжить"

# Task 30

TOAST_REPORT_TAKEN = (
    "Спасибо за сигнал. Это задание тебе больше не попадётся, его проверят. Твой ответ всё равно засчитан."
)
TOAST_REPORT_AGAIN = "Сообщение об этом задании уже есть, оно на проверке."
TOAST_REPORT_CAP = "На сегодня все 3 сообщения о проблемах уже использованы, это не учтено. Твой ответ засчитан."

# Task 31

DELETE_CONFIRM = (
    "⚠️ <b>Удалить все твои данные?</b>\nТвоя тетрадь, ответы и настройки удалятся сразу и навсегда. "
    "В резервных копиях и журналах они продержатся ещё до 7 дней, а потом исчезнут и оттуда. "
    "Статистика по темам останется только в виде общих сумм, которые на тебя не указывают. "
    "Записи о нажатиях и ответах, которые уже ушли в сервис аналитики PostHog, останутся там под случайным номером, "
    "который больше не ведёт к тебе."
)
BUTTON_DELETE_YES = "Да, удалить всё"
BUTTON_DELETE_NO = "Нет, оставить"
TOAST_DELETE_KEPT = "Ничего не удалено."
DELETE_DONE = "<b>Готово, все твои данные удалены.</b>\nЕсли захочешь начать заново, нажми /start."
REPLY_BETA_FULL = "<b>Закрытая бета сейчас заполнена</b>, свободных мест пока нет."

# Formatting task A

KIND_FILL_GAP = "✏️ <b>Заполни пропуск</b>"
KIND_PICK_WORD = "🔤 <b>Выбери слово</b>"
KIND_PICK_SENTENCE = "🔎 <b>Выбери верное предложение</b>"
KIND_PICK_REPLY = "💬 <b>Выбери лучший ответ</b>"
KIND_PICK_MEANING = "💡 <b>Что это значит?</b>"
KIND_BUILD = "🧩 <b>Собери предложение</b>"
BUILD_HINT = "<i>Нажимай слова по порядку.</i>"
BUILD_HINT_SPARE = "<i>Нажимай слова по порядку. Есть лишние.</i>"
BUTTON_BUILD_UNDO = "⌫ Убрать"
BUTTON_BUILD_DONE = "✅ Проверить"
TOAST_BUILD_FIRST = "Сначала собери предложение из слов."
KIND_LISTEN = "🎧 <b>Послушай и собери предложение</b>"
LISTEN_HINT = "<i>Нажимай слова в том порядке, в каком их слышишь.</i>"
LISTEN_HINT_SPARE = "<i>Нажимай слова в том порядке, в каком их слышишь. Есть лишние.</i>"
LISTEN_FIRST = "🎧 <i>Послушай сообщение выше. Чтобы прочитать текст, нажми на него.</i>"
BUTTON_CANNOT_LISTEN = "🔇 Сейчас не могу слушать"
EXPLAIN_BUILT_OTHER = "<b>Твой вариант.</b> Он не совпадает с верным: сравни слова и их порядок."
EXPLAIN_BUILT_ALSO = "👌 <b>Так тоже верно:</b> {built}"
EXPLAIN_HEARD_ALSO = "👌 <b>Так тоже верно, но в записи сказано чуть иначе:</b> {built}"
EXPLAIN_HEARD_MISS = "👂 <i>Ошибка на слух не снижает прогресс в теме.</i>"
EXPLAIN_TRANSLATION = "💬 <b>Перевод:</b> {translation}"
EXPLAIN_MISTAKES = "<b>Какие ошибки здесь бывают</b>"
QUESTION_TRANSLATION = "Перевод: <tg-spoiler>{translation}</tg-spoiler>"
RULE_CARD_TRAP = "❗️ <b>Ловушка.</b> {trap}"

# Formatting task B

DAY_CARD_TITLE = "🏁 <b>На сегодня всё</b>"
DAY_CARD_FREEZES = "🥶 Заморозки в запасе: <b>{freezes}</b>"

# Task R2

ONB_FIRST_QUESTIONS = "✏️ <b>Начнём сразу с трёх вопросов.</b> Время и число вопросов в день выберешь после них."
SETTINGS_FIRST = "🏁 <b>Первые вопросы позади!</b>\nОсталось выбрать, сколько вопросов присылать и когда."
SETTINGS_AGAIN = "⚙️ <b>Настроим всё под тебя?</b>\nПока я присылаю вопросы в то время, когда мы начали."

# Language and the interests menu (2026-12-09)

ONB_LANGUAGE = "🌐 <b>Какой язык учим?</b>"
BUTTON_LANGUAGE_EN = "English"
BUTTON_LANGUAGE_ES = "Español · скоро"
BUTTON_LANGUAGE_DE = "Deutsch · скоро"
BUTTON_LANGUAGE_FR = "Français · скоро"
BUTTON_LANGUAGE_ZH = "中文 · скоро"
BUTTON_TAUGHT_ES = "Español"  # the same two once their courses are there
BUTTON_TAUGHT_ZH = "中文"
TOAST_LANGUAGE_SOON = "Скоро. Пока учим {languages}."
LANGUAGE_EN = "английский"  # the language he learns, as a subject or an object
LANGUAGE_ES = "испанский"
LANGUAGE_ZH = "китайский"
LANGUAGE_EN_OF = "английского"  # and after "уровень" or "курс"
LANGUAGE_ES_OF = "испанского"
LANGUAGE_ZH_OF = "китайского"
LANGUAGE_ANY_OF = "языка"  # before he has picked one
LANGUAGES_LAST = "{others} и {last}"  # the last two of a list of languages
INTEREST_MARVEL_RIVALS = "Marvel Rivals"
INTEREST_GAMES = "Онлайн-игры"  # the three together, where their names are hidden
INTEREST_CHATTING = "Общение"
INTEREST_TRAVEL = "Поездки и переезд"
BUTTON_GAMES = "Игры ›"
BUTTON_GAMES_PICKED = "Игры · {n} ›"
BUTTON_GAMES_BACK = "‹ Назад"
BUTTON_TOPIC_BACK = "‹ Назад"  # under the profile's question for his own topic: back to the interests, not asked
ONB_GAMES = "🎮 <b>О каких играх будут предложения?</b>"

# Friends (2026-12-10)

PROFILE_BUTTON_FRIENDS = "Друзья"
FRIENDS_NONE = "👥 <b>Друзья</b>\nВместе держать серию проще. Позови друга: вы будете видеть серии друг друга."
FRIENDS_BOARD_TITLE = "👥 <b>Друзья на этой неделе</b>"
FRIENDS_LINE = "{place}. {name}: <b>{days} из 7</b> дн. · 🥵 {streak}{today}"
FRIENDS_YOU = "<b>{name} (ты)</b>"
FRIENDS_TODAY = " · ✅ сегодня"
FRIENDS_NO_NAME = "Друг"
FRIENDS_MORE = "и ещё {n}"
FRIENDS_RULES = "<i>Здесь считаются закрытые дни, а не уровень.\nКаждый понедельник неделя начинается заново.</i>"
FRIENDS_LINK = "Твоя ссылка для друзей:\n{link}"
BUTTON_FRIENDS_SHARE = "📨 Позвать друга"
FRIENDS_SHARE_TEXT = "Тренирую {language} по паре вопросов в день. Давай вместе: будем видеть серии друг друга."
# A friend's name is never declined and nothing after it agrees with it: every text reads the same for a man and a
# woman (2026-12-10).
FRIENDS_JOINED = (
    "🎉 По твоей ссылке пришёл новый друг: {name}. Теперь вы видите серии друг друга в «Друзьях» (/menu). "
    "Убрать из друзей можно там же."
)
# to the one who opened a link; the link's owner hears the same (FRIENDS_CONNECTED) and, not having chosen it, how to
# undo it
FRIENDS_ADDED = "🤝 {name} теперь у тебя в друзьях. Ваши серии видны в «Друзьях» (/menu)."

# Friends: the invite reward and the nudge (2026-12-10). Never a word of a broken streak or a missed day.

FRIENDS_CONNECTED = (
    "🤝 {name} теперь у тебя в друзьях. Ваши серии видны в «Друзьях» (/menu). Убрать из друзей можно там же."
)
FRIENDS_REWARD_BOTH = "🥶 За твои три дня ты и {name} получили по заморозке серии."
FRIENDS_REWARD_FRIEND = "🥶 За твои три дня {name} получает заморозку серии, а у тебя их и так полный запас."
# to the inviter, of his own freeze alone: it is true whether or not he holds the most already
FRIENDS_REWARD_NOTICE = "🥶 {name}: третий день закрыт. Тебе заморозка серии, если запас ещё не полный."
FRIENDS_NUDGE = "👋 {name}: день уже закрыт. Твои вопросы ждут."

# Friends: the learner's controls and the limit (2026-12-10)

BUTTON_FRIENDS_MANAGE = "Управлять"
FRIENDS_MANAGE = "👥 <b>Управление друзьями</b>\nНажми на имя, чтобы убрать из друзей. Друг об этом не узнает."
FRIENDS_MANAGE_NONE = "👥 <b>Управление друзьями</b>\nДрузей пока нет."
# what closes the door to a removed friend who still holds the link: no text promises he can never come back
FRIENDS_MANAGE_NOTE = (
    "<i>Сигналы — это сообщения о том, что друг уже закрыл день. Если ссылка попала к чужим, смени её: "
    "по старой больше никто не придёт, а друзья останутся.</i>"
)
BUTTON_FRIENDS_REMOVE = "✕ {name}"
BUTTON_FRIENDS_NUDGES_ON = "Сигналы от друзей: вкл"
BUTTON_FRIENDS_NUDGES_OFF = "Сигналы от друзей: выкл"
BUTTON_FRIENDS_NEW_LINK = "Сменить ссылку"
BUTTON_FRIENDS_BACK = "‹ Назад"
TOAST_FRIENDS_NEW_LINK = "Готово, ссылка новая. Старая больше не работает."
TOAST_FRIENDS_BUSY = "Не получилось, нажми ещё раз через секунду."
FRIENDS_FULL_THEIRS = "В этом списке друзей уже нет места"
FRIENDS_FULL_MINE = "У тебя уже слишком много друзей: убери кого-нибудь в «Друзьях»"

# The menu (the founder, 2026-12-22): /menu is the one command the bot lists and names; its message carries a button for
# every screen. The old commands still work when typed, but no text sends him to them.

MENU = "📋 <b>Меню</b>\nВыбери, что открыть."
MENU_ONBOARDING = "📋 <b>Меню</b>\nСначала закончим настройку, это пара минут. Всё остальное откроется сразу после неё."
MENU_BUTTON_TODAY = "📝 Вопрос на сегодня"
MENU_BUTTON_PLAN = "🗺️ План тем"
MENU_BUTTON_STATS = "📊 Статистика"
MENU_BUTTON_COURSE = "📚 Учим: {language}"
MENU_BUTTON_PROFILE = "👤 Профиль"
MENU_BUTTON_FRIENDS = "🤝 Друзья"
MENU_BUTTON_HELP = "ℹ️ Помощь"
MENU_BUTTON_CONTINUE = "▶️ Продолжить настройку"

# The interface language (the founder, 2026-12-22): the menu's last button opens the choice of the language of the menu,
# the buttons and the bot's messages. Each language is named in its own on both sets of texts, so a learner who cannot
# read the language of the moment still finds his own.

MENU_BUTTON_UI_LANG = "🌐 Язык: русский"
UI_LANG = (
    "🌐 <b>На каком языке показывать меню и сообщения?</b>\nЯзык объяснений к ответам меняется отдельно, в профиле."
)
BUTTON_UI_LANG_RU = "Русский"
BUTTON_UI_LANG_EN = "English"
TOAST_UI_LANG_SET = "Готово: меню и сообщения теперь на русском."

# The weekly note (2026-12-22)

WEEKLY_TITLE = "🗓 <b>Твоя неделя</b>"
WEEKLY_DAYS = "Дней с ответами: <b>{days} из 7</b>"
WEEKLY_DAYS_MORE = "Дней с ответами: <b>{days} из 7</b>, на {more} больше, чем неделей раньше"
WEEKLY_ANSWERS = "Вопросов с ответом: <b>{answered}</b>"
WEEKLY_ANSWERS_RIGHT = "Вопросов с ответом: <b>{answered}</b>, верных ответов: <b>{right}</b>"
WEEKLY_LEARNED = "🎉 <b>Выучено за неделю</b>"
WEEKLY_LEARNED_MORE = "и ещё {n}"
WEEKLY_MISTAKE = "🔎 Чаще всего возвращалась ошибка на тему «{title}». За неделю таких ошибок: <b>{hits}</b>"
WEEKLY_NEXT = "➡️ Дальше в твоём плане: <b>{title}</b>"
WEEKLY_PLACE = "🤝 Твоё место среди друзей на этой неделе: <b>{place} из {total}</b>"
WEEKLY_CLOSE_FULL = "Ответы каждый день, все семь дней. Отличная неделя!"
WEEKLY_CLOSE_GOOD = "Хороший ритм: так {language} и закрепляется."
WEEKLY_CLOSE_LIGHT = "Каждый ответ идёт в дело. Впереди новая неделя, продолжим."
PROFILE_BUTTON_WEEKLY_ON = "Итоги недели: вкл"
PROFILE_BUTTON_WEEKLY_OFF = "Итоги недели: выкл"
PROFILE_BUTTON_SOUND_ON = "Звук: включён"
PROFILE_BUTTON_SOUND_OFF = "Звук: выключен"
TOAST_SOUND_ON = "Готово: буду присылать озвучку."
TOAST_SOUND_OFF = "Готово: озвучки больше не будет."
TOAST_WEEKLY_ON = "Готово: по воскресеньям вечером буду присылать итоги недели."
TOAST_WEEKLY_OFF = "Готово: итоги недели больше не придут."

# My words

MENU_BUTTON_WORDS = "🔤 Мои слова"
WORDS_TITLE = "🔤 <b>Мои слова</b>"
WORDS_NONE = (
    "🔤 <b>Мои слова</b>\nЗдесь пока пусто, и это нормально: слова приходят сами. Иногда под объяснением есть строка "
    "«📝 Слово на заметку». Такое слово сразу попадёт сюда, и его можно будет повторять."
)
WORDS_COUNTS = "Всего: <b>{total}</b> · повторить сегодня: <b>{due}</b>"
WORDS_COUNTS_NONE_DUE = "Всего: <b>{total}</b> · на сегодня повторений нет"
WORDS_LEARNED = " · ✅ выучено"
WORDS_PAGE = "<i>Страница {page} из {pages}</i>"
WORDS_CARD = "🔤 Слово <b>{i}</b> из <b>{n}</b>"
WORDS_DONE = "🏁 <b>Повторение закончено.</b>\nСлов повторено: <b>{reviewed}</b>, из них знаешь: <b>{known}</b>."
BUTTON_WORDS_REVIEW = "🔁 Повторить: {n}"
BUTTON_WORDS_NEWER = "‹ Новее"
BUTTON_WORDS_OLDER = "Раньше ›"
BUTTON_WORDS_MENU = "‹ В меню"
BUTTON_WORDS_LIST = "‹ К списку слов"
BUTTON_WORDS_SHOW = "👀 Показать перевод"
BUTTON_WORDS_KNOW = "✅ Знаю"
BUTTON_WORDS_NOT_YET = "🔁 Ещё нет"
BUTTON_WORDS_DAY_CARD = "🔤 Слова к повторению: {n}"

# A question to the coach

BUTTON_ASK = "❓ Спросить"
BUTTON_ASK_AGAIN = "❓ Ещё вопрос"
BUTTON_ASK_CANCEL = "Отмена"
ASK_PROMPT = "❓ Напиши свой вопрос об этом задании одним сообщением.\nСегодня осталось вопросов: <b>{left}</b>."
ASK_CANCELLED = "Хорошо, без вопроса."
ASK_TOO_LONG = "Вопрос длиннее {limit} символов. Сократи его и отправь ещё раз."
ASK_ANSWER = "💬 {answer}\n\n<i>Это написал ИИ, он может ошибаться.</i>"
ASK_OFF_TOPIC = "Я отвечаю только на вопросы об этом задании и его правиле."
ASK_FAILED = "Не получилось ответить. Этот вопрос не засчитан, попробуй ещё раз чуть позже."
ASK_FAILED_LAST = "Не получилось ответить. Этот вопрос не засчитан."  # when no other question is offered
TOAST_ASK_NONE_LEFT = "На сегодня вопросы закончились. Новые появятся завтра."
TOAST_ASK_NO_MORE = "Сегодня больше не получится задать вопрос. Новые появятся завтра."  # three have failed
TOAST_ASK_CLOSED = "Сейчас не могу ответить. Попробуй позже."

# The line over the day's first question (2026-12-29, coach.flow.day_line), its fact alone: coach.render.day_tails ends
# it. {when} is one of the first two.

DAY_LINE_YESTERDAY = "Вчера"
DAY_LINE_LAST_TIME = "В прошлый раз"
DAY_LINE_SECOND_DAY = "👋 <b>Второй день.</b>"
DAY_LINE_SAME_DATE = "👋 <b>Второй заход.</b>"  # the second set on the date he joined
DAY_LINE_SECOND = "{when} получилось {right} из {total}."
DAY_LINE_SECOND_NONE = "Первые вопросы позади."
DAY_LINE_STREAK = "🥵 <b>{days} дней подряд!</b>"  # 7, 14, 30, 50, every hundred
DAY_LINE_NEW_THEME = "🎉 <b>Прошлая тема выучена!</b>"
DAY_LINE_REVIEW = "🔁 <b>Этой теме уже {weeks}.</b>"
DAY_LINE_ALMOST_ONE = "🏁 <b>Ещё один верный ответ</b>, и тема выучена."
DAY_LINE_ALMOST = "🏁 <b>Ещё {n} верных ответа</b>, и тема выучена."  # 2 or 3
DAY_LINE_MISSED_ONLY = "🎯 <b>{when} вопрос не поддался.</b>"
DAY_LINE_MISSED_ONE = "🎯 <b>{when} {n} вопрос из {total} не поддался.</b>"
DAY_LINE_MISSED_FEW = "🎯 <b>{when} {n} вопроса из {total} не поддались.</b>"
DAY_LINE_MISSED_MANY = "🎯 <b>{when} {n} вопросов из {total} не поддались.</b>"
WEEK = "неделя"  # one alone: "уже неделя"
WEEKS_ONE = "{n} неделя"
WEEKS_FEW = "{n} недели"
WEEKS_MANY = "{n} недель"

# The phone app (coach.api)

APP_CODE = (  # the answer to /app: with this code a learner of the bot signs in to the app
    "📱 <b>Код для входа в приложение:</b> <code>{code}</code>\n"
    "Он действует 10 минут и только один раз. Никому его не показывай: он открывает твои занятия."
)
APP_PHONES = "Сейчас вход выполнен на телефонах: <b>{n}</b>."  # under the code, when a phone is signed in already
APP_SIGNED_IN = (  # said in the chat when a phone has signed in with a code
    "📱 <b>С твоим кодом вошли в приложение.</b>\n"
    "Если это не ты, нажми кнопку ниже: на всех телефонах придётся войти заново."
)
BUTTON_APP_SIGN_OUT = "Выйти на всех телефонах"
APP_SIGNED_OUT = (
    "✅ <b>Готово, вход закрыт на всех телефонах.</b>\n"
    "Чтобы снова открыть свои занятия в приложении, понадобится новый код."
)
IN_MENU = ": он в /menu"  # what follows the profile in some texts above; the app has no commands and leaves it out
IN_BOT = " в этом боте"  # what follows his level or its topics in some texts above; the app leaves it out too

# The page on his data (coach.api.privacy)

PRIVACY_IN_THIS_LANGUAGE = "По-русски"  # the link to it from the page in the other language
PRIVACY_TITLE = "Политика конфиденциальности"
PRIVACY = (
    "Langcher учит языкам в приложении для телефона и в боте в Telegram. Здесь сказано, что он о тебе хранит, зачем, "
    "кто это видит и как всё удалить. Действует с 1 января 2027 года.\n\n"
    "<b>Что хранится</b>\n"
    "То, без чего не идут занятия: язык, который ты учишь, твой уровень и темы предложений, ответы на вопросы, слова на "
    "повторении, серия дней, время вопросов и часовой пояс, остальные настройки, твои сообщения об ошибках в заданиях. "
    "И записи о том, что и когда ты нажимаешь.\n"
    "Приложение не спрашивает ни имени, ни почты, ни номера телефона. Вместо них у него случайный ключ. Сам ключ лежит "
    "только в твоём телефоне, а у нас хранятся его отпечаток, система телефона и версия приложения.\n"
    "Если ты занимаешься в боте, хранятся ещё номер твоего аккаунта в Telegram, язык Telegram и твоё имя в нём, твоя "
    "собственная тема, вопросы, которые ты пишешь о заданиях, и ответы на них, список друзей, кто тебя пригласил и какая "
    "ссылка привела тебя к нам.\n"
    "Друзья видят твоё имя, серию, сколько дней на этой неделе закрыто и закрыт ли сегодняшний. Другом становится "
    "каждый, кто откроет твою ссылку для друзей. Убрать его и сменить ссылку можно в «Друзьях».\n"
    "Адрес, с которого телефон выходит в интернет, нужен серверу на короткое время, чтобы отбивать злоупотребления. "
    "Рядом с твоими занятиями он не записывается.\n\n"
    "<b>Зачем</b>\n"
    "Чтобы подбирать вопросы, помнить твой прогресс и спрашивать вовремя. А ещё чтобы видеть, что в Langcher работает "
    "плохо, и чинить это. Рекламы здесь нет, и твои данные никому не продаются.\n\n"
    "<b>Где это лежит и кто ещё это видит</b>\n"
    "База данных и аудио к заданиям лежат у Supabase, в дата-центре в Ирландии.\n"
    "Твои нажатия, ответы, настройки, система телефона и версия приложения попадают в сервис аналитики PostHog, на его "
    "серверы в Европейском союзе. Они идут под случайным номером: без имени, без аккаунта в Telegram и без того, что ты "
    "пишешь.\n"
    "Когда ты в боте задаёшь вопрос о задании или предлагаешь свою тему, этот текст получает OpenAI в США. Кто его "
    "написал, мы не сообщаем.\n"
    "Всё, что ты делаешь в боте, проходит через Telegram по его собственным правилам.\n\n"
    "<b>Сколько это хранится</b>\n"
    "Пока ты не удалишь. После удаления данные сразу исчезают из базы, а из резервных копий и журналов в течение 7 дней. "
    "Остаются общие числа по темам, которые ни на кого не указывают, и записи в PostHog под случайным номером, который "
    "больше никуда не ведёт.\n\n"
    "<b>Как всё удалить</b>\n"
    "В приложении: «Профиль», затем «Удалить мои данные».\n"
    "В боте: команда /menu, «Профиль», «Удалить мои данные».\n"
    "Приложения больше нет на телефоне? Напиши нам ({contact}), с какого дня ты занимаешься, какой язык и какие темы у "
    "тебя выбраны. По имени тебя не найти: приложение его не знает.\n\n"
    "<b>Твои права</b>\n"
    "Можно узнать, что о тебе хранится, получить копию, исправить ошибку, возразить против аналитики или попросить всё "
    "удалить. Напиши нам: {contact}. Если ответ тебя не устроит, можно пожаловаться в орган по защите данных своей "
    "страны.\n\n"
    "<b>Дети</b>\n"
    "Langcher не рассчитан на детей младше 13 лет.\n\n"
    "<b>Если что-то изменится</b>\n"
    "Новая версия появится на этой странице вместе с датой, с которой она действует."
)
