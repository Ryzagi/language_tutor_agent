import * as Notifications from 'expo-notifications';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Alert } from 'react-native';

import { api, Trouble } from '@/api';
import type { Home, TestResponse, Word } from '@/api/types';
import ProfileTab from '@/app/(tabs)/profile';
import WordsTab from '@/app/(tabs)/words';
import Review from '@/app/review';
import Setting from '@/app/settings/[what]';
import { getApp, take, takeHome } from '@/state/app';
import { say } from '@/ui';

import { About } from './settings/About';
import { Delete } from './settings/Delete';
import { Interests } from './settings/Interests';
import { Level } from './settings/Level';
import { Questions } from './settings/Questions';

jest.mock('@/api', () => ({
  Trouble: jest.requireActual('@/api/client').Trouble,
  api: { home: jest.fn(), words: jest.fn(), wordsDue: jest.fn(), reviewWord: jest.fn(), settings: jest.fn(), test: jest.fn(), deleteMe: jest.fn(), signOut: jest.fn() },
}));
jest.mock('react-native-safe-area-context', () => jest.requireActual('react-native-safe-area-context/jest/mock').default);
jest.mock('@/ui/Toast', () => ({ say: jest.fn(), hush: jest.fn(), Toasts: () => null }));
jest.mock('expo-router', () => {
  const { useEffect } = jest.requireActual('react');
  return { router: { navigate: jest.fn(), back: jest.fn(), replace: jest.fn(), canGoBack: () => true }, useLocalSearchParams: () => ({ what: 'test' }), useFocusEffect: (run: () => void) => useEffect(run, [run]) };
});

const { router } = jest.requireMock('expo-router');
const server = jest.mocked(api);
const down = new Trouble('down', 503);

const word = (id: number, more: Partial<Word> = {}): Word => ({ id, word: `word${id}`, translation: `перевод${id}`, learned: false, stage: 1, stages: 4, due_day: 5, example: `Sentence ${id}.`, ...more });
/** Riot Games' own words (developer.riotgames.com/policies/general), to be shown as they are. */
const ASKED_BY_RIOT =
  "Langcher isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.";
const interests = [
  { id: 'travel', label: 'Поездки', game: false },
  { id: 'lol', label: 'League of Legends', game: true },
];
const home = {
  step: 'done',
  start: null,
  me: { guest: false, ui: 'ru', explain: 'ru', course: 'en', course_name: 'английский', level: 'A2', interests: ['travel'], interests_offered: interests, questions: 3, questions_next: null, time: '19:00', zone: 'Europe/Moscow', sound: true, paused: false, levels: [] },
  today: { day: 5, done: 1, total: 3, next_at: '2030-01-02T19:00:00+03:00', streak: 11, record: 15, freezes: 2, answered: 1, finished: false },
  learning: [],
  words_due: 2,
  cards: [],
  min_version: '0.0.0',
} as unknown as Home;
const me = home.me!;
const today = home.today!;

beforeEach(async () => {
  jest.clearAllMocks();
  Object.values(server).forEach((request) => (request as jest.Mock).mockReset());
  await act(() => takeHome(structuredClone(home)));
});

describe('words', () => {
  it('hides the translation of a due word until it is touched', async () => {
    server.words.mockResolvedValue({ total: 2, due: 1, pages: 1, words: [word(1), word(2, { due_day: 9 })] });
    await render(<WordsTab />);
    expect(await screen.findByText('1 слово пора повторить')).toBeOnTheScreen();
    expect(screen.queryByText('перевод1')).toBeNull();
    expect(screen.getByText('перевод2')).toBeOnTheScreen();
    await fireEvent.press(screen.getByText('word1'));
    expect(screen.getByText('перевод1')).toBeOnTheScreen();
    expect(screen.getByText('Sentence 1.')).toBeOnTheScreen();
  });

  it('loads the next page once, and shows a word that comes twice one time', async () => {
    server.words.mockResolvedValueOnce({ total: 3, due: 0, pages: 2, words: [word(3), word(2)] }).mockResolvedValueOnce({ total: 3, due: 0, pages: 2, words: [word(2), word(1)] });
    await render(<WordsTab />);
    const list = (await screen.findByText('word3')).parent!;
    await fireEvent(list, 'endReached');
    expect(await screen.findByText('word1')).toBeOnTheScreen();
    await fireEvent(list, 'endReached');
    expect(server.words.mock.calls).toEqual([[0], [1]]);
    expect(screen.getAllByText('word2')).toHaveLength(1);
  });

  it('goes on with the next page when he reached the end while the first was asked for again', async () => {
    const first = { total: 3, due: 0, pages: 2, words: [word(3), word(2)] };
    let come = (_: unknown) => {};
    server.words.mockResolvedValueOnce(first).mockReturnValueOnce(new Promise((go) => (come = go as typeof come))).mockResolvedValueOnce({ ...first, words: [word(1)] });
    await render(<WordsTab />);
    const list = (await screen.findByText('word3')).parent!;
    // He has reviewed some, so the list is asked for again.
    await act(async () => take({ words_due: 1 }));
    expect(server.words.mock.calls).toEqual([[0], [0]]);
    await fireEvent(list, 'endReached');
    await act(async () => come(first));
    expect(await screen.findByText('word1')).toBeOnTheScreen();
    expect(server.words.mock.calls).toEqual([[0], [0], [1]]);
  });
});

describe('review', () => {
  // Every look at the clock is a second later than the last, so that no tap here counts as half of a double one.
  let now = Date.now();
  let blink = 1000;
  beforeEach(() => {
    blink = 1000;
    jest.spyOn(Date, 'now').mockImplementation(() => (now += blink));
  });
  afterEach(() => jest.mocked(Date.now).mockRestore());

  const answer = async (label: string) => {
    await fireEvent.press(screen.getAllByText('Показать перевод')[0]!);
    await fireEvent.press(screen.getByText(label));
  };

  it('sends what he said of each word and keeps the number of the home right', async () => {
    server.wordsDue.mockResolvedValue({ words: [word(1), word(2)] });
    server.reviewWord.mockResolvedValueOnce({ due: 1 }).mockResolvedValueOnce({ due: 0 });
    await render(<Review />);
    expect(await screen.findByText('word1')).toBeOnTheScreen();
    expect(screen.queryByText('перевод1')).toBeNull();
    await answer('Знаю');
    expect(screen.getByText('word2')).toBeOnTheScreen();
    await answer('Ещё нет');
    expect(await screen.findByText('Знаешь 1 из 2')).toBeOnTheScreen();
    expect(server.reviewWord.mock.calls).toEqual([[1, 5, true], [2, 5, false]]);
    expect(getApp().home!.words_due).toBe(0);
  });

  it('takes the second tap of a double one for nothing', async () => {
    server.wordsDue.mockResolvedValue({ words: [word(1)] });
    await render(<Review />);
    await screen.findByText('word1');
    blink = 0;
    await fireEvent.press(screen.getAllByText('Показать перевод')[0]!);
    expect(screen.queryByText('перевод1')).toBeNull();
    blink = 1000;
    await fireEvent.press(screen.getAllByText('Показать перевод')[0]!);
    blink = 0;
    await fireEvent.press(screen.getByText('Знаю'));
    expect(server.reviewWord).not.toHaveBeenCalled();
    expect(screen.getByText('перевод1')).toBeOnTheScreen();
  });

  it('keeps an answer that did not get through, says so, and sends it again', async () => {
    server.wordsDue.mockResolvedValue({ words: [word(1), word(2)] });
    server.reviewWord.mockRejectedValueOnce(down).mockRejectedValueOnce(down).mockResolvedValue({ due: 0 });
    await render(<Review />);
    await screen.findByText('word1');
    await answer('Знаю');
    await answer('Ещё нет');
    await fireEvent.press(await screen.findByText('Отправить ещё раз'));
    expect(jest.mocked(say).mock.calls).toEqual([['Ответ пока не сохранился. Отправлю его чуть позже.']]);
    expect(await screen.findByText('Знаешь 1 из 2')).toBeOnTheScreen();
    expect(server.reviewWord.mock.calls.map(([id]) => id)).toEqual([1, 1, 1, 2]);
  });

  it('tells him which answers are lost when he leaves before they are sent', async () => {
    server.wordsDue.mockResolvedValue({ words: [word(1), word(2)] });
    server.reviewWord.mockRejectedValue(down);
    await render(<Review />);
    await screen.findByText('word1');
    await answer('Знаю');
    await screen.unmount();
    expect(say).toHaveBeenLastCalledWith('Не сохранились ответы: 1. Эти слова останутся в повторении.');
  });
});

describe('settings', () => {
  it('shows a choice at once, and the old one again when it could not be saved', async () => {
    let refuse = (_: unknown) => {};
    server.settings.mockReturnValue(new Promise((_, no) => (refuse = no)));
    await render(<Questions />);
    const five = () => screen.getByRole('radio', { name: /^5 вопросов/ });
    await fireEvent.press(five());
    expect(five()).toBeChecked();
    await act(async () => refuse(down));
    expect(five()).not.toBeChecked();
    expect(say).toHaveBeenCalledTimes(1);
  });

  it('sends a second choice after the first one, not beside it', async () => {
    let first = (_: unknown) => {};
    server.settings.mockReturnValueOnce(new Promise((yes) => (first = yes as typeof first))).mockResolvedValueOnce({ me: { ...me, questions_next: 10 }, today, toast: 'Готово' });
    await render(<Questions />);
    await fireEvent.press(screen.getByText('5 вопросов'));
    await fireEvent.press(screen.getByText('10 вопросов'));
    expect(server.settings).toHaveBeenCalledTimes(1);
    await act(async () => first({ me: { ...me, questions_next: 5 }, today, toast: 'Рано' }));
    await waitFor(() => expect(server.settings).toHaveBeenLastCalledWith({ questions: 10 }));
    expect(screen.getByText(/^Сейчас 3 вопроса в день. Станет 10/)).toBeOnTheScreen();
  });

  it('never saves an empty list of topics, and keeps what he picked after a failure', async () => {
    server.settings.mockRejectedValue(down);
    await render(<Interests />);
    await fireEvent.press(screen.getByText('Поездки'));
    expect(screen.getByText('Оставь хотя бы одну тему.')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Сохранить темы' })).toBeDisabled();
    await fireEvent.press(screen.getByText('League of Legends'));
    await fireEvent.press(screen.getByText('Сохранить темы'));
    expect(server.settings).toHaveBeenCalledWith({ interests: ['lol'] });
    expect(router.back).not.toHaveBeenCalled();
    expect(screen.getByRole('checkbox', { name: /League/ })).toBeChecked();
  });

  it.each([
    ['his topics', Interests],
    ['the words about the app', About],
  ])('says whose the names of the games are among %s, while the games go by their names', async (_, Screen) => {
    await render(<Screen />);
    expect(screen.getByText(`Langcher не связан с создателями этих игр. Названия игр и имена персонажей принадлежат их владельцам. ${ASKED_BY_RIOT}`)).toBeOnTheScreen();
    expect(screen.getByText('League of Legends')).toBeOnTheScreen();
    await act(() => take({ me: { ...me, interests_offered: [interests[0]!, { id: 'games', label: 'Онлайн-игры', game: false }] } }));
    expect(screen.queryByText(/Riot Games/)).toBeNull();
    expect(screen.queryByRole('header', { name: /^(Игры|Об играх)$/ })).toBeNull();
  });

  it('goes back once the topics are saved, but not when he has gone back himself', async () => {
    let saved = (_: unknown) => {};
    server.settings.mockReturnValue(new Promise((yes) => (saved = yes as typeof saved)));
    await render(<Interests />);
    await fireEvent.press(screen.getByText('League of Legends'));
    await fireEvent.press(screen.getByText('Сохранить темы'));
    await screen.unmount();
    await act(async () => saved({ me, today, toast: null }));
    expect(router.back).not.toHaveBeenCalled();
  });

  it('opens the level test again, or tells from what day it is open', async () => {
    const button = { name: 'Пройти тест уровня заново' };
    server.test.mockResolvedValueOnce({ test: { run: 7 }, result: null } as TestResponse);
    await render(<Level />);
    await fireEvent.press(screen.getByRole('button', button));
    expect(router.navigate).toHaveBeenCalledWith('/settings/test');
    server.test.mockRejectedValueOnce(new Trouble('old', 409, 'Следующая попытка откроется 30 марта.'));
    await fireEvent.press(screen.getByRole('button', button));
    expect(await screen.findByText(/30 марта/)).toBeOnTheScreen();
    expect(screen.queryByRole('button', button)).toBeNull();
    expect(router.navigate).toHaveBeenCalledTimes(1);
  });

  it('asks for his day anew however he leaves the level test: he may have another level now', async () => {
    server.test.mockResolvedValue({ test: null, result: { level: 'B1', text: 'Готово.' } });
    server.home.mockResolvedValue({ ...home, me: { ...me, level: 'B1' } });
    const { unmount } = await render(<Setting />);
    expect(await screen.findByText('Готово.')).toBeOnTheScreen();
    expect(server.home).not.toHaveBeenCalled();
    await act(async () => unmount());
    expect(getApp().home?.me?.level).toBe('B1');
  });

  it('stays signed in when the data could not be deleted', async () => {
    server.deleteMe.mockRejectedValue(down);
    await render(<Delete />);
    await fireEvent.press(screen.getByText('Удалить всё'));
    await waitFor(() => expect(say).toHaveBeenCalledTimes(1));
    expect(getApp().phase).toBe('in');
    expect(screen.getByRole('button', { name: 'Удалить всё' })).toBeEnabled();
  });
});

describe('profile', () => {
  it('asks before he signs out, and offers it to no guest', async () => {
    const ask = jest.spyOn(Alert, 'alert').mockImplementation(() => undefined);
    await render(<ProfileTab />);
    await fireEvent.press(screen.getByText('Выйти'));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(server.signOut).not.toHaveBeenCalled();
    await act(() => takeHome({ ...home, me: { ...me, guest: true } }));
    expect(screen.queryByText('Выйти')).toBeNull();
  });

  it('tells what a freeze is, also on the day after his streak has ended', async () => {
    await act(() => takeHome({ ...home, today: { ...today, streak: 0 } }));
    await render(<ProfileTab />);
    await fireEvent.press(screen.getByRole('button', { name: '0 дней подряд, 15 рекорд, 2 заморозки' }));
    expect(await screen.findByText(/заморозка сохранит серию сама/)).toBeOnTheScreen();
  });

  it('sets the reminders anew when they are turned off and on, and shows them off when the phone forbids them', async () => {
    const leave = jest.mocked(Notifications.getPermissionsAsync);
    leave.mockResolvedValue({ granted: true, canAskAgain: true } as Awaited<ReturnType<typeof Notifications.getPermissionsAsync>>);
    await render(<ProfileTab />);
    const reminders = () => screen.getByRole('switch', { name: 'Напоминания' });
    for (const on of [true, false, true]) {
      jest.mocked(Notifications.scheduleNotificationAsync).mockClear();
      await fireEvent.press(reminders());
      await waitFor(() => expect(Notifications.scheduleNotificationAsync).toHaveBeenCalledTimes(on ? 7 : 0));
    }
    expect(reminders()).toBeChecked();
    leave.mockResolvedValue({ granted: false, canAskAgain: false } as Awaited<ReturnType<typeof Notifications.getPermissionsAsync>>);
    await screen.unmount();
    await render(<ProfileTab />);
    await waitFor(() => expect(reminders()).not.toBeChecked());
  });

  it('shows a break while it lasts and ends it', async () => {
    await act(() => takeHome({ ...home, me: { ...me, paused: true } }));
    server.settings.mockResolvedValue({ me, today, toast: null });
    await render(<ProfileTab />);
    expect(screen.getByText('Сейчас пауза')).toBeOnTheScreen();
    await fireEvent.press(screen.getAllByText('Снять с паузы')[0]!);
    expect(server.settings).toHaveBeenCalledWith({ paused: false });
    expect(screen.queryByText('Сейчас пауза')).toBeNull();
  });
});
