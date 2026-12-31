import { router } from 'expo-router';

import { api } from '@/api';
import { LevelTest } from '@/parts/LevelTest';
import { lostSession, takeHome } from '@/state/app';
import { useSay } from '@/state/load';
import { say } from '@/ui';

/** The level test as the last step of the start: his result ends it. */
export default function Test() {
  const why = useSay();
  const end = async () => {
    try {
      takeHome(await api.home(false), true);
    } catch (e) {
      if (!lostSession(e)) say(why(e));
    }
  };
  return <LevelTest begin={api.test} onEnd={end} onLeave={() => router.dismissTo('/level')} />;
}
