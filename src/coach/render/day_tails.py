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
        SECOND: (("Идём дальше!", "Let's go on!"),),
        STREAK: (("Ответь сегодня, и будет {next}.", "Answer today and it's {next}."),),
        NEW_THEME: (("Сегодня начинаем новую.", "A new one starts today."),),
        REVIEW: (("Проверим, что осталось в памяти.", "Let's see what stuck."),),
        ALMOST: (("Совсем чуть-чуть!", "So close!"),),
        MISSED: (
            ("Сегодня новая попытка.", "Today's another chance."),
            ("Сегодня разберёмся.", "Let's sort it out today."),
            ("Ошибки тоже учат, идём дальше.", "Mistakes teach too, so let's go on."),
        ),
    },
    "travel": {
        SECOND: (
            ("Чемодан собран, едем дальше!", "Bags are packed, let's keep moving!"),
            ("Первая остановка позади, впереди вторая.", "One stop behind us, the next one is ahead."),
        ),
        STREAK: (
            ("Ответь сегодня, следующая остановка: {next}.", "Answer today. Next stop: {next}."),
            ("Ответь сегодня, и билет на день {next} твой.", "Answer today and you've got a ticket to day {next}."),
        ),
        NEW_THEME: (
            ("Ставим штамп в паспорт, сегодня едем в новую.", "Stamp your passport, we're off to a new one today."),
            ("Сегодня новая, как новый город на карте.", "A new one today, like a new city on the map."),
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
            ("Этот рейс улетел, сегодня летим следующим.", "That flight has gone, so let's take the next one."),
            ("Сегодня перестроим маршрут.", "Let's find a better route today."),
            ("Багаж задержался, сегодня заберём.", "The luggage is late, so let's pick it up today."),
        ),
    },
    "medicine": {
        SECOND: (
            ("Пациент идёт на поправку, продолжаем.", "The patient is doing well, let's carry on."),
            ("Пульс в норме, идём дальше.", "Your pulse is fine, let's go on."),
        ),
        STREAK: (
            ("Прими сегодняшнюю дозу, и будет {next}.", "Take today's dose and it's {next}."),
            ("Соблюдай режим, и будет {next}.", "Follow the doctor's orders and it's {next}."),
        ),
        NEW_THEME: (
            ("Её выписываем, следующая уже в приёмной.", "It can go home, and the next one is in the waiting room."),
            ("Сегодня на приёме новая.", "Today we're seeing a new one."),
        ),
        REVIEW: (
            ("Пора на плановый осмотр.", "Time for a check-up."),
            ("Проверим рефлексы.", "Let's test your reflexes."),
        ),
        ALMOST: (
            ("Скоро выписка.", "It can go home soon."),
            ("Курс почти пройден.", "The treatment is almost over."),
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
            ("Проверим резервную копию у тебя в голове.", "Let's check the backup in your head."),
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
            ("Знакомство состоялось, продолжаем разговор.", "We've met, so let's keep talking."),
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
                "Испытательный срок пройден, сегодня берём новую.",
                "It passed its trial period, and a new one starts today.",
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
            ("Напомни, на чём мы тогда остановились?", "Remind me, where did we leave it?"),
            ("Пролистаем переписку вверх.", "Let's scroll up the chat."),
        ),
        ALMOST: (
            ("Мы почти договорили.", "We've almost finished this chat."),
            ("Осталось попрощаться.", "Time to say goodbye to it soon."),
        ),
        MISSED: (
            ("Сегодня попробуем сказать иначе.", "Let's put it another way today."),
            ("Сообщение не дошло, отправим ещё раз.", "The message didn't go through, let's send it again."),
            ("С кем не бывает, поговорим ещё.", "It happens to everyone, so let's talk some more."),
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
            ("Башня упала, сегодня идём к следующей.", "Tower down, and we go for the next one today."),
            ("Дракон наш, сегодня появится новый.", "The dragon is ours, and a new one spawns today."),
        ),
        REVIEW: (
            ("Проверим, стоит ли ещё тот вард.", "Let's see if that ward is still up."),
            ("Лагерь в лесу появился снова, зачистим его.", "The jungle camp is back, let's clear it again."),
        ),
        ALMOST: (
            ("Нексус уже открыт.", "The Nexus is open."),
            ("Осталось добить нексус.", "Just finish the Nexus."),
        ),
        MISSED: (
            ("Респаун готов, возвращаемся на линию.", "You've respawned, so back to lane."),
            ("Закупаемся на базе и снова в бой.", "Buy your items and get back in the fight."),
            ("Враг ушёл со вспышкой, сегодня догоним.", "They flashed away. Let's catch them today."),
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
            ("Матч за нами, сегодня новая карта.", "We won that match, and there's a new map today."),
            ("Меняем героя, сегодня начинаем новую.", "Swap heroes, a new one starts today."),
        ),
        REVIEW: (
            ("Вернёмся на старую карту.", "Let's go back to an old map."),
            ("Проверим, помнишь ли ты все аптечки.", "Let's see if you still know where the health packs are."),
        ),
        ALMOST: (
            ("Груз почти у цели.", "The payload is almost there."),
            ("Дополнительное время, держим точку!", "Overtime, hold the point!"),
        ),
        MISSED: (
            ("Перегруппируемся и зайдём ещё раз.", "Let's regroup and go in again."),
            ("Выходим с респауна и пробуем снова.", "Out of spawn and back to the point."),
            ("Сегодня сменим тактику и возьмём точку.", "New tactics today, and we take the point."),
        ),
    },
    "marvel_rivals": {
        SECOND: (
            ("Команда в сборе, продолжаем!", "The team is ready, let's go on!"),
            ("Первая миссия позади, впереди вторая.", "One mission done, here comes the second."),
        ),
        STREAK: (
            (
                "Твоя сила растёт! Ответь сегодня, и будет {next}.",
                "Your power is growing! Answer today and it's {next}.",
            ),
            ("У героев нет выходных: ответь, и будет {next}.", "Heroes don't take days off: answer and it's {next}."),
        ),
        NEW_THEME: (
            ("Злодей повержен, сегодня появится новый.", "The villain is beaten, and a new one appears today."),
            ("Сегодня открываем новый выпуск комикса.", "Let's open a new issue of the comic today."),
        ),
        REVIEW: (
            ("Вернёмся в прошлое и проверим.", "Let's travel back in time and check."),
            (
                "Старый злодей вернулся, покажи ему, кто тут герой.",
                "An old villain is back, so show them who the hero is.",
            ),
        ),
        ALMOST: (
            ("Финальная битва уже близко.", "The final battle is close."),
            ("Сцена после титров уже скоро.", "The post-credits scene is coming."),
        ),
        MISSED: (
            ("Герои тоже падают. Сегодня реванш.", "Heroes fall too. Today is the rematch."),
            ("Собираем команду и пробуем снова.", "Let's get the team together and try again."),
            ("Злодей сбежал, сегодня поймаем.", "The villain got away, so let's catch them today."),
        ),
    },
}


def tail(topic: str, situation: str, day: int, t: ModuleType, **filled: object) -> str:
    """How the line on ``situation`` ends in the words of ``topic``, in the language of ``t``; the ones there are take
    turns by ``day``."""
    pairs = TAILS[topic][situation]
    return pairs[day % len(pairs)][t is texts_en].format(**filled)
