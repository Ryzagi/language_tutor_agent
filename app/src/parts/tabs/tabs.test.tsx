import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';

import { api, Trouble } from '@/api';
import type { Home, Me, Plan, Today } from '@/api/types';
import PlanTab from '@/app/(tabs)/plan';
import TodayTab from '@/app/(tabs)/today';
import { getApp, keep, load, read, take, takeHome } from '@/state/app';

jest.mock('react-native-safe-area-context', () => jest.requireActual('react-native-safe-area-context/jest/mock').default);

let focus: () => void;
jest.mock('expo-router', () => {
  const { useEffect } = jest.requireActual('react');
  return {
    router: { push: jest.fn(), navigate: jest.fn() },
    useFocusEffect: (seen: () => void) => {
      focus = seen;
      useEffect(seen, [seen]);
    },
  };
});
jest.mock('@/api', () => ({
  ...jest.requireActual('@/api/client'),
  api: { home: jest.fn(), act: jest.fn(), plan: jest.fn(), settings: jest.fn(), themeRule: jest.fn() },
}));
const server = jest.mocked(api);

const me = { ui: 'ru', course: 'en', explain: 'ru', paused: false } as Me;
const today: Today = { day: 12, total: 3, done: 0, finished: false, extras: 0, more: false, answered: 0, right: 0, line: null, next_at: new Date(Date.now() + 86_400_000).toISOString(), streak: 0, record: 0, freezes: 0, settings_due: false, hard: null, easy: null };
const home = (patch: Partial<Home> = {}): Home => ({ step: 'done', start: null, me, today, learning: [], words_due: 0, cards: [], min_version: '0.0.0', ...patch });
const plan: Plan = {
  level: 'A2',
  passed: 1,
  total: 3,
  active: [{ id: 'b', title: 'Will', counter: 9, top: 15 }],
  paused: [],
  gaps: [],
  themes: [
    { id: 'a', title: 'Past Simple', state: 'passed', test_out: null },
    { id: 'b', title: 'Will', state: 'active', test_out: 'testout:b' },
    { id: 'c', title: 'Going to', state: 'ahead', test_out: 'testout:c' },
  ],
  stats: { answers: 0, right: 0, mistakes: [] },
};

beforeEach(() => {
  jest.clearAllMocks();
  read(getApp().told);
  server.home.mockImplementation(async () => getApp().home!);
  server.plan.mockResolvedValue(plan);
  server.themeRule.mockResolvedValue({ theme: 'c', title: 'Going to', summary: 'О планах.', forms: [], inline: false, examples: [], trap: null });
});

describe('Today', () => {
  it('opens his questions, and shows no heading over nothing', async () => {
    takeHome(home());
    await render(<TodayTab />);
    await fireEvent.press(screen.getByText('Начать'));
    expect(router.navigate).toHaveBeenCalledWith('/practice');
    for (const text of ['Сейчас учишь', 'Слова к повторению', /🥵/]) expect(screen.queryByText(text)).toBeNull();
  });

  it('ends a break, and lets him try again when that failed', async () => {
    takeHome(home({ me: { ...me, paused: true } }));
    server.settings.mockRejectedValueOnce(new Trouble('down', 503)).mockResolvedValueOnce({ me, today, toast: null });
    await render(<TodayTab />);
    await fireEvent.press(screen.getByText('Снять с паузы'));
    await fireEvent.press(await screen.findByText('Снять с паузы'));
    expect(await screen.findByText('Начать')).toBeOnTheScreen();
    expect(server.settings.mock.calls).toEqual([[{ paused: false }], [{ paused: false }]]);
  });

  it('sends one word about his level, once', async () => {
    takeHome(home({ today: { ...today, done: 3, finished: true, hard: 'h', easy: 'e' } }));
    server.act.mockReturnValue(new Promise(() => undefined));
    await render(<TodayTab />);
    await fireEvent.press(screen.getByText('Слишком сложно'));
    await fireEvent.press(screen.getByText('Слишком легко'));
    expect(server.act.mock.calls).toEqual([['h']]);
  });

  it('asks for his next day when it begins while he looks at this one', async () => {
    jest.useFakeTimers();
    const tomorrow = new Date(Date.now() + 86_400_000).toISOString();
    takeHome(home({ today: { ...today, finished: true, next_at: new Date(Date.now() + 60_000).toISOString() } }));
    server.home.mockResolvedValue(home({ today: { ...today, next_at: tomorrow } }));
    await render(<TodayTab />);
    await act(async () => jest.advanceTimersByTime(59_000));
    expect(server.home).not.toHaveBeenCalled();
    await act(async () => jest.advanceTimersByTime(3_000));
    expect(server.home).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Начать')).toBeOnTheScreen();
    jest.useRealTimers();
  });

  it('keeps what a tap told him, which the next look at his day does not have', async () => {
    const offer = { text: 'Перейдём?', buttons: [{ label: 'Перейти', act: 'down:1', main: true }] };
    takeHome(home({ cards: [offer] }));
    server.act.mockResolvedValue({ toast: null, cards: [{ text: 'Теперь твой уровень A1.', buttons: [] }], question: null, test: null, me, today });
    server.home.mockResolvedValue(home());
    await render(<TodayTab />);
    await fireEvent.press(screen.getByText('Перейти'));
    await waitFor(() => expect(server.home).toHaveBeenCalled());
    expect(screen.getByText('Теперь твой уровень A1.')).toBeOnTheScreen();
    expect(screen.queryByText('Перейти')).toBeNull();
  });

  it('lets news go once he has had the time to read it, and never an offer', async () => {
    const news = { text: 'Тема выучена.', buttons: [] };
    const offer = { text: 'Сдать тему сразу?', buttons: [{ label: 'Сдать тему', act: 'to:1', main: true }] };
    takeHome(home());
    keep([news, offer]);
    await (await render(<TodayTab />)).unmount();
    expect(getApp().told).toEqual([news, offer]);
    const { unmount } = await render(<TodayTab />);
    const later = Date.now() + 5000;
    const clock = jest.spyOn(Date, 'now').mockReturnValue(later);
    await unmount();
    clock.mockRestore();
    expect(getApp().told).toEqual([offer]);
  });

  it('no longer says "tomorrow" when tomorrow has come', async () => {
    jest.useFakeTimers({ now: Date.parse('2027-01-01T23:30:00+03:00') });
    takeHome(home({ today: { ...today, done: 3, finished: true, next_at: '2027-01-02T19:00:00+03:00' } }));
    await render(<TodayTab />);
    expect(screen.getByText(/завтра в.19:00/)).toBeOnTheScreen();
    await act(async () => jest.advanceTimersByTime(31 * 60_000));
    expect(screen.getByText(/сегодня в.19:00/)).toBeOnTheScreen();
    jest.useRealTimers();
  });

  it('keeps his day on the screen when a newer one could not be had', async () => {
    takeHome(home());
    await render(<TodayTab />);
    server.home.mockRejectedValueOnce(new Trouble('offline', 0));
    await act(async () => load());
    expect(screen.getByText('Начать')).toBeOnTheScreen();
    await fireEvent.press(screen.getByText('Обновить'));
    await waitFor(() => expect(screen.queryByText('Обновить')).toBeNull());
  });
});

describe('the plan', () => {
  it('starts the check of a theme from its cell', async () => {
    takeHome(home());
    server.act.mockResolvedValue({ toast: null, cards: [], question: null, test: null, me, today });
    await render(<PlanTab />);
    await fireEvent.press(await screen.findByLabelText('Going to, Ещё впереди'));
    expect(await screen.findByText('О планах.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByText('Я это знаю'));
    expect(server.act).toHaveBeenCalledWith('testout:c');
    expect(screen.queryByText('Я это знаю')).toBeNull();
  });

  it('offers no check of a theme already learned', async () => {
    takeHome(home());
    await render(<PlanTab />);
    await fireEvent.press(await screen.findByLabelText('Past Simple, Тема выучена'));
    expect(await screen.findByText('О планах.')).toBeOnTheScreen();
    expect(screen.queryByText('Я это знаю')).toBeNull();
  });

  it('of one course does not stand for another', async () => {
    takeHome(home());
    await render(<PlanTab />);
    expect(await screen.findByText('A2')).toBeOnTheScreen();
    server.plan.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValueOnce({ ...plan, level: 'HSK 1' });
    await act(async () => take({ me: { ...me, course: 'zh' } }));
    expect(screen.queryByText('A2')).toBeNull();
    await fireEvent.press(screen.getByText('Попробовать ещё раз'));
    expect(await screen.findByText('HSK 1')).toBeOnTheScreen();
  });

  it('is asked for each time it is opened, and the last one stays when that fails', async () => {
    takeHome(home());
    await render(<PlanTab />);
    expect(await screen.findByText('A2')).toBeOnTheScreen();
    expect(server.plan).toHaveBeenCalledTimes(1);
    server.plan.mockRejectedValueOnce(new Trouble('offline', 0));
    await act(async () => focus());
    expect(server.plan).toHaveBeenCalledTimes(2);
    expect(screen.getByText('A2')).toBeOnTheScreen();
    expect(screen.getByText('Обновить')).toBeOnTheScreen();
  });
});
