import { useRef, useState } from 'react';
import { AccessibilityInfo } from 'react-native';

import { api } from '@/api';
import type { SettingsRequest } from '@/api/types';
import { lostSession, take } from '@/state/app';
import { useSay } from '@/state/load';
import { hush, say } from '@/ui';

/**
 * Saves a setting. `wanted` is what he has just chosen, to be shown at once; it goes when the server has answered, and
 * what the server says of him is shown again. Another choice made meanwhile is sent after the first, never beside it.
 */
export function useSave() {
  const why = useSay();
  const [wanted, setWanted] = useState<SettingsRequest>({});
  const waiting = useRef<SettingsRequest | null>(null);
  const going = useRef(false);

  const save = async (body: SettingsRequest): Promise<boolean> => {
    setWanted((now) => ({ ...now, ...body }));
    waiting.current = { ...waiting.current, ...body };
    if (going.current) return false;
    going.current = true;
    hush();
    try {
      while (waiting.current) {
        const next: SettingsRequest = waiting.current;
        waiting.current = null;
        const { me, today, toast } = await api.settings(next);
        take({ me, today });
        // The screen shows what has changed, so the server's line about it is only read aloud.
        if (!waiting.current && toast) AccessibilityInfo.announceForAccessibility(toast);
      }
      return true;
    } catch (e) {
      waiting.current = null;
      if (!lostSession(e)) say(why(e));
      return false;
    } finally {
      going.current = false;
      setWanted({});
    }
  };
  return { wanted, save, busy: Object.keys(wanted).length > 0 };
}
