import { act, fireEvent, screen } from '@testing-library/react-native';
import { router } from 'expo-router';
import { renderRouter } from 'expo-router/testing-library';
import * as SecureStore from 'expo-secure-store';

import type { Home } from '@/api/types';
import { getApp, takeHome } from '@/state/app';

/** The whole app with its router and its client; only the server is pretended, and the splash. */
const mockHide = jest.fn();
jest.mock('expo-splash-screen', () => ({
  hide: () => mockHide(),
  hideAsync: async () => mockHide(),
  preventAutoHideAsync: async () => true,
  setOptions: () => undefined,
  _internal_maybeHideAsync: () => undefined,
  _internal_preventAutoHideAsync: async () => true,
}));

const today = { day: 3, total: 3, done: 0, finished: false, extras: 0, more: false, answered: 0, right: 0, line: null, next_at: '2027-01-02T19:00:00+03:00', streak: 2, record: 4, freezes: 0, settings_due: false, hard: null, easy: null };
const me = { guest: true, ui: 'ru', explain: 'ru', course: 'en', course_name: 'английский', level: 'A2', interests: ['travel'], interests_offered: [{ id: 'travel', label: 'Поездки', game: false }], questions: 3, questions_next: null, time: '19:00', zone: 'Europe/Moscow', sound: true, paused: false, levels: [] };
const home = { step: 'done', start: null, today, me, learning: [], words_due: 0, cards: [], min_version: '0.0.0' };

type Reply = { status: number; body?: unknown };
/** What the server says to a request; one that throws is lost on the way. */
let reply: (request: string, stop: AbortSignal) => Reply | Promise<Reply>;
const day = (request: string): Reply => (request.includes('/v1/home') ? { status: 200, body: home } : { status: 200, body: { open: true, bot: null, min_version: '0.0.0' } });

const pass = async (seconds: number) => {
  for (let i = 0; i < seconds * 10; i++) await act(async () => void (await jest.advanceTimersByTimeAsync(100)));
};
const start = async (address: string, seconds = 1) => {
  const shown = await renderRouter('./src/app', { initialUrl: address });
  await pass(seconds);
  return () => shown.getPathname();
};

beforeEach(async () => {
  mockHide.mockClear();
  reply = day;
  globalThis.fetch = (async (url: string, { method, signal }: RequestInit) => {
    const { status, body } = await reply(`${method} ${url.replace(/^https?:\/\/[^/]+/, '')}`, signal!);
    return { status, text: async () => (body === undefined ? '' : JSON.stringify(body)) };
  }) as unknown as typeof fetch;
  await SecureStore.setItemAsync('token', 'his');
  SecureStore.setItem('ui', 'ru');
  // An app that is closed and opened again does not know that he left it signed out.
  if (getApp().phase === 'out') takeHome(home as unknown as Home);
});

// First: from here on the app has been opened before.
it('shows that it is alive when the server takes its time, and after a while that it did not answer', async () => {
  let asked = 0;
  reply = (_, stop) => new Promise((__, no) => (asked++, stop.addEventListener('abort', () => no(new Error('aborted')))));
  const at = await start('/', 2);
  expect(mockHide).not.toHaveBeenCalled();
  await pass(2);
  expect(mockHide).toHaveBeenCalled();
  expect(screen.queryByText('Попробовать ещё раз')).toBeNull();
  await pass(13);
  expect([at(), asked]).toEqual(['/trouble', 1]);
  reply = day;
  await fireEvent.press(screen.getByText('Попробовать ещё раз'));
  await pass(1);
  expect(at()).toBe('/today');
});

it('leads a link it has no screen for to where he left off', async () => {
  const at = await start('/friends');
  expect(at()).toBe('/today');
  expect(mockHide).toHaveBeenCalled();
});

it('says so when a screen cannot be drawn, and opens it again', async () => {
  // React tells of the error it has caught, which is what this test is about.
  const quiet = jest.spyOn(console, 'error').mockImplementation(() => undefined);
  const broken = { ...home, learning: null };
  reply = (request) => (request.includes('/v1/home') ? { status: 200, body: broken } : day(request));
  await start('/today');
  expect(screen.getByText('Что-то сломалось. Твой прогресс на месте, попробуй ещё раз.')).toBeOnTheScreen();
  reply = day;
  await fireEvent.press(screen.getByText('Попробовать ещё раз'));
  await pass(1);
  quiet.mockRestore();
  expect(screen.getByText('3 вопроса на\u00a0сегодня')).toBeOnTheScreen();
});

it('opens a setting once, however often he taps its row', async () => {
  const at = await start('/profile');
  const row = screen.getByText('Время вопросов');
  for (let i = 0; i < 2; i++) await fireEvent.press(row);
  await pass(1);
  expect(at()).toBe('/settings/time');
  await act(async () => router.back());
  await pass(1);
  expect(at()).toBe('/profile');
});

it.each([true, false])('does not say that his data is gone when his session had ended before (one without the bot: %s)', async (guest) => {
  reply = (request) => {
    if (request.startsWith('DELETE')) return { status: 401, body: { error: 'session' } };
    return request.includes('/v1/home') ? { status: 200, body: { ...home, me: { ...me, guest } } } : day(request);
  };
  const at = await start('/settings/delete');
  await fireEvent.press(screen.getByText('Удалить всё'));
  await pass(1.5);
  expect([at(), getApp().phase]).toEqual(['/welcome', 'out']);
  expect(screen.getByText(/^Вход на этом телефоне уже закрыт, поэтому отсюда ничего не удалено\./)).toBeOnTheScreen();
  expect(screen.queryByText(/Удалить данные можно в боте/) === null).toBe(guest);
});

it('says that his data is gone even when the first word of it was lost', async () => {
  let asked = 0;
  reply = (request) => {
    if (!request.startsWith('DELETE')) return day(request);
    if (++asked === 1) throw new Error('lost');
    return { status: 401, body: { error: 'session' } };
  };
  const at = await start('/settings/delete');
  await fireEvent.press(screen.getByText('Удалить всё'));
  await pass(1.5);
  expect([asked, at(), getApp().phase]).toEqual([2, '/welcome', 'out']);
  expect(screen.getByText('Готово, все твои данные удалены.')).toBeOnTheScreen();
});
