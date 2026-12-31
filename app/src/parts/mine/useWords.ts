import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '@/api';
import type { Words } from '@/api/types';
import { lostSession } from '@/state/app';
import { useSay } from '@/state/load';
import { say } from '@/ui';

type Shown = Words & { page: number };

/**
 * His words, a page at a time. They are asked for again when he comes back to the screen and `key` has changed in the
 * meantime: he has answered a question, which may have brought a word, or reviewed some.
 */
export function useWords(key: string) {
  const why = useSay();
  const [shown, setShown] = useState<Shown | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const had = useRef<string | null>(null);
  const run = useRef(0);
  /** He came to the end of the list while an answer was on its way. The list tells of its end only once. */
  const wish = useRef(false);

  const ask = useCallback(
    async (page: number, of: string) => {
      const mine = ++run.current;
      setBusy(true);
      try {
        const got = await api.words(page);
        if (mine !== run.current) return;
        if (page === 0) had.current = of;
        // A new word moves the others down a place, so one of them may come twice.
        setShown((last) => {
          const before = page && last ? last.words : [];
          return { ...got, page, words: [...before, ...got.words.filter((w) => !before.some((b) => b.id === w.id))] };
        });
        setError(null);
      } catch (e) {
        if (mine !== run.current || lostSession(e)) return;
        setError(why(e));
        // The list on the screen is an old one, and nothing else there would say so.
        if (page === 0 && had.current !== null) say(why(e));
      } finally {
        if (mine === run.current) setBusy(false);
      }
    },
    [why],
  );

  useFocusEffect(
    useCallback(() => {
      if (had.current !== key) void ask(0, key);
    }, [ask, key]),
  );

  const more = useCallback(() => {
    wish.current = busy;
    if (shown && !busy && shown.page + 1 < shown.pages) void ask(shown.page + 1, key);
  }, [ask, busy, key, shown]);
  useEffect(() => {
    if (wish.current && !busy && !error) more();
  }, [busy, error, more]);
  return { shown, error, busy, again: () => void ask(0, key), more };
}
