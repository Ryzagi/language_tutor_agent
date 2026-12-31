import { router } from 'expo-router';
import { useCallback } from 'react';

import { api } from '@/api';
import type { ActResponse } from '@/api/types';
import { say as tell } from '@/ui/Toast';

import { heard, keep, load, lostSession, take } from './app';
import { useSay } from './load';

/**
 * A tap on one of the coach's buttons outside a question: says what came of it, and opens the question or the test it
 * brought, which the server keeps open until it is answered. Null when the tap did not get through.
 */
export function useAct(): (act: string) => Promise<ActResponse | null> {
  const why = useSay();
  return useCallback(
    async (act) => {
      try {
        const brought = await api.act(act);
        // With a line it is not what he asked for, but what he has to answer first.
        if (!brought.question || !brought.toast) heard(act);
        keep(brought.cards);
        take({ me: brought.me, today: brought.today });
        tell(brought.toast);
        if (brought.question) router.navigate(brought.toast ? { pathname: '/practice', params: { then: act } } : '/practice');
        else if (brought.test) router.navigate('/settings/test');
        // The offers that still stand, and themes that began or ended with this tap.
        void load();
        return brought;
      } catch (e) {
        if (!lostSession(e)) tell(why(e));
        return null;
      }
    },
    [why],
  );
}
