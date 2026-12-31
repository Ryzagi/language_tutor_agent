import type { Answered } from '@/api/types';

import { after, beyond, headed, progress, readable, whole } from './steps';

const day = (patch: object = {}) => ({ total: 3, done: 1, finished: false, extras: 0, settings_due: false, ...patch }) as Answered['today'];
const main = { purpose: 'main', run: null } as const;
const extra = { purpose: 'extra', run: null } as const;
const tested = { purpose: 'test_out', run: { n: 2, of: 5 } } as const;
const answer = (patch: object = {}) => ({ run: null, cards: [], extras: false, today: day(), ...patch }) as Pick<Answered, 'run' | 'cards' | 'extras' | 'today'>;
const card = { text: 'x', buttons: [] };

it('goes on until the set is done', () => {
  expect(after(main, answer())).toBe('next');
  expect(after(main, answer({ today: day({ finished: true }) }))).toBe('done');
});

it('takes the questions on a mistake at once, but offers them at the end of the day', () => {
  expect(after(main, answer({ extras: true, today: day({ extras: 2 }) }))).toBe('next');
  expect(after(main, answer({ today: day({ finished: true, extras: 2 }) }))).toBe('done');
  expect(after(extra, answer({ today: day({ finished: true, extras: 1 }) }))).toBe('next');
  expect(after(extra, answer({ today: day({ finished: true }) }))).toBe('done');
});

it('asks for the first settings once the first questions are behind him, not before', () => {
  expect(after(main, answer({ today: day({ settings_due: true }) }))).toBe('next');
  expect(after(main, answer({ today: day({ settings_due: true, finished: true }) }))).toBe('ready');
});

it('tells the news first, and then goes where it would have gone', () => {
  const a = answer({ cards: [card], today: day({ finished: true }) });
  expect([after(main, a), beyond(main, a)]).toEqual(['news', 'done']);
});

it('finishes a short test, and leaves it when it is over', () => {
  expect(after(tested, answer({ run: { n: 2, of: 5, over: false }, today: day({ finished: true }) }))).toBe('next');
  expect(after(tested, answer({ run: { n: 5, of: 5, over: true } }))).toBe('close');
  expect(after(tested, answer({ run: { n: 2, of: 5, over: true } }))).toBe('close');
  // An answer sent again long after the test: the server has nothing more to say about it.
  expect(after(tested, answer())).toBe('close');
});

it('counts the day, or the short test he is in, and nothing beyond a day that is done', () => {
  const begun = { total: 5, done: 2, finished: false };
  const done = { total: 3, done: 3, finished: true };
  expect(progress({ purpose: 'main', run: null }, null, begun)).toEqual({ of: 5, full: 2 });
  expect(progress({ purpose: 'extra', run: null }, null, begun)).toEqual({ of: 5, full: 2 });
  expect(progress(tested, null, done)).toEqual({ of: 5, full: 1 });
  expect(progress(tested, { run: { n: 2, of: 5, over: false } }, done)).toEqual({ of: 5, full: 2 });
  expect(progress({ purpose: 'main', run: null }, null, done)).toEqual({ of: 3, full: 3 });
  for (const purpose of ['extra', 'one_more'] as const) expect(progress({ purpose, run: null }, null, done)).toEqual({ of: 0, full: 0 });
});

it('finds the whole answer where there is no gap', () => {
  const full = (before: string) => ({ before, filled: null, after: '' });
  expect(whole({ sentence: 'Good morning.' }, full('Good morning. — Доброе утро.'))).toBe('Доброе утро.');
  expect(whole({ sentence: 'My sister plays with us.' }, full('Cool! How often?'))).toBe('Cool! How often?');
  expect(whole({ sentence: 'It ___.' }, { before: 'It ', filled: 'is', after: '.' })).toBe('It is.');
});

it('shows the gap of a reading as dots', () => expect(readable('tā ___ wǒ de jiějie')).toBe('tā … wǒ de jiějie'));

it('finds the first line of a card when all of it is bold', () => {
  expect(headed('🎉 <b>Тема выучена: A &amp; an</b>\nДальше в твоём плане: <b>To be</b>')).toEqual({ sign: '🎉', title: 'Тема выучена: A & an', rest: 'Дальше в твоём плане: <b>To be</b>' });
  expect(headed('<b>Пока остаёмся на A2.</b>\nЭто нормально.')).toEqual({ sign: null, title: 'Пока остаёмся на A2.', rest: 'Это нормально.' });
  const mixed = '<b>Давай сначала укрепим A1</b>, а A2 тебя подождёт.';
  expect(headed(mixed)).toEqual({ sign: null, title: null, rest: mixed });
});
