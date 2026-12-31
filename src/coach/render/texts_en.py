"""Every interface text of the bot, in English: the same names as ``texts_ru``, with the same ``str.format`` fields and
the same kind of text (an HTML message, or a plain toast, button label or command description), section by section.

The voice: plain, friendly and informal, no guilt, the emoji of the Russian text in the same places. No long dash (the
founder, 2026-12-22): a colon, a comma or a full stop instead, and "to" in a range. A button's name quoted in a
message stands in curly quotes and matches the English label, without its emoji. Messages use HTML parse mode, so a
text holds no ``<``, ``>`` or ``&`` outside the tags Telegram knows; toasts, button labels and command descriptions
are plain text and hold no tag. Content stays as it is: an exercise, its Russian translation or cue, the explanations
(``explain_lang``) and the rule cards."""

# Task 14

TOAST_OLD_BUTTON = "This button doesn't do anything anymore."
TOAST_ALREADY_ANSWERED = "You've already answered this one. Here's the explanation again."
TOAST_EXPIRED = "This question has expired. Today's question is waiting for you in /menu."
TOAST_PRESS_START = "Tap /start to begin."
TOAST_ONE_MOMENT = "One moment, your question is on its way."
REPLY_USE_BUTTONS = (
    "I can't read typed messages yet. Answer with the buttons under the question, and find everything else in /menu."
)
REPLY_PRESS_START = "Send /start to begin."

BUTTON_DONT_KNOW = "🤷 I don't know"
BUTTON_RULE = "📖 Rule"
BUTTON_NEXT = "➡️ Next"
BUTTON_LATER = "⏳ Later today"
BUTTON_REPORT = "⚠️ Report a problem"

EXPLAIN_RIGHT = "✅ <b>Right, keep it up.</b>"
EXPLAIN_WRONG = "❌ <b>Not quite this time.</b> Here's the right answer:"
EXPLAIN_DONT_KNOW = "🤝 <b>It's fine not to know.</b> Here's the answer:"
EXPLAIN_WRONG_OPTION = "❌ {option}"
EXPLAIN_YOUR_CHOICE = "<b>Your answer.</b> {why}"
EXPLAIN_OTHERS = "<b>Why the other options do not fit</b>"
EXPLAIN_OTHER = "<b>Why the other option does not fit</b>"
EXPLAIN_OTHER_OPTION = "• <b>{option}</b>\n{why}"
EXPLAIN_THEME = "📚 <b>Topic:</b> {title}"
EXPLAIN_THEME_TERM = "📚 <b>Topic:</b> {title} ({term})"
EXPLAIN_GLOSS = "📝 <b>Word to remember:</b> {gloss}"
QUESTION_EXPIRED = "<i>This question has expired and no longer counts.</i>"
# The rule card is Russian content and is drawn with texts_ru's title and trap (``exercise.rule_card_screen``); this
# one and RULE_CARD_TRAP stand here so the two modules hold the same names.
RULE_CARD_TITLE = "📘 <b>{title}</b>"

# Task 16

WELCOME_BACK = "👋 <b>Welcome back, good to see you.</b>\nHere's today's question."
STREAK_NOTE_BROKEN = "🥵 Your streak starts over. Your record for days in a row: <b>{longest}</b>."
STREAK_NOTE_FREEZE = "🥶 <b>A freeze kept your streak going</b> on the day you missed."
RUN_COUNTER = "Question <b>{n}/{total}</b>"
QUESTION_REPEATED = "🔁 You have seen this question before. Try it again."
RUN_ENDED_NO_STOCK = (
    "<b>I had to stop the check</b>: there are no new questions on this topic yet. "
    "Your attempt isn't used up, so try again later."
)
COURSE_AWAY = (
    "🛠 <b>The {language} course is being updated.</b>\nThere are no questions for now, but all your progress is saved. "
    "Come back a little later."
)
DAY_DONE = "🏁 <b>You're all done for today.</b>\nYour next question comes at <b>{time}</b>. If you'd like more, tap “One more”."
DAY_DONE_NO_MORE = (
    "🏁 <b>You're all done for today.</b>\nThere are no more extra questions today. "
    "Your next question comes at <b>{time}</b>."
)
BUTTON_ONE_MORE = "➕ One more"

# Task 17

COUNTER_UP = "📈 {bar} +1 → <b>{counter}/{top}</b>"
COUNTER_DOWN = "📈 {bar} −1 → <b>{counter}/{top}</b>"
COUNTER_HELD = "📈 {bar} <b>{counter}/{top}</b>"
COUNTER_DAYS_LEFT = " · days with answers still needed to learn the topic: {days}"
THEME_PASSED = "🎉 <b>Topic learned: {title}</b>"
THEME_PASSED_NEXT = "Next in your plan: <b>{title}</b>"
THEME_PASSED_ASK = "<i>What should we do with this topic now?</i>"
BUTTON_REPEAT = "Review it now and then"
BUTTON_DROP = "Drop it"
MOVE_DOWN_OFFER = "<b>Let's strengthen {to} first</b>, and {level} will wait for you."
BUTTON_MOVE_DOWN = "Switch to {to}"
BUTTON_STAY = "Stay at {level}"
LEVEL_UP_OFFER = (
    "📈 <b>Looks like a higher level might suit you.</b>\nWant a check? Five questions on {to} topics: "
    "get three right and you move up to {to}."
)
BUTTON_TAKE_CHECK = "Take the check"
BUTTON_NOT_NOW = "Not now"
TEST_OUT_OFFER = (
    "<b>Your first five answers on “{title}” are right.</b>\n"
    "You can take a check of it right away: five right answers in a row and the topic counts as learned."
)
BUTTON_TEST_OUT = "Start the check"
THEME_STUCK = "<b>“{title}” isn't clicking yet.</b>\nLet's strengthen the basics."
HOLE_FOUND = "<b>A check showed that “{title}” needs some work.</b>\nIt's been added to your plan."
THEME_REOPENED = "<b>“{title}” is back for a little while</b>: a mistake from it keeps coming up."
DROPPED_THEME_REVIEW = "<b>Tomorrow there'll be one review question on “{title}”</b>: a mistake from it is back."
LEVEL_CHECK_PASSED = "📈 <b>Check passed.</b>\nYour level in this bot is now <b>{new}</b>."
LEVEL_FINISHED = "📈 <b>You've finished every {old} topic in this bot.</b>\nNext up: <b>{new}</b> topics."
LEVEL_MOVED_DOWN = "<b>Your level in this bot is now {new}.</b>\nLet's strengthen the basics, and it'll get easier."
LEVEL_SET = "Done, your level in this bot is now <b>{new}</b>."
MAP_FINISHED = "🏆 <b>You've finished the whole topic map.</b>\nReviews and practice carry on."
TEST_OUT_FAILED = "<b>It didn't work out this time, and that's fine.</b>\n“{title}” stays in your plan, and we'll go through it as usual."
LEVEL_UP_CHECK_FAILED = "<b>We're staying at {level} for now.</b>\nThat's fine, I'll offer the check again later."

# Task 18

DAY_CARD_DONE = "Questions done: <b>{done}</b>"
DAY_CARD_EXTRAS_WAITING = "Questions on today's mistake still waiting: <b>{left}</b>"
BUTTON_EXTRAS = "Questions on my mistake"
DAY_CARD_STREAK = "🥵 Days in a row: <b>{days}</b>"
DAY_CARD_PROGRESS = "📈 <b>{title}</b>\n{bar} <b>{counter}/{top}</b>"
DAY_CARD_DAYS_TO_GO = "At your pace, days left until the topic is learned: about <b>{days}</b>"
DAY_CARD_REVIEWS_AT_ONE = (
    "<i>At one question a day, reviews take up more and more room, so new topics come more slowly. "
    "“One more” adds a question on your topic.</i>"
)
DAY_CARD_TOMORROW = "⏰ Your next question comes at <b>{time}</b>."
BUTTON_TOO_HARD = "Too hard"
BUTTON_TOO_EASY = "Too easy"

# Task 21

PLACEMENT_QUESTION = "🧭 <b>Level test</b> · {n}/{total}"
PLACEMENT_RESULT = (
    "🧭 <b>Your level: {level}</b> (an estimate)\nFrom your second week, I'll sometimes check what you "
    "know from lower levels too and tell you if something needs work."
)
PLACEMENT_DECLARED = "You said {declared}, and the test showed <b>{level}</b>. So we'll start with {level}."
PLACEMENT_CHOSEN = "🎯 <b>Your level: {level}</b>"
PLACEMENT_MISSED_HEADER = "<b>A quick look at the questions where the right answer was different</b>"
PLACEMENT_MISSED_LINE = "• <i>{sentence}</i> Correct: <b>{right}</b>. {why}"
PLACEMENT_RETAKE_RESULT = "🧭 <b>The test showed level {level}.</b>"
PLACEMENT_RETAKE_SAME = "Your level stays <b>{level}</b>: the test agrees with it."
PLACEMENT_RETAKE_DONE = "You stay at <b>{current}</b>: you've already finished the {level} topics in this bot."
PLACEMENT_RESUME = "🧭 <b>You've answered {answered} of {total}.</b>\nYou can finish the test or start from the level estimated so far."
PLACEMENT_RESUME_EMPTY = "🧭 <b>The test is still waiting for you, no answers yet.</b>\nChoose how to go on."
PLACEMENT_BTN_CONTINUE = "Finish the test"
PLACEMENT_BTN_ESTIMATE = "Start at {level} (estimate)"
PLACEMENT_BTN_DECLARED = "Start at {level}"
PLACEMENT_BTN_PICK = "Choose a level"
PLACEMENT_PICK_LEVEL = "<b>Which level shall we start at?</b>"
PLACEMENT_DROPPED = (
    "🧭 <b>The test's questions have been updated</b>, so the test you began is closed. You can take it again."
)

# Task 22

ONB_GREETING = (
    "👋 <b>Hi! I help you learn English every day</b>\n\n"
    "• A few short questions with explanations, at a time that suits you\n\n"
    "• <b>I find gaps you don't know you have.</b> From your second week, I also check what you know from levels below "
    "your current one. If something has slipped, I tell you and add it to your plan.\n\n"
    "Let's pick your language, interests and level"
)
# the greeting once more than English is taught: it comes before he picks the language, so it promises none
ONB_GREETING_LANGUAGES = (
    "👋 <b>Hi! I help you learn languages every day</b>\n\n"
    "• A few short questions with explanations, at a time that suits you\n\n"
    "• <b>I find gaps you don't know you have.</b> From your second week, I also check what you know from levels below "
    "your current one. If something has slipped, I tell you and add it to your plan.\n\n"
    "Let's pick your language, interests and level"
)
ONB_GO = "Start"
BUTTON_OTHER_LANGUAGE = "🌐 Интерфейс на русском"
ONB_INTERESTS = "🎯 <b>What should your sentences be about?</b>\n<i>Pick one or more topics and tap “Done”.</i>"
ONB_CUSTOM_LINE = "Your topic: <b>{custom}</b>"
INTEREST_GENERAL = "A bit of everything"
INTEREST_LOL = "League of Legends"
INTEREST_OVERWATCH = "Overwatch"
INTEREST_MEDICINE = "Medicine"
INTEREST_TECH = "Tech and IT"
INTEREST_INTERVIEWS = "Job interviews"
INTEREST_CUSTOM = "My own topic"
ONB_PICKED = "✅ {label}"
ONB_INTERESTS_DONE = "Done"
TOAST_PICK_INTEREST = "Pick at least one topic."
ONB_CUSTOM_PROMPT = (
    "✍️ <b>Type your topic in a couple of words, up to 40 characters.</b>\n"
    "Until sentences on it are written, you'll get general ones."
)
TOPIC_REJECTED = "I can't use “{topic}” as a topic for sentences, so they'll be on general topics."
ONB_COURSE_AWAY = (
    "🛠 <b>The {language} course is being updated.</b>\nPick another language for now, or come back a little later."
)
ONB_LEVEL = "📶 <b>What's your {language} level right now?</b>\nIt decides where we start."
LEVEL_BEGINNER = "I'm starting from zero"
LEVEL_KNOW = "I know my level ({levels})"
LEVELS_RANGE = "{first} to {last}"  # the levels he may name, when there are several
LEVEL_UNSURE = "Not sure (take a mini test)"
ONB_DECLARED = "📶 <b>Choose your level.</b>\nYou can check it with a test afterwards."
QUESTIONS_ONE = "{n} question"  # a number of questions: 1; then the rest, which in Russian has two forms
QUESTIONS_FEW = "{n} questions"
QUESTIONS_MANY = "{n} questions"
ONB_CHECK_OFFER = (
    "🧭 <b>OK, {level}. Want to check it with a test?</b>\n"
    "The test has {questions} and takes a few minutes. You can also start at {level} right away."
)
CHECK_TAKE = "Take the test"
CHECK_SKIP = "Start without the test"
ONB_RESULT_BEGINNER = "🎯 <b>We'll start from the very beginning.</b>"
ONB_RESULT_DECLARED = (
    "🎯 <b>Your level: {level}</b> (as you said)\nFrom your second week, I'll sometimes check what you "
    "know from lower levels too and tell you if something needs work."
)
ONB_QUESTIONS = (
    "📬 <b>How many questions a day should I send you?</b>\n"
    "I suggest 3 or 5. You can change this any time in your profile: it's in /menu."
)
PACE_TITLE = "The more questions, the sooner the next grammar topic:"
PACE_1 = "1️⃣ about every <b>3 to 5 weeks</b>"
PACE_3 = "3️⃣ about every <b>8 days</b>"
PACE_5 = "5️⃣ about every <b>4 to 5 days</b>"
PACE_10 = "🔟 about every <b>2 to 3 days</b>"

# Task 23

ONB_FAST_START = (
    "<b>At one question a day, the first grammar topic goes slowly.</b>\nWant a quick start? For the first week I'll send "
    "3 questions a day, and one a day after that."
)
FAST_YES = "Yes, quick start"
FAST_NO = "No, one a day from the start"
ONB_ZONE = (
    "🕐 <b>What time is it for you now?</b>\nTap your time, so that questions come exactly by your clock. "
    "The city next to it is only a hint."
)
ZONE_BUTTON = "{time} · {city}"
ZONE_MORE = "More cities"
ZONE_BACK = "Back"
CITY_LOS_ANGELES = "California"
CITY_NEW_YORK = "New York"
CITY_LONDON = "London"
CITY_BERLIN = "Berlin"
CITY_RIGA = "Riga"
CITY_JERUSALEM = "Israel"
CITY_MOSCOW = "Moscow"
CITY_ISTANBUL = "Istanbul"
CITY_TBILISI = "Tbilisi"
CITY_YEREVAN = "Yerevan"
CITY_DUBAI = "Dubai"
CITY_SAMARA = "Samara"
CITY_YEKATERINBURG = "Yekaterinburg"
CITY_ALMATY = "Almaty"
CITY_OMSK = "Omsk"
CITY_NOVOSIBIRSK = "Novosibirsk"
CITY_IRKUTSK = "Irkutsk"
CITY_YAKUTSK = "Yakutsk"
CITY_VLADIVOSTOK = "Vladivostok"
ONB_TIME = "⏰ <b>When should I send your questions?</b>\nYou can change the time in your profile whenever you like."
TIME_MORNING = "🌅 Morning, {time}"
TIME_AFTERNOON = "☀️ Afternoon, {time}"
TIME_EVENING = "🌆 Evening, {time}"
TIME_NIGHT = "🌙 Night, {time}"
TIME_OTHER = "Another time"
ONB_TIME_GRID = "⏰ <b>Choose when to send your questions.</b>"
ONB_DONE = (
    "✅ <b>All set.</b>\nThe question of the day will come at <b>{time}</b> your time. You can change the time, the "
    "number of questions and everything else in your profile: it's in /menu."
)
CMD_MENU = "Menu: today's question, plan, profile and everything else"

# Task 24

TOAST_ONE_MORE_LIMIT = "You've had all 10 extra questions for today. There'll be more tomorrow."
TOAST_NOTHING_MORE = "There's nothing more to practice right now. Your plan continues tomorrow."
TOAST_NO_STOCK = "There's no new question for this right now. Try again later."
TOAST_ANSWER_OPEN_FIRST = "First answer the question that's already in front of you, then tap again."
TOAST_STAY_LEVEL = "Staying at {level}. The “Too hard” button is always there."
MOVE_DOWN_LEVEL_DONE = (
    "<b>You've already finished the {below} topics in this bot</b>, so there's nothing to strengthen there. "
    "We're staying at {level}."
)
TOAST_CHECK_LATER = "OK, no check. I may offer it again in a couple of weeks."
LEVEL_UP_NOTHING_TO_ASK = (
    "<b>You've already practiced every {level} topic</b>, so there are no new questions for a check. "
    "You'll move up once you've finished the topics of your level."
)
TOAST_TEST_OUT_LATER = "OK. The “I know this” button stays in your topic plan."
TOAST_REPEAT_KEPT = "The topic will come back for review now and then."
TOAST_DROPPED = "No more scheduled reviews of this topic. You can bring them back in your profile."

# Task 25

PLAN_LEVEL = (
    "🗺️ <b>{level} (estimate)</b>\n<i>This is your level in this bot for grammar and word usage, not a certificate.</i>"
)
PLAN_MASTERED = "{level}: topics learned <b>{passed} of {total}</b>"
PLAN_CHECKED = "More topics of this level confirmed by checks: <b>{count}</b>"
PLAN_GAPS = "First we fill the gaps from {levels}: <b>{count}</b>"
PLAN_ACTIVE_TITLE = "<b>Practicing now</b>"
PLAN_ACTIVE_LINE = "• {title}\n{bar} <b>{counter}/{target}</b>"
PLAN_PAUSED_LINE = "• {title}: paused at <b>{counter}/{target}</b>, back later"
PLAN_NEXT_TITLE = "<b>Next</b>"
PLAN_NEXT_LINE = "• {title}"
PLAN_PACE = (
    "<i>How long a level takes is explained in “Help”. The “I know this” button starts a five-question check of the "
    "topic: get them all right and the topic counts as learned.</i>"
)
PLAN_TEST_OUT_BUTTON = "I know this: {title}"
PLAN_OTHER_THEMES_BUTTON = "Other topics: {count}"
PLAN_THEMES = (
    "<b>I know this</b>\nPick a topic. The check is five questions: get them all right and the topic counts as learned."
)
BUTTON_PLAN_THEMES_BACK = "‹ Back"
BUTTON_PLAN_THEMES_MORE = "More ›"
STATS_TITLE = "📊 <b>Statistics</b>"
STATS_TITLE_OF = "📊 <b>Statistics: {language}</b>"  # when he has begun several languages
STATS_STREAK_SHARED = " (one for all languages)"  # after the streak, then too
STATS_BUTTON_LEARN = "▶️ Learn {language}"
STATS_TODAY = "Today: <b>{answers}</b> answered, <b>{right}</b> right"
STATS_TOTAL = "In total: <b>{answers}</b> answered, <b>{right}</b> right ({share}%)"
STATS_NO_ANSWERS = "No answers yet. The numbers appear after your first question."
STATS_MISTAKES_TITLE = "<b>Your most common mistakes in the last two weeks</b>"
STATS_LINE = "{rank}. {title}. Mistakes of this kind: <b>{hits}</b>"
STATS_NONE = "No repeated mistakes in the last two weeks."
HELP = (
    "ℹ️ <b>How it all works</b>\n"
    "The first question of the day comes on its own: that's your notification. Answer all of the day's questions "
    "before the next one arrives, and your streak goes on.\n\n"
    "<b>Menu</b>\n"
    "Everything else opens from one command, /menu. Its message has these buttons:\n"
    "• “Today's question”: the question of the day, if it's still waiting for an answer\n"
    "• “Topic plan”: your topics and the “I know this” buttons\n"
    "• “Statistics”: your answers, your streak and your common mistakes\n"
    "• “My words”: your words to remember and their review\n"
    "• “Friends”: your friends and their streaks\n"
    "• “Profile”: your settings and the language you're learning\n"
    "• “Help”: this help\n"
    "• “Language”: the language of the menu and messages\n\n"
    "“I don't know” is an honest answer, so feel free to pick it. If something is wrong with an exercise, tap "
    "“Report a problem”.\n\n"
    "This isn't a full {language} course: it's daily practice that helps grammar stick. "
    "Your level here is the bot's estimate for grammar and word usage, not a certificate.\n\n"
    "<i>To make the bot better, your button taps, answers and settings (level, interests, languages) are recorded in "
    "the analytics service PostHog under a random number: without your name, your Telegram account or anything you "
    "type. The kinds of messages the bot sent you (a question, a reminder or a notice) are recorded there too, but not "
    "their text.</i>\n\n"
    "<blockquote expandable><b>How long a level takes</b>\n"
    "A level has 40 topics. If you answer every day, it takes about 3.5 years at 1 question a day, about 11 months "
    "at 3, about 6 months at 5 and about 3 months at 10. A real language level takes roughly 100 to 200 hours of "
    "lessons with a teacher or a course, and a few minutes a day add up to 6 to 30 hours a year.</blockquote>"
)

# Task 26

PROFILE = (
    "👤 <b>Profile</b>\n"
    "Learning: <b>{course}</b>\n"
    "Sentence topics: <b>{interests}</b>\n"
    "Questions a day: <b>{per_day}</b>\n"
    "Question of the day at: <b>{time}</b>\n"
    "Time zone: <b>{zone}</b>\n"
    "Level in this bot: <b>{level}</b>\n"
    "Explanations in: <b>{lang}</b>"
)
PROFILE_PENDING = "Questions a day from your next question of the day ({when}): <b>{n}</b>"
WHEN_TODAY = "today at <b>{time}</b>"
WHEN_TOMORROW = "tomorrow at <b>{time}</b>"
WHEN_LATER = "on {date} at <b>{time}</b>"
PROFILE_PAUSED_LINE = "⏸️ <b>Paused right now</b>: no questions or reminders are sent."
PROFILE_BUTTON_COURSE = "Language I'm learning"
PROFILE_COURSE = (
    "🌐 <b>Which language are we learning?</b>\nEach language has its own level and progress, and keeps them when you "
    "move to another. Your streak is one for all."
)
COURSE_BUTTON = "{language} · {level}"  # a language he has begun
COURSE_BUTTON_DUE = "{language} · {level} · to review: {n}"
TOAST_COURSE_SAME = "We're already learning {language}."
COURSE_NEW = (
    "🌐 <b>Now we're learning {language}.</b> Level: <b>{level}</b>.\n"
    "Your {was} course is saved: you can go back to it in your profile."
)
COURSE_BACK = (
    "🌐 <b>We're learning {language} again.</b> Level: <b>{level}</b>, with all your progress.\n"
    "Your {was} course is saved: you can go back to it in your profile."
)
COURSE_TEST = (
    "🌐 <b>Now we're learning {language}.</b> Let's start with a test that shows your level.\n"
    "Your {was} course is saved: you can go back to it in your profile."
)
TOAST_OTHER_COURSE = "This question is from the {language} course. You can switch to it in your profile."
PROFILE_BUTTON_INTERESTS = "Sentence topics"
PROFILE_BUTTON_QUESTIONS = "Questions a day"
PROFILE_BUTTON_TIME = "Question time"
PROFILE_BUTTON_ZONE = "Time zone"
PROFILE_BUTTON_LEVEL = "Level"
PROFILE_BUTTON_RETAKE = "Retake the level test"
PROFILE_BUTTON_LANG = "Explanation language"
PROFILE_BUTTON_FINISHED = "Learned topics"
PROFILE_BUTTON_RESUME = "Resume"
PROFILE_BUTTON_DELETE = "Delete my data"
PROFILE_BUTTON_BACK = "Back to profile"
PROFILE_INTERESTS = "🎯 <b>What should your sentences be about?</b>\n<i>Tap a topic to turn it on or off.</i>"
PROFILE_TOAST_ONE_INTEREST = "Keep at least one topic."
PROFILE_QUESTIONS = (
    "📬 <b>How many questions a day should I send you?</b>\n"
    "The new number starts with your next question of the day: {when}."
)
PROFILE_QUESTIONS_TODAY = (
    "📬 <b>How many questions a day should I send you?</b>\n"
    "Today's questions haven't started yet, so the new number starts right away."
)
PROFILE_QUESTIONS_SET = (
    "Done. Questions a day: <b>{n}</b>, starting with your next question of the day: {when}. "
    "Until then everything stays as it was."
)
PROFILE_QUESTIONS_SET_TODAY = "Done. Questions a day: <b>{n}</b>, starting with today's."
PROFILE_TIME = "⏰ <b>What time should I send the question of the day?</b>\nRight now it comes at <b>{time}</b>."
PROFILE_TIME_SET = "Done. Your next question still comes as planned, at <b>{next}</b>, and after that at <b>{new}</b>."
PROFILE_LEVEL = (
    "📶 <b>Your level in this bot is {level} right now.</b>\nIf you choose another one, it changes right away. "
    "Levels whose topics you've already finished aren't offered here."
)
PROFILE_NO_TEST = "There is no level test for this language yet."
PROFILE_NO_LEVELS = "<i>There's no level you can switch to by hand right now.</i>"
PROFILE_RETAKE_WAIT = "You can retake the level test once every three months. Your next try opens on <b>{date}</b>."
PROFILE_LANG = "🌐 <b>Which language should the explanations be in?</b>"
PROFILE_LANG_RU = "Russian"
PROFILE_LANG_EN = "English"
PROFILE_TOAST_LANG_SET = "Done, the explanation language is changed."
PROFILE_FINISHED = "🎉 <b>Your learned topics</b>\n<i>Tap a topic to drop its reviews or bring them back.</i>"
PROFILE_FINISHED_NONE = "No learned topics yet."
PROFILE_BUTTON_REPEAT_THEME = "Review: {title}"
PROFILE_BUTTON_DROP_THEME = "Drop: {title}"
PROFILE_PAUSED = (
    "⏸️ <b>Paused.</b>\nNo questions or reminders will come, and your streak will freeze and wait for you. "
    "You can resume in your profile: it's in /menu."
)
PROFILE_RESUMED = "▶️ <b>Welcome back.</b>\nQuestions are on again."
ENGLISH_OFFER = (
    "🌐 <b>You've learned your first topic at B2 or above.</b>\nThe explanations can now come in English. "
    "Switch them? It's up to you."
)
ENGLISH_YES = "Yes, in English"
ENGLISH_NO = "Keep them in Russian"
ENGLISH_ON = (
    "<b>Done, the explanations are in English now.</b>\nYou can switch back to Russian in your profile: it's in /menu."
)
ENGLISH_TOAST_NO = "OK, the explanations stay in Russian. You can change this in your profile."

# Task 28

MISSED_NOTICE = (
    "<b>The questions of the last few days went unanswered.</b>\nThat happens. If now's not a good time, I can "
    "pause, send the question of the day at another time or ask fewer questions."
)
MISSED_PAUSE = "Pause"
MISSED_TIME = "Change the time"
MISSED_FEWER = "Fewer questions a day"
REMINDER = (
    "⏰ <b>Questions left for today: {left}.</b>\nAnswer them before the next question of the day arrives, "
    "and the day counts. The button under this message opens the next question."
)
FOLLOWUP = "<b>Your bot setup isn't finished yet.</b>\nTap the button and we'll pick up where you left off."
FOLLOWUP_CONTINUE = "Continue"

# Task 30

TOAST_REPORT_TAKEN = (
    "Thanks for letting us know. You won't see this exercise again, and it'll be checked. Your answer still counts."
)
TOAST_REPORT_AGAIN = "This exercise has already been reported and is being checked."
TOAST_REPORT_CAP = "You've used all 3 problem reports for today, so this one isn't counted. Your answer counts."

# Task 31

DELETE_CONFIRM = (
    "⚠️ <b>Delete all your data?</b>\nYour learning progress, answers and settings will be deleted right away and "
    "for good. Backups and logs keep them for up to 7 more days, then they're gone from there too. "
    "Topic statistics stay only as overall totals that don't point to you. "
    "Records of your taps and answers that were already sent to the analytics service PostHog stay there under a random "
    "number that no longer leads to you."
)
BUTTON_DELETE_YES = "Yes, delete everything"
BUTTON_DELETE_NO = "No, keep it"
TOAST_DELETE_KEPT = "Nothing was deleted."
DELETE_DONE = "<b>Done, all your data is deleted.</b>\nIf you'd like to start again, tap /start."
REPLY_BETA_FULL = "<b>The closed beta is full right now</b>, and there are no free spots yet."

# Formatting task A

KIND_FILL_GAP = "✏️ <b>Fill in the gap</b>"
KIND_PICK_WORD = "🔤 <b>Choose the word</b>"
KIND_PICK_SENTENCE = "🔎 <b>Choose the correct sentence</b>"
KIND_PICK_REPLY = "💬 <b>Choose the best reply</b>"
KIND_PICK_MEANING = "💡 <b>What does it mean?</b>"
KIND_BUILD = "🧩 <b>Build the sentence</b>"
BUILD_HINT = "<i>Tap the words in order.</i>"
BUILD_HINT_SPARE = "<i>Tap the words in order. Not all of them are needed.</i>"
BUTTON_BUILD_UNDO = "⌫ Undo"
BUTTON_BUILD_DONE = "✅ Check"
TOAST_BUILD_FIRST = "Build the sentence from the words first."
KIND_LISTEN = "🎧 <b>Listen and build the sentence</b>"
LISTEN_HINT = "<i>Tap the words in the order you hear them.</i>"
LISTEN_HINT_SPARE = "<i>Tap the words in the order you hear them. Not all of them are needed.</i>"
LISTEN_FIRST = "🎧 <i>Listen to the message above. Tap the hidden text if you want to read it.</i>"
BUTTON_CANNOT_LISTEN = "🔇 I can't listen now"
EXPLAIN_BUILT_OTHER = "<b>Your answer.</b> It is not the same as the right one: compare the words and their order."
EXPLAIN_BUILT_ALSO = "👌 <b>This is right too:</b> {built}"
EXPLAIN_HEARD_ALSO = "👌 <b>This is right too, but the recording says it a little differently:</b> {built}"
EXPLAIN_HEARD_MISS = "👂 <i>A mistake by ear does not lower your progress in the topic.</i>"
EXPLAIN_TRANSLATION = "💬 <b>Translation:</b> {translation}"
EXPLAIN_MISTAKES = "<b>Mistakes people make here</b>"
QUESTION_TRANSLATION = "Translation: <tg-spoiler>{translation}</tg-spoiler>"
RULE_CARD_TRAP = "❗️ <b>Trap.</b> {trap}"

# Formatting task B

DAY_CARD_TITLE = "🏁 <b>That's it for today</b>"
DAY_CARD_FREEZES = "🥶 Freezes in reserve: <b>{freezes}</b>"

# Task R2

ONB_FIRST_QUESTIONS = "✏️ <b>Let's start with three questions.</b> You'll choose the time and how many a day after them."
SETTINGS_FIRST = "🏁 <b>Your first questions are done!</b>\nNow choose how many questions to get and when."
SETTINGS_AGAIN = "⚙️ <b>Shall we set this up for you?</b>\nFor now, questions come at the time you first started."

# Language and the interests menu (2026-12-09)

ONB_LANGUAGE = "🌐 <b>Which language are we learning?</b>"
BUTTON_LANGUAGE_EN = "English"
BUTTON_LANGUAGE_ES = "Español · soon"
BUTTON_LANGUAGE_DE = "Deutsch · soon"
BUTTON_LANGUAGE_FR = "Français · soon"
BUTTON_LANGUAGE_ZH = "中文 · soon"
BUTTON_TAUGHT_ES = "Español"  # the same two once their courses are there
BUTTON_TAUGHT_ZH = "中文"
TOAST_LANGUAGE_SOON = "Coming soon. For now, we're learning {languages}."
LANGUAGE_EN = "English"  # the language he learns, as a subject or an object
LANGUAGE_ES = "Spanish"
LANGUAGE_ZH = "Chinese"
LANGUAGE_EN_OF = "English"  # and before "level" or "course"
LANGUAGE_ES_OF = "Spanish"
LANGUAGE_ZH_OF = "Chinese"
LANGUAGE_ANY_OF = "language"  # before he has picked one
LANGUAGES_LAST = "{others} and {last}"  # the last two of a list of languages
INTEREST_MARVEL_RIVALS = "Marvel Rivals"
INTEREST_GAMES = "Online games"  # the three together, where their names are hidden
INTEREST_CHATTING = "Small talk"
INTEREST_TRAVEL = "Travel and moving"
BUTTON_GAMES = "Games ›"
BUTTON_GAMES_PICKED = "Games · {n} ›"
BUTTON_GAMES_BACK = "‹ Back"
BUTTON_TOPIC_BACK = "‹ Back"  # under the profile's question for his own topic: back to the interests, not asked
ONB_GAMES = "🎮 <b>Which games should the sentences be about?</b>"

# Friends (2026-12-10)

PROFILE_BUTTON_FRIENDS = "Friends"
FRIENDS_NONE = (
    "👥 <b>Friends</b>\nKeeping a streak is easier together. Invite a friend: you'll see each other's streaks."
)
FRIENDS_BOARD_TITLE = "👥 <b>Friends this week</b>"
FRIENDS_LINE = "{place}. {name}: <b>{days} of 7</b> days · 🥵 {streak}{today}"
FRIENDS_YOU = "<b>{name} (you)</b>"
FRIENDS_TODAY = " · ✅ today"
FRIENDS_NO_NAME = "Friend"
FRIENDS_MORE = "and {n} more"
FRIENDS_RULES = "<i>This counts completed days, not level.\nThe week starts over every Monday.</i>"
FRIENDS_LINK = "Your link for friends:\n{link}"
BUTTON_FRIENDS_SHARE = "📨 Invite a friend"
FRIENDS_SHARE_TEXT = (
    "I'm practicing {language} with a couple of questions a day. Join me: we'll see each other's streaks."
)
# A friend's name is followed by nothing that tells a man from a woman: "they", never "he" or "she".
FRIENDS_JOINED = (
    "🎉 A new friend joined through your link: {name}. Now you can see each other's streaks in “Friends” (/menu). "
    "You can remove friends there too."
)
FRIENDS_ADDED = "🤝 {name} is now your friend. You can see each other's streaks in “Friends” (/menu)."

# Friends: the invite reward and the nudge (2026-12-10). Never a word of a broken streak or a missed day.

FRIENDS_CONNECTED = (
    "🤝 {name} is now your friend. You can see each other's streaks in “Friends” (/menu). "
    "You can remove friends there too."
)
FRIENDS_REWARD_BOTH = "🥶 For your three days, you and {name} each got a streak freeze."
FRIENDS_REWARD_FRIEND = "🥶 For your three days, {name} gets a streak freeze, and you already have a full supply."
FRIENDS_REWARD_NOTICE = "🥶 {name}: third day done. You get a streak freeze if your supply isn't full yet."
FRIENDS_NUDGE = "👋 {name}: day done. Your questions are waiting."

# Friends: the learner's controls and the limit (2026-12-10)

BUTTON_FRIENDS_MANAGE = "Manage"
FRIENDS_MANAGE = "👥 <b>Manage friends</b>\nTap a name to remove that friend. They won't be told."
FRIENDS_MANAGE_NONE = "👥 <b>Manage friends</b>\nNo friends yet."
FRIENDS_MANAGE_NOTE = (
    "<i>Nudges are messages saying a friend has already finished their day. If your link reached strangers, change "
    "it: nobody new will come through the old one, and your friends stay.</i>"
)
BUTTON_FRIENDS_REMOVE = "✕ {name}"
BUTTON_FRIENDS_NUDGES_ON = "Nudges from friends: on"
BUTTON_FRIENDS_NUDGES_OFF = "Nudges from friends: off"
BUTTON_FRIENDS_NEW_LINK = "Change link"
BUTTON_FRIENDS_BACK = "‹ Back"
TOAST_FRIENDS_NEW_LINK = "Done, here's a new link. The old one no longer works."
TOAST_FRIENDS_BUSY = "That didn't work. Tap again in a second."
FRIENDS_FULL_THEIRS = "There's no room left in this friend list"
FRIENDS_FULL_MINE = "You already have too many friends: remove someone in “Friends”"

# The menu (the founder, 2026-12-22): /menu is the one command the bot lists and names; its message carries a button for
# every screen.

MENU = "📋 <b>Menu</b>\nChoose what to open."
MENU_ONBOARDING = (
    "📋 <b>Menu</b>\nLet's finish the setup first: it takes a couple of minutes. Everything else opens right after."
)
MENU_BUTTON_TODAY = "📝 Today's question"
MENU_BUTTON_PLAN = "🗺️ Topic plan"
MENU_BUTTON_STATS = "📊 Statistics"
MENU_BUTTON_COURSE = "📚 Learning: {language}"
MENU_BUTTON_PROFILE = "👤 Profile"
MENU_BUTTON_FRIENDS = "🤝 Friends"
MENU_BUTTON_HELP = "ℹ️ Help"
MENU_BUTTON_CONTINUE = "▶️ Continue setup"

# The interface language (the founder, 2026-12-22). Each language is named in its own on both sets of texts.

MENU_BUTTON_UI_LANG = "🌐 Language: English"
UI_LANG = (
    "🌐 <b>Which language should the menu and messages be in?</b>\n"
    "The language of the explanations under your answers is a separate setting, in your profile."
)
BUTTON_UI_LANG_RU = "Русский"
BUTTON_UI_LANG_EN = "English"
TOAST_UI_LANG_SET = "Done: the menu and messages are in English now."

# The weekly note (2026-12-22)

WEEKLY_TITLE = "🗓 <b>Your week</b>"
WEEKLY_DAYS = "Days with answers: <b>{days} of 7</b>"
WEEKLY_DAYS_MORE = "Days with answers: <b>{days} of 7</b>, {more} more than the week before"
WEEKLY_ANSWERS = "Questions answered: <b>{answered}</b>"
WEEKLY_ANSWERS_RIGHT = "Questions answered: <b>{answered}</b>, right answers: <b>{right}</b>"
WEEKLY_LEARNED = "🎉 <b>Learned this week</b>"
WEEKLY_LEARNED_MORE = "and {n} more"
WEEKLY_MISTAKE = "🔎 The mistake that came up most was on “{title}”: <b>{hits}</b> times this week"
WEEKLY_NEXT = "➡️ Next in your plan: <b>{title}</b>"
WEEKLY_PLACE = "🤝 Your place among friends this week: <b>{place} of {total}</b>"
WEEKLY_CLOSE_FULL = "Answers every day, all seven days. A great week!"
WEEKLY_CLOSE_GOOD = "That's a good rhythm: this is how {language} sticks."
WEEKLY_CLOSE_LIGHT = "Every answer helps. A new week is ahead, so let's keep going."
PROFILE_BUTTON_WEEKLY_ON = "Weekly note: on"
PROFILE_BUTTON_WEEKLY_OFF = "Weekly note: off"
PROFILE_BUTTON_SOUND_ON = "Sound: on"
PROFILE_BUTTON_SOUND_OFF = "Sound: off"
TOAST_SOUND_ON = "Done: I'll play sentences to you."
TOAST_SOUND_OFF = "Done: no more sound."
TOAST_WEEKLY_ON = "Done: I'll send you a note about your week on Sunday evenings."
TOAST_WEEKLY_OFF = "Done: no more weekly notes."

# My words

MENU_BUTTON_WORDS = "🔤 My words"
WORDS_TITLE = "🔤 <b>My words</b>"
WORDS_NONE = (
    "🔤 <b>My words</b>\nNothing here yet, and that's fine: words come on their own. Some explanations have a line that "
    "says 📝 Word to remember. That word lands here right away, and you can review it later."
)
WORDS_COUNTS = "Total: <b>{total}</b> · to review today: <b>{due}</b>"
WORDS_COUNTS_NONE_DUE = "Total: <b>{total}</b> · nothing to review today"
WORDS_LEARNED = " · ✅ learned"
WORDS_PAGE = "<i>Page {page} of {pages}</i>"
WORDS_CARD = "🔤 Word <b>{i}</b> of <b>{n}</b>"
WORDS_DONE = "🏁 <b>Review finished.</b>\nWords reviewed: <b>{reviewed}</b>, and you know <b>{known}</b> of them."
BUTTON_WORDS_REVIEW = "🔁 Review: {n}"
BUTTON_WORDS_NEWER = "‹ Newer"
BUTTON_WORDS_OLDER = "Older ›"
BUTTON_WORDS_MENU = "‹ Menu"
BUTTON_WORDS_LIST = "‹ Word list"
BUTTON_WORDS_SHOW = "👀 Show translation"
BUTTON_WORDS_KNOW = "✅ I know it"
BUTTON_WORDS_NOT_YET = "🔁 Not yet"
BUTTON_WORDS_DAY_CARD = "🔤 Words to review: {n}"

# A question to the coach

BUTTON_ASK = "❓ Ask a question"
BUTTON_ASK_AGAIN = "❓ Another question"
BUTTON_ASK_CANCEL = "Cancel"
ASK_PROMPT = "❓ Write your question about this exercise in one message.\nQuestions left today: <b>{left}</b>."
ASK_CANCELLED = "OK, no question."
ASK_TOO_LONG = "Your question is longer than {limit} characters. Shorten it and send it again."
ASK_ANSWER = "💬 {answer}\n\n<i>This was written by an AI, and it can be wrong.</i>"
ASK_OFF_TOPIC = "I only answer questions about this exercise and its rule."
ASK_FAILED = "I couldn't answer that. This question wasn't counted, so try again a bit later."
ASK_FAILED_LAST = "I couldn't answer that. This question wasn't counted."
TOAST_ASK_NONE_LEFT = "You've used today's questions. New ones come tomorrow."
TOAST_ASK_NO_MORE = "You can't ask any more questions today. New ones come tomorrow."
TOAST_ASK_CLOSED = "I can't answer right now. Try again later."

# The line over the day's first question (2026-12-29, coach.flow.day_line), its fact alone: coach.render.day_tails ends
# it. {when} is one of the first two.

DAY_LINE_YESTERDAY = "yesterday"
DAY_LINE_LAST_TIME = "last time"
DAY_LINE_SECOND_DAY = "👋 <b>Day two.</b>"
DAY_LINE_SAME_DATE = "👋 <b>Round two.</b>"  # the second set on the date he joined
DAY_LINE_SECOND = "You got {right} of {total} right {when}."
DAY_LINE_SECOND_NONE = "The first questions are behind you."
DAY_LINE_STREAK = "🥵 <b>{days} days in a row!</b>"  # 7, 14, 30, 50, every hundred
DAY_LINE_NEW_THEME = "🎉 <b>You've finished the last topic!</b>"
DAY_LINE_REVIEW = "🔁 <b>You learned this {weeks} ago.</b>"
DAY_LINE_ALMOST_ONE = "🏁 <b>One more right answer</b> and this topic is done."
DAY_LINE_ALMOST = "🏁 <b>{n} more right answers</b> and this topic is done."  # 2 or 3
DAY_LINE_MISSED_ONLY = "🎯 <b>That was a tricky question {when}.</b>"
DAY_LINE_MISSED_ONE = "🎯 <b>{n} of {total} was tricky {when}.</b>"
DAY_LINE_MISSED_FEW = "🎯 <b>{n} of {total} were tricky {when}.</b>"
DAY_LINE_MISSED_MANY = "🎯 <b>{n} of {total} were tricky {when}.</b>"
WEEK = "a week"  # one alone: "a week ago"
WEEKS_ONE = "{n} week"
WEEKS_FEW = "{n} weeks"
WEEKS_MANY = "{n} weeks"

# The phone app (coach.api)

APP_CODE = (  # the answer to /app: with this code a learner of the bot signs in to the app
    "📱 <b>Your code for the app:</b> <code>{code}</code>\n"
    "It works for 10 minutes and only once. Don't show it to anyone: it opens your lessons."
)
APP_PHONES = "Phones signed in now: <b>{n}</b>."  # under the code, when a phone is signed in already
APP_SIGNED_IN = (  # said in the chat when a phone has signed in with a code
    "📱 <b>A phone has signed in to the app with your code.</b>\n"
    "If it wasn't you, press the button below: every phone will have to sign in again."
)
BUTTON_APP_SIGN_OUT = "Sign out all phones"
APP_SIGNED_OUT = (
    "✅ <b>Done, all phones are signed out.</b>\nYou'll need a new code to open your lessons in the app again."
)
IN_MENU = ": it's in /menu"  # what follows the profile in some texts above; the app has no commands and leaves it out
IN_BOT = " in this bot"  # what follows his level or its topics in some texts above; the app leaves it out too

# The page on his data (coach.api.privacy)

PRIVACY_IN_THIS_LANGUAGE = "In English"  # the link to it from the page in the other language
PRIVACY_TITLE = "Privacy policy"
PRIVACY = (
    "Langcher teaches languages in a phone app and in a Telegram bot. This page says what it keeps about you, why, who "
    "sees it and how to delete it all. In force from January 1, 2027.\n\n"
    "<b>What is kept</b>\n"
    "What your lessons can't do without: the language you're learning, your level and topics for sentences, your answers, "
    "the words you review, your streak, the time of your questions and your time zone, your other settings, and your "
    "reports of mistakes in exercises. And a record of what you tap and when.\n"
    "The app doesn't ask for your name, email or phone number. It has a random key instead. The key itself stays in your "
    "phone, and we keep its fingerprint, your phone's system and the version of the app.\n"
    "If you learn in the bot, we also keep the number of your Telegram account, your Telegram language and your name "
    "there, your own topic, the questions you write about exercises and the answers to them, your list of friends, who "
    "invited you and which link brought you to us.\n"
    "Friends see your name, your streak, how many days you've finished this week and whether today is one of them. "
    "Anyone who opens your link for friends becomes one. You can remove them and change the link in “Friends”.\n"
    "The address your phone goes online from is used by the server for a short time, to stop abuse. It isn't recorded "
    "with your lessons.\n\n"
    "<b>What for</b>\n"
    "To choose your questions, remember your progress and ask you on time. And to see what works badly in Langcher and "
    "fix it. There are no ads, and your data is never sold.\n\n"
    "<b>Where it is, and who else sees it</b>\n"
    "The database and the audio for exercises are with Supabase, in a data centre in Ireland.\n"
    "Your taps, answers and settings, your phone's system and the version of the app go to the analytics service PostHog, "
    "on its servers in the European Union. They go under a random number: without your name, your Telegram account or "
    "anything you type.\n"
    "When you ask the bot about an exercise or suggest a topic of your own there, OpenAI in the US receives that text. We "
    "don't tell it who wrote it.\n"
    "Everything you do in the bot goes through Telegram, under its own rules.\n\n"
    "<b>How long it is kept</b>\n"
    "Until you delete it. After that your data is gone from the database right away, and from backups and logs within 7 "
    "days. What stays is overall totals by topic that don't point to anyone, and records in PostHog under a random number "
    "that no longer leads anywhere.\n\n"
    "<b>How to delete it all</b>\n"
    "In the app: “Profile”, then “Delete my data”.\n"
    "In the bot: the command /menu, “Profile”, “Delete my data”.\n"
    "Is the app no longer on your phone? Write to us ({contact}) and say since what day you've been learning, and "
    "which language and topics you picked. We can't find you by name: the app doesn't know it.\n\n"
    "<b>Your rights</b>\n"
    "You can ask what is kept about you, get a copy, correct a mistake, object to the analytics or have it all deleted. "
    "Write to us: {contact}. If the answer doesn't satisfy you, you can complain to your country's data protection "
    "authority.\n\n"
    "<b>Children</b>\n"
    "Langcher isn't meant for children under 13.\n\n"
    "<b>If something changes</b>\n"
    "The new version will be on this page, with the date it is in force from."
)
