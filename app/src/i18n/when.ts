/** The server writes a moment with the learner's own offset, so its clock part is what his clock will show then. */
export type When = { clock: string; day: 'today' | 'tomorrow' | 'later'; month: number; date: number };

/** `now` comes from `useNow`, so that what is drawn of it does not grow old on the screen. */
export function when(iso: string, now: number): When {
  const [, sign, hours, minutes] = /([+-])(\d\d):?(\d\d)$/.exec(iso) ?? [];
  const shift = (sign === '-' ? -1 : 1) * (Number(hours ?? 0) * 60 + Number(minutes ?? 0)) * 60_000;
  const here = new Date(now + shift).toISOString().slice(0, 10);
  const days = Math.round((Date.parse(iso.slice(0, 10)) - Date.parse(here)) / 86_400_000);
  return {
    clock: iso.slice(11, 16),
    day: days <= 0 ? 'today' : days === 1 ? 'tomorrow' : 'later',
    month: Number(iso.slice(5, 7)),
    date: Number(iso.slice(8, 10)),
  };
}
