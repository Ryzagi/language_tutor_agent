import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { BackHandler } from 'react-native';

import { api, Trouble } from '@/api';
import type { Home } from '@/api/types';
import Ready from '@/app/ready';
import { takeHome } from '@/state/app';
import { say } from '@/ui';

jest.mock('expo-router', () => ({ router: { dismissTo: jest.fn() } }));
jest.mock('@/api', () => ({ ...jest.requireActual<object>('@/api/client'), api: { settings: jest.fn() } }));
jest.mock('@/ui/Toast', () => ({ say: jest.fn(), hush: jest.fn(), Toasts: () => null }));
const server = jest.mocked(api);

const me = { guest: true, ui: 'ru', time: '19:00', zone: 'Europe/Moscow', paused: false };
const today = { day: 1, finished: true, next_at: '2099-01-02T19:00:00+03:00' };
const home = { step: 'done', me, today, learning: [], cards: [], min_version: '0.0.0' } as unknown as Home;

let now = Date.now();
let blink = 1000;
beforeEach(() => {
  jest.clearAllMocks();
  blink = 1000;
  jest.spyOn(Date, 'now').mockImplementation(() => (now += blink));
  takeHome(home);
  server.settings.mockResolvedValue({ me: home.me!, today: home.today!, toast: null });
});
afterEach(() => jest.restoreAllMocks());

it('asks one thing after another, and does not choose for him with the second tap of a double one', async () => {
  await render(<Ready />);
  blink = 0;
  now += 1000;
  await fireEvent.press(screen.getByText('3 вопроса'));
  await fireEvent.press(screen.getByText('21:00'));
  expect(server.settings).not.toHaveBeenCalled();
  now += 1000;
  await fireEvent.press(screen.getByText('09:00'));
  expect(server.settings).toHaveBeenCalledWith(expect.objectContaining({ questions: 3, time: '09:00', first: true }));
  expect(await screen.findByText('Напоминать')).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('Не сейчас'));
  expect(router.dismissTo).not.toHaveBeenCalled();
});

it("goes back to the number at Android's own way back, with his choice still marked", async () => {
  let back: (() => unknown) | undefined;
  jest.spyOn(BackHandler, 'addEventListener').mockImplementation((_, handler) => ((back = handler as () => boolean), { remove: () => (back = undefined) }));
  await render(<Ready />);
  expect(back).toBeUndefined();
  await fireEvent.press(screen.getByText('5 вопросов'));
  await act(async () => expect(back?.()).toBe(true));
  expect(screen.getByRole('radio', { name: /^5 вопросов/ })).toBeChecked();
  expect(back).toBeUndefined();
});

it('goes on without a time zone the server does not know', async () => {
  server.settings.mockRejectedValueOnce(new Trouble('bad', 400));
  await render(<Ready />);
  await fireEvent.press(screen.getByText('3 вопроса'));
  await fireEvent.press(screen.getByText('19:00'));
  expect(await screen.findByText('Напоминать')).toBeOnTheScreen();
  expect(server.settings).toHaveBeenLastCalledWith({ questions: 3, time: '19:00', first: true });
});

it('does not keep him there when the phone cannot set the reminders', async () => {
  jest.mocked(Notifications.requestPermissionsAsync).mockRejectedValueOnce(new Error('no service'));
  await render(<Ready />);
  await fireEvent.press(screen.getByText('3 вопроса'));
  await fireEvent.press(screen.getByText('19:00'));
  await fireEvent.press(await screen.findByText('Напоминать'));
  await waitFor(() => expect(router.dismissTo).toHaveBeenCalledWith('/today'));
  expect(say).toHaveBeenCalledWith('Телефон не разрешает уведомления. Включить их можно в его настройках.');
});
