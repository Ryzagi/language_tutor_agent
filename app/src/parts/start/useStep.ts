import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';

import type { Home, Start } from '@/api/types';
import { lostSession, takeHome, useApp } from '@/state/app';
import { useSay } from '@/state/load';

/** What the start offers. The last of it stays while these screens are taken away at its end. */
export function useStart(): Start | null {
  const start = useApp((s) => s.home?.start ?? null);
  const [last, setLast] = useState(start);
  if (start && start !== last) setLast(start);
  return start ?? last;
}

/** Sends what he chose and goes on to the step the server names. `sent` is the choice that is on its way, `failed` why it did not get through. */
export function useStep(): { sent: string | null; failed: string | null; send: (choice: string, ask: () => Promise<Home>) => void } {
  const why = useSay();
  const [sent, setSent] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const here = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const send = async (choice: string, ask: () => Promise<Home>) => {
    setSent(choice);
    setFailed(null);
    try {
      const home = await ask();
      const done = home.step === 'done';
      takeHome(home, done);
      // At the end the layout opens his questions; until it has, nothing here can be chosen again.
      if (done) return;
      // He may have gone back meanwhile, and then he stays there.
      if (here.current) router.push(`/${home.step as Exclude<Home['step'], 'done'>}`);
    } catch (e) {
      if (!lostSession(e)) setFailed(why(e));
    }
    setSent(null);
  };
  return { sent, failed, send: (choice, ask) => void send(choice, ask) };
}
