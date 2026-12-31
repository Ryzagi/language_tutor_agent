import { useCallback, useEffect, useRef, useState } from 'react';

import { Trouble } from '@/api';
import { useT } from '@/i18n';

import { lostSession } from './app';

/** What a failed request says to him. */
export function useSay(): (e: unknown) => string {
  const { trouble } = useT().common;
  return useCallback(
    (e) => {
      if (!(e instanceof Trouble)) return trouble.broke;
      if (e.text) return e.text;
      if (e.code === 'phone') return trouble.phone;
      if (e.code === 'offline') return trouble.offline;
      if (e.code === 'down') return trouble.down;
      if (e.code === 'slow') return trouble.slow;
      if (e.code === 'old' || e.code === 'gone' || e.code === 'expired') return trouble.old;
      return trouble.fault;
    },
    [trouble],
  );
}

export type Loaded<T> = { value: T | null; error: string | null; busy: boolean; again: () => void; put: (v: T) => void };

/**
 * Something a screen asks the server for when it opens, and again when `key` changes or `again` is called. What it
 * showed before stays until the new answer is there.
 */
export function useLoad<T>(ask: () => Promise<T>, key = ''): Loaded<T> {
  const say = useSay();
  const [round, setRound] = useState(0);
  const [end, setEnd] = useState<{ of: string; value: T | null; error: string | null }>({ of: '', value: null, error: null });
  const now = `${key} ${round}`;
  const how = useRef(ask);
  useEffect(() => {
    how.current = ask;
  });
  useEffect(() => {
    let wanted = true;
    how
      .current()
      .then((value) => wanted && setEnd({ of: now, value, error: null }))
      .catch((e) => wanted && !lostSession(e) && setEnd((last) => ({ ...last, of: now, error: say(e) })));
    return () => {
      wanted = false;
    };
  }, [now, say]);
  return {
    value: end.value,
    error: end.error,
    busy: end.of !== now,
    again: useCallback(() => setRound((n) => n + 1), []),
    put: useCallback((value: T) => setEnd((last) => ({ ...last, value })), []),
  };
}
