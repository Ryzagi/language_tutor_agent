"""How the line that opens a learner's day ends (coach.flow.day_line), in the words of one of his topics (founder,
2026-12-29). The line's first sentence tells the fact, in the interface texts; the second one, here, plays on
the topic, so it holds for any number and any grammar theme. Each is written in Russian and in English, and the ones of
a situation take turns by the day. ``general`` is for the learners without a topic of the list, an own topic among them.

{next} is the number of days in a row that today makes."""

from collections.abc import Mapping
from types import ModuleType

from coach.render import texts_en

SECOND, STREAK, NEW_THEME, REVIEW, ALMOST, MISSED = SITUATIONS = (
    "second",  # his second day
    "streak",  # a round number of days in a row
    "new_theme",  # the last theme is learned and a new one starts
    "review",  # a theme learned a week ago or more
    "almost",  # up to three right answers to go
    "missed",  # what he did not get right the last time
)
GENERAL = "general"

TAILS: Mapping[str, Mapping[str, tuple[tuple[str, str], ...]]] = {
    GENERAL: {
        SECOND: (("Идём дальше!", "Let's keep going!"),),
        STREAK: (("Ответь сегодня, и будет {next}.", "Answer today and it's {next}."),),
        NEW_THEME: (("Сегодня начинаем новую.", "A new one starts today."),),
        REVIEW: (("Проверим, что осталось в памяти.", "Let's see what stuck."),),
        ALMOST: (("Совсем чуть-чуть!", "So close!"),),
        MISSED: (
            ("Сегодня новая попытка.", "Today's another chance."),
            ("Сегодня разберёмся.", "Let's sort it out today."),
            ("Ничего страшного, идём дальше.", "No big deal, let's keep going."),
        ),
    },
    "travel": {
        SECOND: (
            ("Чемодан собран, едем дальше!", "Bags are packed, let's keep moving!"),
            ("Первая остановка позади, едем ко второй.", "First stop done, on to the second."),
        ),
        STREAK: (
            (
                "Следующая остановка: {next}. Ответь сегодня, и мы там.",
                "Next stop: {next}. Answer today and we're there.",
            ),
            ("Ответь сегодня, и билет на день {next} твой.", "Answer today and you've got a ticket to day {next}."),
        ),
        NEW_THEME: (
            ("Ставим штамп в паспорт и едем дальше.", "Stamp your passport, we're moving on."),
            ("Сегодня новая остановка на карте.", "There's a new stop on the map today."),
        ),
        REVIEW: (
            ("Заглянем туда ещё раз, ненадолго.", "Let's go back for a quick visit."),
            ("Посмотрим, что осталось в чемодане.", "Let's see what's still in your suitcase."),
        ),
        ALMOST: (
            ("Посадку уже объявили.", "They're already boarding."),
            ("Отель уже видно из окна.", "You can already see the hotel."),
        ),
        MISSED: (
            ("Этот рейс улетел, летим следующим.", "We missed that flight, let's catch the next one."),
            ("Сегодня перестроим маршрут.", "Let's find a better route today."),
            ("Багаж задержался, сегодня заберём.", "The luggage got delayed, let's pick it up today."),
        ),
    },
    "medicine": {
        SECOND: (
            ("Пациент идёт на поправку!", "The patient is getting better!"),
            ("Пульс в норме, можно продолжать.", "Pulse looks good, you can carry on."),
        ),
        STREAK: (
            ("Прими сегодняшнюю дозу, и будет {next}.", "Take today's dose and it's {next}."),
            ("Доктор велел: ответь сегодня, и будет {next}.", "Doctor's orders: answer today and it's {next}."),
        ),
        NEW_THEME: (
            ("Эту вылечили. Следующая!", "That one's cured. Next, please!"),
            ("Сегодня принимаем новую.", "Today we're seeing a new one."),
        ),
        REVIEW: (
            ("Пора на плановый осмотр.", "Time for a check-up."),
            ("Проверим рефлексы.", "Let's test your reflexes."),
        ),
        ALMOST: (
            ("Скоро на выписку.", "Almost ready to go home."),
            ("Осталось чуть-чуть долечить.", "Just a little more treatment."),
        ),
        MISSED: (
            ("Сегодня повторный приём.", "Today is the follow-up visit."),
            ("Рецепт простой: ещё немного практики.", "The prescription is simple: a little more practice."),
            ("Ничего серьёзного, сегодня долечим.", "Nothing serious, we'll treat it today."),
        ),
    },
    "tech": {
        SECOND: (
            ("Сборка прошла, работаем дальше!", "The build passed, let's keep going!"),
            ("Первый коммит есть, пишем второй.", "First commit done, let's write the second."),
        ),
        STREAK: (
            ("Отличный аптайм! Ответь сегодня, и будет {next}.", "Great uptime! Answer today and it's {next}."),
            ("Не роняй прод: ответь сегодня, и будет {next}.", "Keep the server up: answer today and it's {next}."),
        ),
        NEW_THEME: (
            ("Релиз готов, сегодня берём новую задачу.", "That one's shipped, so we pick a new task today."),
            ("Тикет закрыт, сегодня открываем новый.", "Ticket closed, we open a new one today."),
        ),
        REVIEW: (
            ("Прогоним тесты: вдруг что-то сломалось.", "Let's run the tests and see if anything broke."),
            ("Проверим, всё ли сохранилось.", "Let's see if everything was saved."),
        ),
        ALMOST: (
            ("Осталось пройти ревью.", "Only the review is left."),
            ("Загрузка почти завершена.", "The download is almost complete."),
        ),
        MISSED: (
            ("Сегодня отладим.", "Time to debug."),
            ("Сегодня выпустим исправление.", "Let's ship a fix today."),
            ("Перезапускаем и пробуем снова.", "Let's restart and try again."),
        ),
    },
    "interviews": {
        SECOND: (
            ("Тебя зовут на второй этап!", "You're through to the second round!"),
            ("Познакомились, теперь поговорим.", "We've met, now let's talk."),
        ),
        STREAK: (
            (
                "Это можно писать в резюме. Ответь сегодня, и будет {next}.",
                "Put it on your CV. Answer today and it's {next}.",
            ),
            (
                "Надёжный кандидат! Ответь сегодня, и будет {next}.",
                "A reliable candidate! Answer today and it's {next}.",
            ),
        ),
        NEW_THEME: (
            (
                "Испытательный срок пройден! Сегодня новая.",
                "You passed probation! A new one starts today.",
            ),
            ("Добавь её в резюме, а сегодня начнём новую.", "Add it to your CV, and let's start a new one today."),
        ),
        REVIEW: (
            ("Представь, что об этом спросят на собеседовании.", "Imagine they ask you about it at an interview."),
            ("Расскажи о своём опыте.", "Tell us about your experience."),
        ),
        ALMOST: (
            ("Оффер уже готовят.", "They're already writing the offer."),
            ("Это финальный этап.", "This is the final round."),
        ),
        MISSED: (
            ("Мы решили тебе перезвонить.", "We've decided to call you back."),
            ("Сегодня подготовимся лучше.", "Let's prepare better today."),
            ("Сегодня второе собеседование.", "You've got a second interview today."),
        ),
    },
    "chatting": {
        SECOND: (
            ("Разговор завязался, продолжаем!", "We're getting on well, let's keep talking!"),
            ("На чём мы остановились?", "Now, where were we?"),
        ),
        STREAK: (
            (
                "Не оставляй меня на прочитанном: ответь, и будет {next}.",
                "Don't leave me on read: answer and it's {next}.",
            ),
            (
                "Общаемся каждый день! Ответь сегодня, и будет {next}.",
                "We talk every day! Answer today and it's {next}.",
            ),
        ),
        NEW_THEME: (
            ("Сменим тему разговора?", "Shall we change the subject?"),
            ("Сегодня поболтаем о новой.", "Let's chat about a new one today."),
        ),
        REVIEW: (
            ("Напомни, на чём мы тогда остановились?", "Remind me, where did we leave off?"),
            ("Пролистаем переписку вверх.", "Let's scroll up the chat."),
        ),
        ALMOST: (
            ("Мы почти договорили.", "We're almost done talking about it."),
            ("Ещё пара слов, и всё.", "Just a few more words."),
        ),
        MISSED: (
            ("Сегодня попробуем сказать иначе.", "Let's put it another way today."),
            ("Сообщение не дошло, отправим ещё раз.", "The message didn't go through, let's send it again."),
            ("С кем не бывает! Поговорим ещё.", "It happens! Let's talk some more."),
        ),
    },
    "lol": {
        SECOND: (
            ("Линия за тобой, пушим дальше!", "You're winning the lane, keep pushing!"),
            ("Первая кровь есть, фармим дальше.", "First blood is yours, keep farming."),
        ),
        STREAK: (
            (
                "Тебя не остановить! Ответь сегодня, и будет {next}.",
                "You're unstoppable! Answer today and it's {next}.",
            ),
            ("Копи стаки: ответь сегодня, и будет {next}.", "Keep stacking: answer today and it's {next}."),
        ),
        NEW_THEME: (
            ("Башня упала, идём к следующей.", "Tower down, on to the next one."),
            ("Дракон наш, сегодня будет новый.", "Dragon's ours, and a new one spawns today."),
        ),
        REVIEW: (
            ("Проверим, стоит ли ещё тот вард.", "Let's see if that ward is still up."),
            ("Лагерь в лесу снова ожил, зачистим?", "The jungle camp is back up. Shall we clear it?"),
        ),
        ALMOST: (
            ("Нексус уже открыт.", "The Nexus is open."),
            ("Осталось добить нексус.", "Just finish the Nexus."),
        ),
        MISSED: (
            ("Респаун готов, возвращаемся на линию.", "You've respawned, so back to lane."),
            ("Закупаемся на базе и снова в бой.", "Buy your items and get back in the fight."),
            ("Враг флешнул и ушёл, сегодня догоним.", "They flashed away. Let's catch them today."),
        ),
    },
    "overwatch": {
        SECOND: (
            ("Груз едет, не отходи от него!", "The payload is moving, stay on it!"),
            ("Точка наша, идём к следующей.", "The point is ours, on to the next one."),
        ),
        STREAK: (
            ("Ты в ударе! Ответь сегодня, и будет {next}.", "You're on fire! Answer today and it's {next}."),
            ("Заряжай ульту: ответь сегодня, и будет {next}.", "Charge your ultimate: answer today and it's {next}."),
        ),
        NEW_THEME: (
            ("Матч за нами! Сегодня новая карта.", "We won that one! New map today."),
            ("Меняем героя: сегодня новая тема.", "Time to swap heroes: new topic today."),
        ),
        REVIEW: (
            ("Вернёмся на старую карту.", "Let's go back to an old map."),
            ("Проверим, помнишь ли ты все аптечки.", "Let's see if you still know where the health packs are."),
        ),
        ALMOST: (
            ("Груз почти у цели.", "The payload is almost there."),
            ("Овертайм, держим точку!", "Overtime, hold the point!"),
        ),
        MISSED: (
            ("Перегруппируемся и зайдём ещё раз.", "Let's regroup and go in again."),
            ("Выходим с респауна и пробуем снова.", "Out of spawn and back to the point."),
            ("Новый план: сегодня берём точку.", "New plan: today we take the point."),
        ),
    },
    "marvel_rivals": {
        SECOND: (
            ("Команда в сборе, погнали!", "The team's all here, let's go!"),
            ("Первая миссия позади, впереди вторая.", "One mission down, here comes the next."),
        ),
        STREAK: (
            (
                "Твоя сила растёт! Ответь сегодня, и будет {next}.",
                "Your power is growing! Answer today and it's {next}.",
            ),
            ("У героев нет выходных: ответь, и будет {next}.", "Heroes don't take days off: answer and it's {next}."),
        ),
        NEW_THEME: (
            ("Злодей повержен, но уже идёт новый.", "Villain down, but here comes another."),
            ("Сегодня открываем новый выпуск комикса.", "Let's open a new issue of the comic today."),
        ),
        REVIEW: (
            ("Слетаем в прошлое и проверим.", "Let's hop back in time and check."),
            (
                "Старый злодей вернулся, покажи ему, кто тут герой.",
                "An old villain is back. Show them who's the hero.",
            ),
        ),
        ALMOST: (
            ("Финальная битва уже близко.", "The final battle is close."),
            ("Сцена после титров уже скоро.", "The post-credits scene is coming."),
        ),
        MISSED: (
            ("Герои тоже падают. Сегодня реванш.", "Heroes fall too. Today is the rematch."),
            ("Собираем команду и пробуем снова.", "Let's get the team together and try again."),
            ("Злодей сбежал, сегодня поймаем.", "The villain got away. Let's catch them today."),
        ),
    },
}


def tail(topic: str, situation: str, day: int, t: ModuleType, **filled: object) -> str:
    """How the line on ``situation`` ends in the words of ``topic``, in the language of ``t``; the ones there are take
    turns by ``day``."""
    pairs = TAILS[topic][situation]
    return pairs[day % len(pairs)][t is texts_en].format(**filled)
