import { ruForm } from '../plural';

const of: Record<string, string> = { en: 'английского', es: 'испанского', zh: 'китайского' };

export const start = {
  /** The other language of the app, named in itself. */
  otherUi: 'English',
  welcome: {
    /** Its last word stands in the gap. */
    tagline: 'Ни дня\nбез\n___',
    gap: 'языка',
    finds: 'Находим пробелы, о\u00a0которых ты не знаешь',
    what: 'Несколько коротких вопросов в день, с\u00a0объяснениями.',
    begin: 'Начать',
    haveCode: 'У меня есть код из бота',
    down: 'Сервер сейчас не отвечает. Попробуй чуть позже.',
    /** More people begin in this hour than the server lets in. */
    busy: 'Сейчас слишком много новых учеников сразу. Попробуй чуть позже.',
    /** When the app itself takes no new learners. */
    full: 'Новые ученики пока начинают в Telegram',
    fullHow: 'Начни в боте Langcher, потом возьми у\u00a0него код и продолжай здесь.',
  },
  bot: 'Открыть бота',
  botFailed: 'Не получилось открыть Telegram. Найди в нём бота и отправь ему /app.',
  code: {
    title: 'Введи код из бота',
    field: 'Код из бота',
    form: 'XXXX-XXXX',
    wrong: 'Код не подошёл: в нём опечатка, или он уже использован или устарел. Проверь его или возьми в боте новый.',
    how: 'Кода ещё нет? Открой бота, и он его пришлёт.',
    howByHand: 'Кода ещё нет? Отправь боту Langcher в Telegram команду /app, и он его пришлёт.',
    enter: 'Войти',
  },
  /** Read aloud: how far along the start he is. */
  steps: 'До первых вопросов',
  language: {
    title: 'Какой язык учим?',
    names: { en: 'английский', es: 'испанский', zh: 'китайский', de: 'немецкий', fr: 'французский' } as Record<string, string>,
    soon: 'скоро',
  },
  interests: { title: 'О чём должны быть твои предложения?', note: 'Выбери одну или несколько тем.', games: 'Игры' },
  level: {
    title: (course: string) => `Какой у тебя сейчас уровень ${of[course] ?? 'языка'}?`,
    note: 'От него зависит, с чего начнём.',
    zero: 'Начинаю с нуля',
    know: 'Знаю свой уровень',
    unsure: 'Не знаешь точно?',
    test: (n: number) => `Короткий тест из ${n} ${ruForm(n, 'вопроса', 'вопросов', 'вопросов')} покажет твой уровень.`,
    take: 'Пройти тест',
  },
  test: {
    dontKnow: 'Не знаю',
    reading: 'Показать пиньинь',
    again: 'Отправить ответ ещё раз',
    stop: 'Остановить тест',
    stopAsk: 'Остановить тест?',
    stopSome: 'Уровень определим по ответам, которые уже есть.',
    stopNone: 'Без ответов тест не покажет уровень.',
    goOn: 'Продолжить тест',
    /** And in the gap after it the level. */
    result: 'Тест показал',
  },
};
