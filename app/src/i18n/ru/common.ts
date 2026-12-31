import { ruForm } from '../plural';
import type { When } from '../when';

const months = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];

export const common = {
  next: 'Дальше',
  back: 'Назад',
  close: 'Закрыть',
  cancel: 'Отмена',
  done: 'Готово',
  retry: 'Попробовать ещё раз',
  later: 'Не сейчас',
  days: (n: number) => `${n} ${ruForm(n, 'день', 'дня', 'дней')}`,
  questions: (n: number) => `${n} ${ruForm(n, 'вопрос', 'вопроса', 'вопросов')}`,
  words: (n: number) => `${n} ${ruForm(n, 'слово', 'слова', 'слов')}`,
  outOf: (n: number, of: number) => `${n} из ${of}`,
  /** Read aloud where a gap stands in a sentence. */
  blank: 'пропуск',
  show: 'Показать',
  trouble: {
    offline: 'Нет связи с сервером. Проверь интернет и попробуй ещё раз.',
    down: 'Сервер сейчас не отвечает. Твой прогресс на месте, попробуй чуть позже.',
    fault: 'На сервере что-то сломалось. Попробуй ещё раз.',
    slow: 'Слишком много попыток подряд. Подожди немного.',
    old: 'Это уже изменилось. Открой экран ещё раз.',
    /** The app itself, and not the server. */
    broke: 'Что-то сломалось. Твой прогресс на месте, попробуй ещё раз.',
    /** Its store of secrets did not open. */
    phone: 'Телефон не дал прочитать, кто здесь учится. Попробуй ещё раз, а если не поможет, перезагрузи телефон.',
  },
  /** What the phone shows at his time. `channel` is the name of these in Android's settings. */
  reminder: { channel: 'Вопросы дня', title: 'Вопросы на сегодня ждут', body: 'Пара минут, и день засчитан.' },
  rule: { examples: 'Примеры', trap: 'Ловушка' },
  /** When his next day begins. The hour stays on the line of its preposition. */
  at: ({ clock, day, date, month }: When) => (day === 'today' ? `сегодня в\u00a0${clock}` : day === 'tomorrow' ? `завтра в\u00a0${clock}` : `${date}\u00a0${months[month - 1]} в\u00a0${clock}`),
  pace: {
    1: 'Новая тема примерно раз в 3–5 недель',
    3: 'Новая тема примерно раз в 8 дней',
    5: 'Новая тема примерно раз в 4–5 дней',
    10: 'Новая тема примерно раз в 2–3 дня',
  },
  dayPart: { morning: 'Утро', day: 'День', evening: 'Вечер', night: 'Перед сном' },
  otherTime: 'Другое время',
  update: { title: 'Пора обновить приложение', body: 'Эта версия больше не работает с сервером. Обнови её в магазине.', go: 'Обновить' },
  /** Whose the names of the games are, wherever the games can be chosen. */
  games: { title: 'Об играх', body: 'Langcher не связан с создателями этих игр. Названия игр и имена персонажей принадлежат их владельцам.' },
  privacy: 'Политика конфиденциальности',
  privacyFailed: 'Не получилось открыть страницу в браузере.',
};
