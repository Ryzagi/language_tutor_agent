import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';

import type { Me, Today } from '@/api/types';

import { remindersOn, renew, times, turnOff, turnOn } from './reminders';

/** In Moscow, as "10 19:00": the day of the month and the hour of every reminder. */
const set = (time: string, now: string, next: string, finished = false, guest = false) =>
  times({ guest, time, paused: false }, { finished, next_at: `2027-01-${next}:00+03:00` }, Date.parse(`2027-01-${now}:00+03:00`)).map((d) =>
    new Date(d.getTime() + 3 * 3_600_000).toISOString().slice(8, 16).replace('T', ' '),
  );

it('reminds as each of the next seven days begins, and once more while this one is not done', () => {
  const week = ['10 19:00', '11 19:00', '12 19:00', '13 19:00', '14 19:00', '15 19:00', '16 19:00'];
  expect(set('19:00', '10T10:00', '10T19:00')).toEqual(['10 15:00', ...week]);
  expect(set('19:00', '10T10:00', '10T19:00', true)).toEqual(week);
  // Too late for one more: the next questions come in an hour or so.
  expect(set('19:00', '10T14:30', '10T19:00')).toEqual(week);
});

it('reminds one who has only the app once more on every day whose questions wait', () => {
  const twice = (from: number, first: string, second: string) => Array.from({ length: 7 }, (_, i) => [`${from + i} ${first}`, `${from + i + (first > second ? 1 : 0)} ${second}`]).flat();
  expect(set('19:00', '10T10:00', '10T19:00', true, true)).toEqual(twice(10, '19:00', '15:00'));
  expect(set('09:00', '10T23:00', '11T09:00', false, true)).toEqual(twice(11, '09:00', '21:00'));
  // Never within four hours of the day's own: here he has moved it from the evening to the morning.
  expect(set('08:30', '10T06:00', '10T20:30', true, true).slice(0, 4)).toEqual(['10 20:30', '11 08:30', '11 21:00', '12 08:30']);
});

it('lets him sleep: what would come at night comes in the evening before', () => {
  expect(set('09:00', '10T15:00', '11T09:00').slice(0, 2)).toEqual(['10 21:00', '11 09:00']);
  expect(set('09:00', '10T23:00', '11T09:00').slice(0, 2)).toEqual(['11 09:00', '12 09:00']);
  expect(set('01:30', '10T15:00', '11T01:30').slice(0, 2)).toEqual(['10 21:30', '11 01:30']);
  expect(set('02:00', '10T15:00', '11T02:00').slice(0, 2)).toEqual(['10 21:00', '11 02:00']);
  // At eight he may be up; a minute before that he may not.
  expect(set('12:00', '10T23:00', '11T12:00').slice(0, 2)).toEqual(['11 08:00', '11 12:00']);
  expect(set('11:59', '10T15:00', '11T11:59').slice(0, 2)).toEqual(['10 21:00', '11 11:59']);
});

it('follows a new time from the second day on, when the server does', () => {
  expect(set('09:00', '10T12:00', '10T19:00', true).slice(0, 3)).toEqual(['10 19:00', '11 09:00', '12 09:00']);
  // No day is shorter than twelve hours.
  expect(set('19:00', '10T06:00', '10T09:00', true).slice(0, 3)).toEqual(['10 09:00', '11 19:00', '12 19:00']);
});

it('says nothing while he has a break', () => {
  expect(times({ guest: true, time: '19:00', paused: true }, { finished: false, next_at: '2026-12-30T19:00:00+03:00' })).toEqual([]);
});

describe('on the phone', () => {
  const me = { time: '19:00', paused: false } as Me;
  const today = { finished: true, next_at: '2099-01-10T19:00:00+03:00' } as Today;
  const say = (title: string) => ({ channel: 'c', title, body: 'b' });
  const phone = jest.mocked(Notifications);
  const later = () => new Promise((go) => setTimeout(go, 2));
  let kept: (string | null | undefined)[] = [];

  beforeEach(() => {
    kept = [];
    phone.getPermissionsAsync.mockResolvedValue({ granted: true } as never);
    phone.cancelAllScheduledNotificationsAsync.mockImplementation(async () => {
      await later();
      kept = [];
    });
    phone.scheduleNotificationAsync.mockImplementation(async ({ content }) => {
      await later();
      kept.push(content.title);
      return 'id';
    });
  });

  it('sets each of them once, in the last words, however quickly he changes them', async () => {
    SecureStore.setItem('reminders', 'on');
    const all = [renew(me, today, say('one'))];
    for (const title of ['two', 'three']) {
      await later();
      await later();
      all.push(renew(me, today, say(title)));
    }
    await Promise.all(all);
    expect(kept).toEqual(Array(7).fill('three'));
  });

  it('leaves none when they are turned off while they are being set', async () => {
    const on = turnOn(me, today, say('four'));
    await later();
    await later();
    await turnOff();
    await on;
    await later();
    expect([kept, remindersOn()]).toEqual([[], false]);
  });

  it('sets them all again after a phone that would not set them the first time', async () => {
    phone.scheduleNotificationAsync.mockRejectedValueOnce(new Error('no service'));
    expect(await turnOn(me, today, say('five'))).toBe(false);
    await renew(me, today, say('five'));
    expect(kept).toHaveLength(7);
  });
});
