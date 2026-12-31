import { Redirect, useLocalSearchParams } from 'expo-router';
import { useEffect, type ReactNode } from 'react';

import { api } from '@/api';
import { LevelTest } from '@/parts/LevelTest';
import { About } from '@/parts/mine/settings/About';
import { Delete } from '@/parts/mine/settings/Delete';
import { back } from '@/parts/mine/settings/Frame';
import { Interests } from '@/parts/mine/settings/Interests';
import { Language } from '@/parts/mine/settings/Language';
import { Level } from '@/parts/mine/settings/Level';
import { Questions } from '@/parts/mine/settings/Questions';
import { Time } from '@/parts/mine/settings/Time';
import { load } from '@/state/app';

const screens: Record<string, () => ReactNode> = {
  questions: () => <Questions />,
  time: () => <Time />,
  interests: () => <Interests />,
  level: () => <Level />,
  test: () => <Test />,
  explain: () => <Language of="explain" />,
  app: () => <Language of="ui" />,
  delete: () => <Delete />,
  about: () => <About />,
};

/** /settings/<what>: one setting. A name there is no screen for goes back to the profile. */
export default function Setting() {
  const { what } = useLocalSearchParams<{ what: string }>();
  return Object.hasOwn(screens, what) ? screens[what]!() : <Redirect href="/profile" />;
}

function Test() {
  // However he leaves it, by an iPhone's swipe too: he may be of another level now.
  useEffect(() => () => void load(), []);
  return <LevelTest begin={api.test} onEnd={back} onLeave={back} />;
}
