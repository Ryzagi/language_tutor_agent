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
