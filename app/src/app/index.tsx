import { router } from 'expo-router';
import { useEffect } from 'react';

import { place, useApp } from '@/state/app';

/** The door: from here he is taken to where he left off. */
export default function Index() {
  const to = useApp(place);
  useEffect(() => {
    // A moment later: while a screen that has closed to him is still being taken away, going on from here is lost.
    const t = setTimeout(() => router.replace(to), 0);
    return () => clearTimeout(t);
  }, [to]);
  return null;
}
