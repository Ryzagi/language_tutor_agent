import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import { api, Trouble } from '@/api';
import type { TestResponse } from '@/api/types';

import { LevelTest } from './LevelTest';

jest.mock('@/api', () => {
  const { Trouble } = jest.requireActual('@/api/client');
  return { Trouble, api: { testAnswer: jest.fn(), testLeave: jest.fn() } };
});
jest.mock('react-native-safe-area-context', () => jest.requireActual('react-native-safe-area-context/jest/mock').default);

const asked = jest.mocked(api);
const question = (n: number, more = {}): TestResponse => ({
  test: { run: 7, n, of: 12, sentence: `Number ___ of ${n}.`, reading: null, reading_open: false, options: ['one', 'two', 'three'].map((text) => ({ text, reading: null })), ...more },
  result: null,
});
const result: TestResponse = { test: null, result: { level: 'B1', text: '<b>Твой уровень: B1</b>' } };
const begin = jest.fn<Promise<TestResponse>, []>();
const onEnd = jest.fn();
const onLeave = jest.fn();
const show = () => render(<LevelTest begin={begin} onEnd={onEnd} onLeave={onLeave} />);
const press = async (name: string) => fireEvent.press(await screen.findByRole('button', { name }));
/** The cross, and then the button of the same name in the sheet it opens. */
const stop = async () => {
  await press('Остановить тест');
  await fireEvent.press((await screen.findAllByRole('button', { name: 'Остановить тест' })).at(-1)!);
};

beforeEach(() => {
  for (const mock of [asked.testAnswer, asked.testLeave, begin, onEnd, onLeave]) mock.mockReset();
  begin.mockResolvedValue(question(1));
});

it('goes from question to question and shows the level at the end', async () => {
  asked.testAnswer.mockResolvedValueOnce(question(2)).mockResolvedValueOnce(result);
  await show();
  await press('two');
  expect(await screen.findByLabelText('Number пропуск of 2.')).toBeOnTheScreen();
  await press('Не знаю');
  expect(await screen.findByLabelText('Тест показал B1')).toBeOnTheScreen();
  expect(asked.testAnswer.mock.calls).toEqual([[{ run: 7, n: 1, option: 1 }], [{ run: 7, n: 2, option: null }]]);
  await press('Дальше');
  expect(onEnd).toHaveBeenCalledTimes(1);
});

it('keeps an answer that did not get through and sends that same one again', async () => {
  asked.testAnswer.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValueOnce(question(2));
  await show();
  await press('two');
  expect(await screen.findByText(/^Нет связи/)).toBeOnTheScreen();
  expect(screen.getByRole('button', { name: 'two' })).toBeSelected();
  await press('three');
  expect(asked.testAnswer).toHaveBeenCalledTimes(1);
  await press('Отправить ответ ещё раз');
  await screen.findByLabelText('Number пропуск of 2.');
  expect(asked.testAnswer.mock.calls[1]).toEqual(asked.testAnswer.mock.calls[0]);
});

it('takes up the open question when the server is past this one', async () => {
  asked.testAnswer.mockRejectedValue(new Trouble('old', 409));
  begin.mockResolvedValueOnce(question(1)).mockResolvedValueOnce(question(5));
  await show();
  await press('one');
  expect(await screen.findByLabelText('Number пропуск of 5.')).toBeOnTheScreen();
});

it('just closes before the first answer', async () => {
  await show();
  await stop();
  expect(onLeave).toHaveBeenCalledTimes(1);
  expect(asked.testLeave).not.toHaveBeenCalled();
});

it('ends in a result from the answers there are, and stays when that did not get through', async () => {
  begin.mockResolvedValue(question(4));
  asked.testLeave.mockRejectedValueOnce(new Trouble('offline', 0)).mockResolvedValueOnce(result);
  await show();
  await stop();
  expect(await screen.findByText(/^Нет связи/)).toBeOnTheScreen();
  await fireEvent.press(screen.getAllByRole('button', { name: 'Остановить тест' }).at(-1)!);
  expect(await screen.findByLabelText('Тест показал B1')).toBeOnTheScreen();
  expect(onLeave).not.toHaveBeenCalled();
});

it('hides how the words are read until he asks', async () => {
  begin.mockResolvedValue(question(1, { reading: 'nǐ ___ ma', options: [{ text: '好', reading: 'hǎo' }] }));
  await show();
  await screen.findByText('好');
  expect(screen.queryByText('hǎo')).toBeNull();
  await press('Показать пиньинь');
  await waitFor(() => expect(screen.getByText('hǎo')).toBeOnTheScreen());
  expect(screen.getByText('nǐ … ma')).toBeOnTheScreen();
});
