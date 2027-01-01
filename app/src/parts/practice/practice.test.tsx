import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { useAudioPlayerStatus } from 'expo-audio';
import { router } from 'expo-router';

import { api, Trouble } from '@/api';
import type { ActResponse, Answered, Home, NextResponse, Question } from '@/api/types';
import Practice from '@/app/practice';
import { getApp, read, take, takeHome } from '@/state/app';
import { Toasts } from '@/ui';

let mockParams: { more?: string; then?: string } = {};
jest.mock('expo-router', () => ({ router: { back: jest.fn(), replace: jest.fn(), push: jest.fn() }, useLocalSearchParams: () => mockParams }));
jest.mock('@/api', () => {
  const real = jest.requireActual<typeof import('@/api')>('@/api');
  return { ...real, api: Object.fromEntries(Object.keys(real.api).map((name) => [name, jest.fn()])) };
});
const server = jest.mocked(api);

const today = { day: 3, total: 3, done: 0, finished: false, extras: 0, more: false, answered: 0, right: 0, line: null, next_at: '2027-01-02T19:00:00+03:00', streak: 2, record: 4, freezes: 0, settings_due: false, hard: null, easy: null };
const home = { step: 'done', start: null, today, learning: [{ id: 't', title: 'To be', counter: 4, top: 15 }], words_due: 0, cards: [], min_version: '0.0.0', me: { ui: 'ru', course: 'en' } } as unknown as Home;
const question = (serial: number, patch: Partial<Question> = {}): Question => ({
  serial, purpose: 'main', kind: 'fill_gap', lang: 'en', sentence: 'Where ___ you from?', cue: null, reading: null, reading_open: false, translation: null,
  options: ['is', 'are', 'am'].map((text) => ({ text, reading: null })), tiles: [], fewest: 0, spare: false, sound: null, repeated: false, rule: true, card: null, run: null, note: null, ...patch,
});
const next = (q: Question | null, patch: Partial<NextResponse> = {}): NextResponse => ({ question: q, today, cards: [], toast: null, ...patch });
const answered = (serial: number, patch: Partial<Answered> = {}): Answered => ({
  serial, again: false, outcome: 'right', full: { before: 'Where ', filled: 'are', after: ' you from?' }, full_reading: null, also: null, why: 'You — всегда are.', mine: null, others: [{ text: 'is', reading: null, why: 'Is — для he.' }],
  gloss: null, meaning: null, theme: { id: 't', title: 'To be', term: null }, counter: { before: 4, after: 5, top: 15, days_left: null }, heard_miss: false, sound: null, run: null, today: { ...today, done: 1, answered: 1, right: 1 }, cards: [], extras: false, ...patch,
});
const settle = () => act(async () => undefined);
const learned = { text: 'Тема <b>To be</b> выучена.', buttons: [] };

// Every look at the clock is a second later than the last, so that no tap here counts as half of a double one.
let now = Date.now();
let blink = 1000;

beforeEach(() => {
  jest.clearAllMocks();
  Object.values(server).forEach((request) => (request as jest.Mock).mockReset());
  blink = 1000;
  jest.spyOn(Date, 'now').mockImplementation(() => (now += blink));
  mockParams = {};
  takeHome(home);
  read(getApp().told);
  server.home.mockResolvedValue(home);
});
afterEach(() => jest.mocked(Date.now).mockRestore());

it('goes from a question through its explanation to the next one', async () => {
  server.next.mockResolvedValueOnce(next(question(1))).mockResolvedValueOnce(next(question(2, { sentence: 'We ___ late.' })));
  server.answer.mockResolvedValueOnce(answered(1));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  expect(server.answer).toHaveBeenCalledWith(1, { option: 1 });
  expect(await screen.findByText('Верно, так держать')).toBeOnTheScreen();
  expect(screen.getByLabelText('Where are you from?')).toBeOnTheScreen();
  expect(getApp().home?.learning[0]?.counter).toBe(5);
  await fireEvent.press(screen.getByText('Дальше'));
  expect(await screen.findByLabelText('We пропуск late.')).toBeOnTheScreen();
  // It was fetched while he was reading, and only once.
  expect(server.next).toHaveBeenCalledTimes(2);
});

it('keeps the pinyin of the answers to itself until he asks for it', async () => {
  const chinese = { lang: 'zh' as const, kind: 'pick_reply' as const, sentence: '你好吗？', reading: 'Nǐ hǎo ma?', options: [{ text: '我很好。', reading: 'Wǒ hěn hǎo.' }, { text: '他很好。', reading: 'Tā hěn hǎo.' }] };
  server.next.mockResolvedValueOnce(next(question(1, chinese)));
  await render(<Practice />);
  await screen.findByText('我很好。');
  expect(screen.queryByText(/hěn/)).toBeNull();
  expect(screen.queryByText(/ma\?/)).toBeNull();
  await fireEvent.press(screen.getByText('Показать пиньинь'));
  expect(screen.getByText('Wǒ hěn hǎo.')).toBeOnTheScreen();
  expect(screen.getByText('Nǐ hǎo ma?')).toBeOnTheScreen();
  expect(screen.queryByText('Показать пиньинь')).toBeNull();
});

it('gives an answer back when it did not get through', async () => {
  server.next.mockResolvedValue(next(question(1)));
  server.answer.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValueOnce(answered(1));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await settle();
  expect(screen.queryByText('Дальше')).toBeNull();
  await fireEvent.press(screen.getByText('are'));
  expect(await screen.findByText('Дальше')).toBeOnTheScreen();
});

it.each([
  ['answered elsewhere', new Trouble('old', 409)],
  ['whose day has passed, or that is not to be shown any more', new Trouble('expired', 410)],
])('takes whatever is open now in place of a question %s', async (_, refused) => {
  server.next.mockResolvedValueOnce(next(question(1))).mockResolvedValueOnce(next(question(7, { sentence: 'They ___ here.' })));
  server.answer.mockRejectedValueOnce(refused);
  await render(<><Practice /><Toasts /></>);
  await fireEvent.press(await screen.findByText('Не знаю'));
  expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
  expect(screen.getByText('Время этого вопроса уже прошло. Вот новый.')).toBeOnTheScreen();
});

it('ends the day once the last answer is read', async () => {
  const over = { ...today, done: 3, finished: true, answered: 3, right: 2, streak: 3 };
  server.next.mockResolvedValueOnce(next(question(3)));
  server.answer.mockResolvedValueOnce(answered(3, { today: over, cards: [{ text: 'Тема <b>To be</b> выучена.', buttons: [] }] }));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  expect(screen.getByText(/Тема/)).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Дальше'));
  expect(screen.getByText('На сегодня всё')).toBeOnTheScreen();
  expect(screen.getByText('Верных ответов: 2 из 3')).toBeOnTheScreen();
  expect(server.next).toHaveBeenCalledTimes(1);
});

it('asks for the settings after the first questions', async () => {
  server.next.mockResolvedValueOnce(next(null, { today: { ...today, finished: true, settings_due: true } }));
  await render(<Practice />);
  await settle();
  expect(router.replace).toHaveBeenCalledWith('/ready');
});

it('tells the news before the settings that follow the first questions', async () => {
  server.next.mockResolvedValueOnce(next(null, { cards: [{ text: 'Тема выучена.', buttons: [] }], today: { ...today, finished: true, settings_due: true } }));
  await render(<Practice />);
  expect(await screen.findByText('Тема выучена.')).toBeOnTheScreen();
  expect(router.replace).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText('Дальше'));
  expect(router.replace).toHaveBeenCalledWith('/ready');
});

it('shows what a tap on a card told him before the question it opened', async () => {
  const offer = { text: 'Сдать тему сразу?', buttons: [{ label: 'Сдать тему', act: 'to:x:1', main: true }] };
  server.next.mockResolvedValueOnce(next(null, { cards: [offer] }));
  server.act.mockResolvedValueOnce({ toast: null, cards: [{ text: 'Пять вопросов подряд.', buttons: [] }], question: question(9), test: null, me: home.me!, today });
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('Сдать тему'));
  expect(await screen.findByText('Пять вопросов подряд.')).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Дальше'));
  expect(screen.getByLabelText('Where пропуск you from?')).toBeOnTheScreen();
});

it('lets him answer the test that a card after his answer has opened', async () => {
  const offer = { text: 'Можно сдать тему сразу.', buttons: [{ label: 'Сдать тему', act: 'to:t:1', main: true }] };
  server.next.mockResolvedValue(next(question(1)));
  server.answer.mockResolvedValue(answered(1, { cards: [offer] }));
  server.act.mockResolvedValueOnce({ toast: null, cards: [], question: question(2, { sentence: 'They ___ late.', purpose: 'test_out', run: { n: 1, of: 5 } }), test: null, me: home.me!, today });
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  await fireEvent.press(await screen.findByText('Сдать тему'));
  expect(await screen.findByLabelText('They пропуск late.')).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('is'));
  expect(server.answer.mock.calls).toEqual([[1, { option: 1 }], [2, { option: 0 }]]);
});

it('takes the second tap of a double one for nothing', async () => {
  const offer = { text: 'Можно сдать тему сразу.', buttons: [{ label: 'Сдать тему', act: 'yes', main: true }, { label: 'Не сейчас', act: 'no', main: false }] };
  server.next.mockResolvedValue(next(question(1)));
  server.answer.mockResolvedValue(answered(1, { cards: [offer] }));
  blink = 0;
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('Не знаю'));
  expect(server.answer).not.toHaveBeenCalled();
  now += 1000;
  await fireEvent.press(screen.getByText('are'));
  now += 1000;
  await fireEvent.press(await screen.findByText('Дальше'));
  await fireEvent.press(screen.getByText('Не сейчас'));
  expect(server.act).not.toHaveBeenCalled();
  expect(screen.getByText('Можно сдать тему сразу.')).toBeOnTheScreen();
});

it('keeps news he has not read when he leaves, or puts the rest off', async () => {
  server.next.mockResolvedValue(next(question(1)));
  server.answer.mockResolvedValue(answered(1, { cards: [learned], extras: true }));
  const { unmount } = await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await screen.findByText('Дальше');
  await unmount();
  await settle();
  expect(getApp().told).toEqual([learned]);
  read([learned]);

  server.later.mockResolvedValue(next(question(2, { sentence: 'We ___ late.' })));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Позже сегодня'));
  expect(await screen.findByText(/выучена/)).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Дальше'));
  expect(await screen.findByLabelText('We пропуск late.')).toBeOnTheScreen();
  await screen.unmount();
  await settle();
  // It has been read, and does not come a second time.
  expect(getApp().told).toEqual([]);
});

it('keeps for the first screen what comes after he has left', async () => {
  const come: ((a: Answered) => void)[] = [];
  server.next.mockResolvedValueOnce(next(question(1))).mockResolvedValue(next(question(2), { cards: [learned] }));
  server.answer.mockImplementation(() => new Promise((go) => come.push(go)));
  // First he goes before his answer is there, then with the next question fetched and not yet shown.
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await screen.unmount();
  const news = { text: 'Дыра найдена.', buttons: [] };
  await act(async () => come[0]!(answered(1, { cards: [news] })));
  expect(getApp().told).toEqual([news]);
  server.next.mockResolvedValueOnce(next(question(1)));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await act(async () => come[1]!(answered(1)));
  await screen.unmount();
  expect(getApp().told).toEqual([news, learned]);
});

it('takes one answer to a card while what it brings is on its way', async () => {
  const offer = { text: 'Можно сдать тему сразу.', buttons: [{ label: 'Сдать тему', act: 'yes', main: true }, { label: 'Не сейчас', act: 'no', main: false }] };
  server.next.mockResolvedValueOnce(next(question(1))).mockReturnValue(new Promise(() => undefined));
  server.answer.mockResolvedValue(answered(1, { cards: [offer] }));
  server.act.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValue({ toast: null, cards: [], question: null, test: null, me: home.me!, today });
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  await fireEvent.press(screen.getByText('Не сейчас'));
  await settle();
  // It did not get through, so he may think again.
  await fireEvent.press(screen.getByText('Не сейчас'));
  await settle();
  await fireEvent.press(screen.getByText('Сдать тему'));
  expect(server.act.mock.calls).toEqual([['no'], ['no']]);
});

it('offers to put questions off only while others would come before them', async () => {
  const over = { ...today, done: 3, finished: true, extras: 1 };
  server.next.mockResolvedValue(next(question(1, { purpose: 'extra' }), { today: over }));
  server.answer.mockResolvedValue(answered(1, { today: over, extras: true }));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  expect(await screen.findByText('Дальше вопросы по этой ошибке.')).toBeOnTheScreen();
  expect(screen.queryByText('Позже сегодня')).toBeNull();
});

describe('a sentence to build by ear', () => {
  const heard = question(1, { kind: 'build', sentence: '', sound: 'https://x/1.oga', options: [], tiles: ['I', 'am', 'here'], fewest: 2 });

  it('takes no answer while his wish not to listen is on its way, nor the other way round', async () => {
    let come!: (r: NextResponse) => void;
    server.next.mockResolvedValue(next(heard));
    server.cannotListen.mockReturnValue(new Promise((go) => (come = go)));
    server.answer.mockReturnValue(new Promise(() => undefined));
    await render(<Practice />);
    await fireEvent.press(await screen.findByText('Не могу слушать'));
    await fireEvent.press(screen.getByText('Не знаю'));
    expect(server.answer).not.toHaveBeenCalled();
    await act(async () => come(next(heard)));
    await fireEvent.press(screen.getByText('Не знаю'));
    await fireEvent.press(screen.getByText('Не могу слушать'));
    expect([server.answer.mock.calls.length, server.cannotListen.mock.calls.length]).toEqual([1, 1]);
  });

  it('goes on to whatever is open when it was closed meanwhile', async () => {
    server.next.mockResolvedValueOnce(next(heard)).mockResolvedValueOnce(next(question(7, { sentence: 'They ___ here.' })));
    server.cannotListen.mockRejectedValue(new Trouble('old', 409));
    await render(<Practice />);
    await fireEvent.press(await screen.findByText('Не могу слушать'));
    expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
  });
});

it('does not show a question that was fetched on an earlier day', async () => {
  const later = { ...today, day: 5 };
  server.next.mockResolvedValueOnce(next(question(1))).mockResolvedValueOnce(next(question(2, { sentence: 'Old ___ one.' }))).mockResolvedValueOnce(next(question(3, { sentence: 'New ___ one.' }), { today: later }));
  server.answer.mockResolvedValue(answered(1));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await screen.findByText('Дальше');
  await act(async () => takeHome({ ...home, today: later }));
  await fireEvent.press(screen.getByText('Дальше'));
  expect(await screen.findByLabelText('New пропуск one.')).toBeOnTheScreen();
});

it('says that his first day is done only of the first one', async () => {
  const over = { ...today, done: 3, finished: true, streak: 1 };
  server.next.mockResolvedValueOnce(next(null, { today: { ...over, record: 1 } }));
  await render(<Practice />);
  expect(await screen.findByText('Первый день засчитан')).toBeOnTheScreen();
  await act(async () => take({ today: { ...over, record: 9 } }));
  expect(screen.getByText('🥵 1 день подряд')).toBeOnTheScreen();
});

it('builds a sentence from its words and gives their places', async () => {
  const build = question(4, { kind: 'build', sentence: 'Как сказать: «Он опаздывает»?', cue: { lead: 'Как сказать', say: 'Он опаздывает' }, options: [], tiles: ['late', 'he', 'is'], fewest: 3 });
  server.next.mockResolvedValue(next(build));
  server.answer.mockResolvedValueOnce(answered(4, { full: { before: 'He is late.', filled: null, after: '' } }));
  await render(<Practice />);
  expect(await screen.findByText('Собери предложение')).toBeOnTheScreen();
  for (const word of ['he', 'late']) await fireEvent.press(screen.getByRole('button', { name: word }));
  expect(screen.getByRole('button', { name: 'Проверить' })).toBeDisabled();
  await fireEvent.press(screen.getByRole('button', { name: 'late' }));
  await fireEvent.press(screen.getByRole('button', { name: 'is' }));
  await fireEvent.press(screen.getByRole('button', { name: 'late' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Проверить' }));
  expect(server.answer).toHaveBeenCalledWith(4, { built: [1, 2, 0] });
});

it('keeps the text of a question to listen to until he asks for it', async () => {
  server.next.mockResolvedValue(next(question(5, { kind: 'pick_reply', sentence: 'How are you?', sound: 'https://x/1.oga' })));
  await render(<Practice />);
  const show = await screen.findByText('Показать текст');
  expect(screen.queryByLabelText('How are you?')).toBeNull();
  await fireEvent.press(show);
  expect(screen.getByLabelText('How are you?')).toBeOnTheScreen();
});

it('gives a question to read when its recording does not load, and its rule only once', async () => {
  const played = jest.mocked(useAudioPlayerStatus);
  const works = played.getMockImplementation()!;
  played.mockImplementation((player) => ({ ...works(player), isLoaded: false, error: '404' }));
  const card = { theme: 't', title: 'To be', summary: 'Глагол to be.', forms: [], inline: false, examples: [], trap: null };
  const heard = question(5, { kind: 'pick_reply', sentence: 'How are you?', sound: 'https://x/1.oga', card });
  server.next.mockResolvedValue(next(heard));
  server.cannotListen.mockResolvedValueOnce(next({ ...heard, sound: null }));
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('К вопросу'));
  expect(await screen.findByText('Запись не загрузилась.')).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Показать текст'));
  expect(await screen.findByLabelText('How are you?')).toBeOnTheScreen();
  expect(server.cannotListen).toHaveBeenCalledWith(5);
  expect(screen.queryByText('Новая тема')).toBeNull();
  played.mockImplementation(works);
});

it('does not keep the end of a day open into the next one', async () => {
  const over = { ...today, done: 3, finished: true };
  server.next.mockResolvedValueOnce(next(null, { today: over }));
  await render(<Practice />);
  expect(await screen.findByText('На сегодня всё')).toBeOnTheScreen();
  expect(router.back).not.toHaveBeenCalled();
  await act(async () => takeHome({ ...home, today: { ...today, day: 4 } }));
  expect(router.back).toHaveBeenCalledTimes(1);
});

it('goes on with the new questions when a card of yesterday is read today', async () => {
  const over = { ...today, done: 3, finished: true };
  server.next.mockResolvedValueOnce(next(question(3))).mockResolvedValueOnce(next(question(9, { sentence: 'They ___ here.' }), { today: { ...today, day: 4 } }));
  server.answer.mockResolvedValueOnce(answered(3, { today: over, cards: [{ text: 'Тема <b>To be</b> выучена.', buttons: [{ label: 'Убрать', act: 'x', main: true }] }] }));
  server.act.mockResolvedValueOnce({ toast: null, cards: [], question: null, test: null, today: { ...today, day: 4 }, me: home.me } as unknown as ActResponse);
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  await fireEvent.press(await screen.findByText('Убрать'));
  expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
});

it('begins the short test he asked for once the open question is answered', async () => {
  mockParams = { then: 't:x:1' };
  const tested = question(5, { purpose: 'test_out', sentence: 'They ___ here.', run: { n: 1, of: 5 } });
  server.next.mockResolvedValueOnce(next(question(4)));
  server.answer.mockResolvedValueOnce(answered(4)).mockResolvedValueOnce(answered(5, { run: { n: 1, of: 5, over: false } }));
  server.act.mockResolvedValueOnce({ ...next(tested), test: null, me: home.me } as ActResponse);
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await screen.findByText('Дальше');
  // A question fetched ahead would be open, and the test would have to wait for that one too.
  expect(server.next).toHaveBeenCalledTimes(1);
  await fireEvent.press(screen.getByText('Дальше'));
  expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
  expect(server.act).toHaveBeenCalledWith('t:x:1');
  server.next.mockResolvedValueOnce(next(question(6, { purpose: 'test_out', run: { n: 2, of: 5 } })));
  await fireEvent.press(screen.getByText('are'));
  await screen.findByText('Дальше');
  expect(server.next).toHaveBeenCalledTimes(2);
  expect(server.act).toHaveBeenCalledTimes(1);
});

it('begins it after the last answer of the day too', async () => {
  mockParams = { then: 't:x:1' };
  const over = { ...today, done: 3, finished: true, settings_due: true };
  server.next.mockResolvedValueOnce(next(question(3)));
  server.answer.mockResolvedValueOnce(answered(3, { today: over, cards: [learned] }));
  server.act.mockResolvedValueOnce({ ...next(question(5, { purpose: 'test_out', sentence: 'They ___ here.', run: { n: 1, of: 5 } }), { today: over }), test: null, me: home.me } as ActResponse);
  await render(<Practice />);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  expect(screen.getByText(/выучена/)).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Дальше'));
  expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
  expect(router.replace).not.toHaveBeenCalled();
});

it('goes on with the day when the test he asked for is no longer to be had', async () => {
  mockParams = { then: 't:x:1' };
  server.next.mockResolvedValueOnce(next(question(4))).mockResolvedValueOnce(next(question(5, { sentence: 'They ___ here.' })));
  server.answer.mockResolvedValueOnce(answered(4));
  server.act.mockResolvedValueOnce({ ...next(null), toast: 'Эта кнопка уже старая.', test: null, me: home.me } as ActResponse);
  await render(<><Practice /><Toasts /></>);
  await fireEvent.press(await screen.findByText('are'));
  await fireEvent.press(await screen.findByText('Дальше'));
  expect(await screen.findByLabelText('They пропуск here.')).toBeOnTheScreen();
  expect(screen.getByText('Эта кнопка уже старая.')).toBeOnTheScreen();
});

it('asks for one more question outside the day', async () => {
  mockParams = { more: '1' };
  server.more.mockResolvedValueOnce(next(null, { toast: 'Больше вопросов нет.', today: { ...today, finished: true } }));
  await render(<Practice />);
  expect(await screen.findByText('Больше вопросов нет.')).toBeOnTheScreen();
  expect(server.next).not.toHaveBeenCalled();
});
