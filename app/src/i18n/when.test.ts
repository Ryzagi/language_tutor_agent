import { textsOf } from '.';
import { when } from './when';

const now = Date.parse('2026-12-30T22:30:00Z'); // half past one of the 31st in Moscow

it('says the day by his own calendar, not by the phone of the test', () => {
  expect(when('2026-12-31T19:00:00+03:00', now)).toMatchObject({ clock: '19:00', day: 'today' });
  expect(when('2026-12-31T19:00:00-05:00', now)).toMatchObject({ clock: '19:00', day: 'tomorrow' });
  expect(when('2027-01-02T09:30:00+03:00', now)).toMatchObject({ clock: '09:30', day: 'later', month: 1, date: 2 });
});

it('puts it in words', () => {
  const at = (iso: string) => [textsOf('ru').common.at(when(iso, now)), textsOf('en').common.at(when(iso, now))].map((text) => text.replaceAll('\u00a0', ' '));
  expect(at('2026-12-31T19:00:00+03:00')).toEqual(['сегодня в 19:00', 'today at 19:00']);
  expect(at('2027-01-01T19:00:00+03:00')).toEqual(['завтра в 19:00', 'tomorrow at 19:00']);
  expect(at('2027-01-02T19:00:00+03:00')).toEqual(['2 января в 19:00', 'on January 2 at 19:00']);
});
