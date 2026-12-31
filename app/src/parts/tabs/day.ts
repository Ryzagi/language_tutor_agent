import type { Today } from '@/api/types';

/** Where he is in his day, which decides what the first screen offers him. */
export type Day = 'paused' | 'fresh' | 'begun' | 'settings' | 'extras' | 'done';

export function dayOf(paused: boolean, today: Pick<Today, 'finished' | 'done' | 'settings_due' | 'extras'>): Day {
  if (paused) return 'paused';
  if (!today.finished) return today.done > 0 ? 'begun' : 'fresh';
  if (today.settings_due) return 'settings';
  return today.extras > 0 ? 'extras' : 'done';
}
