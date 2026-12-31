import { useCallback, useEffect, useRef, useState } from 'react';

import { api, Trouble } from '@/api';
import type { Word } from '@/api/types';
import { useT } from '@/i18n';
import { lostSession, take } from '@/state/app';
import { say } from '@/ui';

type Answer = { word: Word; known: boolean };

/**
 * His answers on the way to the server, one after another and behind his back. One that did not get through waits here
 * and goes with the next, or when he asks for it at the end; if he leaves before that, he is told.
 */
export function useOutbox() {
  const t = useT().mine.review;
  const box = useRef<Answer[]>([]);
  const words = useRef(t);
  const sending = useRef(false);
  const here = useRef(true);
  /** Of this trouble, so that a review without a connection does not say it with every word. */
  const told = useRef(false);
  /** The last word is answered: the end of the review shows what is stuck, and no line has to. */
  const ended = useRef(false);
  const [busy, setBusy] = useState(false);
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    words.current = t;
  }, [t]);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      if (box.current.length && !sending.current) say(words.current.left(box.current.length));
    };
  }, []);

  const flush = useCallback(async () => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    let failed = false;
    while (box.current[0] && !failed) {
      const { word, known } = box.current[0];
      try {
        const { due } = await api.reviewWord(word.id, word.due_day, known);
        take({ words_due: due });
        box.current.shift();
        told.current = false;
      } catch (e) {
        if (lostSession(e)) box.current = [];
        // The word is gone, or this review has been counted already: there is nothing left to save.
        else if (e instanceof Trouble && [404, 409, 410].includes(e.status)) box.current.shift();
        else failed = true;
      }
    }
    sending.current = false;
    setBusy(false);
    setStuck(failed);
    if (!failed) return;
    if (!here.current) say(words.current.left(box.current.length));
    else if (!told.current && !ended.current) say(words.current.unsaved);
    told.current = true;
  }, []);

  /** `last` when no other word follows. */
  const send = (word: Word, known: boolean, last: boolean) => {
    box.current.push({ word, known });
    ended.current = last;
    setStuck(false);
    void flush();
  };
  return { busy, stuck, send, again: () => void flush() };
}
