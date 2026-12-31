import * as SecureStore from 'expo-secure-store';

import { api, Trouble } from '@/api';
import type { Home, Me, Today } from '@/api/types';

import { forget, freshen, getApp, heard, heed, keep, load, open, read, signIn, take, takeHome } from './app';

jest.mock('@/api', () => ({ ...jest.requireActual<object>('@/api/client'), api: { home: jest.fn(), signIn: jest.fn() } }));
const server = jest.mocked(api);

const me = { ui: 'ru', time: '19:00', paused: false, sound: true } as Me;
const today = { day: 3, done: 0, finished: false, next_at: '2099-01-02T19:00:00+03:00' } as Today;
const home = { step: 'done', start: null, me, today, learning: [], words_due: 0, cards: [], min_version: '0.0.0' } as Home;
/** An answer that comes when the test says so. */
const slowly = () => {
  let come!: (h: Home) => void;
  let fail!: (e: unknown) => void;
  server.home.mockReturnValueOnce(new Promise((go, no) => ([come, fail] = [go, no])));
  return { come, fail };
};

beforeEach(async () => {
  jest.restoreAllMocks();
  Object.values(server).forEach((request) => request.mockReset());
  await SecureStore.setItemAsync('token', 'his');
  takeHome(home);
});

it('takes a phone that will not say who he is for a phone out of order, not for nobody', async () => {
  for (const read of ['getItem', 'getItemAsync'] as const) {
    await forget();
    await SecureStore.setItemAsync('token', 'his');
    const kept = jest.spyOn(SecureStore, read).mockImplementationOnce(() => {
      throw new Error('the key store is busy');
    });
    await open();
    expect([getApp().phase, getApp().trouble?.code]).toEqual(['broken', 'phone']);
    kept.mockRestore();
    server.home.mockResolvedValueOnce(home);
    await freshen();
    expect(getApp().phase).toBe('in');
  }
  await SecureStore.deleteItemAsync('token');
  await open();
  expect(getApp().phase).toBe('out');
});

it('lets him learn on a phone that cannot keep his session', async () => {
  await forget();
  server.signIn.mockResolvedValue({ token: 'new', home });
  jest.spyOn(SecureStore, 'setItemAsync').mockRejectedValue(new Error('full'));
  jest.spyOn(SecureStore, 'setItem').mockImplementation(() => {
    throw new Error('full');
  });
  await signIn();
  expect(getApp().phase).toBe('in');
  take({ me: { ...me, ui: 'en' } });
  expect(getApp().ui).toBe('en');
  take({ me });
});

it('asks again when something newer was said of him while his day was on its way', async () => {
  const old = slowly();
  server.home.mockResolvedValueOnce({ ...home, today: { ...today, done: 1 } });
  const asked = load();
  take({ today: { ...today, done: 1 } });
  old.come(home);
  await asked;
  expect([getApp().home?.today?.done, server.home.mock.calls.length]).toEqual([1, 2]);
});

it('stays signed out whatever still comes, and asks for nothing more', async () => {
  for (const code of ['left', 'session']) {
    takeHome(home);
    const late = slowly();
    const asked = load();
    await forget();
    late.fail(new Trouble(code, 0));
    await asked;
    await load();
    expect([getApp().phase, getApp().home]).toEqual(['out', null]);
  }
  expect(server.home).toHaveBeenCalledTimes(2);
});

it('keeps a new session when the old one is refused late', async () => {
  const late = slowly();
  const asked = load();
  await forget();
  server.signIn.mockResolvedValue({ token: 'new', home });
  await signIn();
  // What the client makes of a refusal for a session that is not the one there is now.
  late.fail(new Trouble('left', 0));
  await asked;
  expect([getApp().phase, await SecureStore.getItemAsync('token')]).toEqual(['in', 'new']);
});

it('asks once for several screens that want his day at the same moment, and once more for what he did meanwhile', async () => {
  const first = slowly();
  server.home.mockResolvedValue(home);
  const asked = [load(), load(), load(true)];
  expect(server.home).toHaveBeenCalledTimes(1);
  first.come(home);
  await Promise.all(asked);
  expect(server.home.mock.calls).toEqual([[false], [true]]);
});

it('does not wait for a request that hangs, and no longer heeds it', async () => {
  const hung = slowly();
  const asked = load();
  const soon = Date.now() + 5000;
  jest.spyOn(Date, 'now').mockReturnValue(soon);
  server.home.mockResolvedValueOnce({ ...home, words_due: 4 });
  await load();
  hung.fail(new Trouble('offline', 0));
  await asked;
  expect([getApp().home?.words_due, getApp().trouble, server.home.mock.calls.length]).toEqual([4, null, 2]);
});

it('keeps news until he has read it or answered it, beside what comes and without a connection too', async () => {
  const button = (act: string) => ({ label: act, act, main: true });
  const news = { text: 'Тема выучена.', buttons: [] };
  const offer = { text: 'Сдать тему сразу?', buttons: [button('to:1'), button('to:0')] };
  const check = { text: 'Проверим уровень?', buttons: [button('u:1')] };
  keep([news, offer, check]);
  // The server repeats an offer about his level, here in the other language of the app.
  const repeated = { ...check, text: 'Shall we check your level?' };
  server.home.mockResolvedValueOnce({ ...home, cards: [repeated] }).mockRejectedValueOnce(new Trouble('offline', 0));
  for (let i = 0; i < 2; i++) {
    await load();
    expect([getApp().told, getApp().home?.cards]).toEqual([[news, offer], [repeated]]);
  }
  heard('to:0');
  read([news]);
  expect([getApp().told, getApp().home?.cards]).toEqual([[], [repeated]]);
  heard('u:1');
  expect(getApp().home?.cards).toEqual([]);
});

it('stops a version that is too old before anyone has signed in with it', async () => {
  await forget();
  heed('0.0.0');
  expect(getApp().phase).toBe('out');
  heed('99.0.0');
  expect(getApp().phase).toBe('outdated');
});
