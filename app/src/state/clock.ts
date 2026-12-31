/**
 * The time now, for what is drawn from it. A component takes it from here and never looks at the clock itself: React's
 * compiler keeps what was drawn until something it was drawn from changes, and "tomorrow at 19:00" would still stand
 * there tomorrow.
 */
import { useSyncExternalStore } from 'react';
import { AppState } from 'react-native';

const MINUTE = 60_000;

/** As each minute begins, when the clocks on the screen change, and when he comes back: no timer runs while he is away. */
function subscribe(tell: () => void): () => void {
  let timer: ReturnType<typeof setTimeout>;
  const wait = () => {
    timer = setTimeout(() => {
      tell();
      wait();
    }, MINUTE - (Date.now() % MINUTE));
  };
  wait();
  const back = AppState.addEventListener('change', (state) => state === 'active' && tell());
  return () => {
    clearTimeout(timer);
    back.remove();
  };
}

/** The minute that has begun. The component draws again with each new one. */
export const useNow = (): number => useSyncExternalStore(subscribe, () => Math.floor(Date.now() / MINUTE) * MINUTE);
