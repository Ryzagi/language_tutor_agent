import { dayOf } from './day';

const day = (patch: object) => ({ finished: false, done: 0, settings_due: false, extras: 0, ...patch });

it('says where he is in his day', () => {
  expect(dayOf(false, day({}))).toBe('fresh');
  expect(dayOf(false, day({ done: 1 }))).toBe('begun');
  expect(dayOf(false, day({ done: 3, finished: true }))).toBe('done');
  expect(dayOf(false, day({ done: 3, finished: true, extras: 2 }))).toBe('extras');
});

it('puts the break before everything, and the settings after the first set before its extras', () => {
  expect(dayOf(true, day({ done: 1 }))).toBe('paused');
  expect(dayOf(false, day({ done: 3, finished: true, extras: 2, settings_due: true }))).toBe('settings');
  // The settings are asked for after his first questions, not in front of them.
  expect(dayOf(false, day({ settings_due: true }))).toBe('fresh');
});
