import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { router } from 'expo-router';
import { Linking } from 'react-native';

import { api, Trouble } from '@/api';
import type { Home } from '@/api/types';
import Interests from '@/app/(start)/interests';
import Level from '@/app/(start)/level';
import Code from '@/app/code';
import Welcome from '@/app/welcome';
import { getApp, takeHome } from '@/state/app';
import { Toasts } from '@/ui';

jest.mock('@/api', () => {
  const { Trouble } = jest.requireActual('@/api/client');
  return { Trouble, api: { hello: jest.fn(), signIn: jest.fn(), setInterests: jest.fn(), setLevel: jest.fn() } };
});
jest.mock('expo-router', () => ({ router: { push: jest.fn(), dismissTo: jest.fn() }, Stack: { Screen: () => null } }));
jest.mock('react-native-safe-area-context', () => jest.requireActual('react-native-safe-area-context/jest/mock').default);

const asked = jest.mocked(api);
const interest = (id: string, label: string, game = false) => ({ id, label, game });
const home = (step: Home['step'], picked: string[] = []): Home => ({
  step,
  start:
    step === 'done'
      ? null
      : {
          languages: [{ code: 'en', name: 'English', ready: true }],
          language: 'en',
          interests: [interest('travel', 'Поездки и переезд'), interest('tech', 'Технологии и IT'), interest('lol', 'League of Legends', true)],
          picked,
          levels: [{ code: 'A1', label: 'A1' }],
          test: 12,
        },
  me: null,
  today: null,
  learning: [],
  words_due: 0,
  cards: [],
  min_version: '0.0.0',
});
const hello = { open: true, bot: 'https://example.com/bot', min_version: '0.0.0' };

beforeEach(() => {
  jest.clearAllMocks();
  asked.hello.mockResolvedValue(hello);
});

describe('welcome', () => {
  it('makes one learner of one tap, even when the server could not say before whether he may start', async () => {
    asked.hello.mockRejectedValue(new Trouble('offline', 0));
    asked.signIn.mockReturnValue(new Promise(() => {}));
    await render(<Welcome />);
    await fireEvent.press(screen.getByRole('button', { name: 'Начать' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Начать' }));
    expect(asked.signIn).toHaveBeenCalledTimes(1);
    expect(asked.signIn.mock.calls[0]?.[0]).not.toHaveProperty('code');
  });

  it('does not blame him for the hour in which too many begin', async () => {
    asked.signIn.mockRejectedValue(new Trouble('slow', 429));
    await render(<Welcome />);
    await fireEvent.press(screen.getByRole('button', { name: 'Начать' }));
    expect(await screen.findByText('Сейчас слишком много новых учеников сразу. Попробуй чуть позже.')).toBeOnTheScreen();
    expect(screen.getByRole('button', { name: 'Начать' })).toBeEnabled();
  });

  it('shows the way through the bot when there is no room for new learners', async () => {
    asked.signIn.mockRejectedValue(new Trouble('full', 403));
    await render(<Welcome />);
    await fireEvent.press(screen.getByRole('button', { name: 'Начать' }));
    expect(await screen.findByRole('button', { name: 'Открыть бота' })).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Начать' })).toBeNull();
    expect(screen.getByText('У меня есть код из бота')).toBeOnTheScreen();
  });
});

it('sends a code by itself at its eighth sign, and keeps one that did not fit', async () => {
  asked.signIn.mockRejectedValue(new Trouble('code', 404));
  await render(<Code />);
  await fireEvent.changeText(screen.getByLabelText('Код из бота'), 'abcd-234');
  expect(asked.signIn).not.toHaveBeenCalled();
  await fireEvent.changeText(screen.getByLabelText('Код из бота'), 'abcd-2345');
  expect(asked.signIn).toHaveBeenCalledWith(expect.objectContaining({ code: 'ABCD-2345' }));
  expect(await screen.findByText(/^Код не подошёл/)).toBeOnTheScreen();
  expect(screen.getByLabelText('Код из бота')).toHaveDisplayValue('ABCD-2345');
});

it('opens the bot for a code, and says how to find it when Telegram does not open', async () => {
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('no Telegram'));
  await render(<><Code /><Toasts /></>);
  await fireEvent.press(await screen.findByText('Открыть бота'));
  expect(open).toHaveBeenCalledWith(hello.bot);
  expect(screen.queryByText(/^Не получилось открыть Telegram/)).toBeNull();
  await fireEvent.press(screen.getByText('Открыть бота'));
  expect(await screen.findByText(/^Не получилось открыть Telegram/)).toBeOnTheScreen();
});

describe('interests', () => {
  it('asks for one at least, and keeps what he picked when it did not get through', async () => {
    takeHome(home('interests'));
    asked.setInterests.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValueOnce(home('level', ['travel', 'lol']));
    await render(<Interests />);
    const next = () => screen.getByRole('button', { name: 'Дальше' });
    expect(next()).toBeDisabled();
    await fireEvent.press(screen.getByText('Поездки и переезд'));
    await fireEvent.press(screen.getByText('League of Legends'));
    await fireEvent.press(next());
    await waitFor(() => expect(next()).toBeEnabled());
    expect(router.push).not.toHaveBeenCalled();
    expect(screen.getByRole('checkbox', { name: 'League of Legends' })).toBeChecked();
    await fireEvent.press(next());
    await waitFor(() => expect(router.push).toHaveBeenCalledWith('/level'));
    expect(asked.setInterests.mock.calls).toEqual([[['travel', 'lol']], [['travel', 'lol']]]);
  });

  it('says whose the names of the games are, where the games are offered by name', async () => {
    takeHome(home('interests'));
    await render(<Interests />);
    expect(screen.getByText(/^Langcher не связан с создателями этих игр\..*принадлежат их владельцам\.$/)).toBeOnTheScreen();
    const hidden = home('interests');
    hidden.start!.interests = [interest('general', 'Всего понемногу'), interest('games', 'Онлайн-игры')];
    await act(() => takeHome(hidden));
    expect(screen.getByRole('checkbox', { name: 'Онлайн-игры' })).toBeOnTheScreen();
    expect(screen.queryByText(/^Langcher не связан/)).toBeNull();
    expect(screen.queryByText('Игры')).toBeNull();
  });

  it('leaves out what is not offered in this language', async () => {
    takeHome(home('interests', ['overwatch']));
    await render(<Interests />);
    expect(screen.getByRole('button', { name: 'Дальше' })).toBeDisabled();
  });

  it('does not take him on when he has gone back meanwhile', async () => {
    takeHome(home('interests', ['travel']));
    let answer = (_: Home) => {};
    asked.setInterests.mockReturnValue(new Promise((done) => (answer = done)));
    const { unmount } = await render(<Interests />);
    await fireEvent.press(screen.getByRole('button', { name: 'Дальше' }));
    await unmount();
    answer(home('level', ['travel']));
    await waitFor(() => expect(getApp().home?.step).toBe('level'));
    expect(router.push).not.toHaveBeenCalled();
  });
});

it('ends the start with a level he names, and leaves the way on to the layout', async () => {
  takeHome(home('level', ['travel']));
  asked.setLevel.mockResolvedValue(home('done'));
  await render(<Level />);
  await fireEvent.press(screen.getByText('Знаю свой уровень'));
  await fireEvent.press(screen.getByText('A1'));
  await waitFor(() => expect(getApp()).toMatchObject({ first: true, home: { step: 'done' } }));
  expect(asked.setLevel).toHaveBeenCalledWith('A1');
  expect(router.push).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByText('Начинаю с нуля'));
  expect(asked.setLevel).toHaveBeenCalledTimes(1);
});
