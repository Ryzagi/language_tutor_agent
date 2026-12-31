import { useCallback, useEffect, useRef } from 'react';

const BLINK = 350;

/**
 * Whether the buttons have stood there long enough to be read. They change places as `what` changes, and the second
 * tap of a double one would press a button he has not seen: "I know it" in place of "Show translation".
 */
export function useReady(what: string): () => boolean {
  const since = useRef(0);
  useEffect(() => {
    since.current = Date.now();
  }, [what]);
  return useCallback(() => Date.now() - since.current >= BLINK, []);
}
