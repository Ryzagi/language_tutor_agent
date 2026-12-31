import { router, Stack, usePathname, type ErrorBoundaryProps } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { AppState, LogBox, StyleSheet, View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { useT } from '@/i18n';
import { renew } from '@/reminders';
import { begun, freshen, open, useApp } from '@/state/app';
import { color } from '@/theme';
import { Button, Screen, Toasts, Txt, Wait } from '@/ui';

void SplashScreen.preventAutoHideAsync();

// React Native's own, in development only: its bar would cover the button at the bottom.
LogBox.ignoreLogs(['onAnimatedValueUpdate']);

/** How long the splash may stand there without a sign of life. */
const PATIENCE = 3000;

/** In place of everything, when a screen could not be drawn: without it the app would close and not say why. */
export function ErrorBoundary({ retry }: ErrorBoundaryProps) {
  const t = useT().common;
  return (
    <Screen ground="sun" footer={<Button label={t.retry} onPress={() => void retry()} />}>
      <View style={{ flex: 1, justifyContent: 'center' }}>
        <Txt as="title">{t.trouble.broke}</Txt>
      </View>
    </Screen>
  );
}

/** Which screens there are for him now: before he is known, during the start, and after it. */
export default function Root() {
  const phase = useApp((s) => s.phase);
  const step = useApp((s) => s.home?.step ?? null);
  const first = useApp((s) => s.first);
  const path = usePathname();
  const me = useApp((s) => s.home?.me ?? null);
  const today = useApp((s) => s.home?.today ?? null);
  const { reminder } = useT().common;
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    void open();
    const back = AppState.addEventListener('change', (now) => now === 'active' && void freshen(true));
    return () => back.remove();
  }, []);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), PATIENCE);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    if (phase !== 'opening' || slow) SplashScreen.hide();
  }, [phase, slow]);

  const inside = phase === 'in';
  const learning = inside && step === 'done';
  const broken = phase === 'broken' || phase === 'outdated';
  /** Where he goes when the screen he is on closes to him; `index` knows the step of a start left half way. */
  const door = learning ? '(tabs)' : phase === 'out' ? 'welcome' : broken ? 'trouble' : step === 'language' ? '(start)' : 'index';

  // Only once he has arrived: a push while the start is still being taken away would be lost.
  useEffect(() => {
    if (!first || path !== '/today') return;
    router.push('/practice');
    // Once they stand open. Not taken back with this effect: the path changes long before that.
    setTimeout(begun, 700);
  }, [first, path]);

  // Whenever his day is known anew: a finished one needs no reminder, a new time moves them all.
  useEffect(() => {
    if (me && today) renew(me, today, reminder).catch(() => undefined);
  }, [me, today, reminder]);

  if (phase === 'opening') {
    if (!slow) return null;
    return (
      <Screen ground="sun">
        <Wait on="sun" load={{ busy: true, error: null, again: () => undefined }} />
      </Screen>
    );
  }
  return (
    <SafeAreaProvider>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: color.paper } }}>
        <Stack.Protected guard={learning} redirectTo={door}>
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="practice" options={{ animation: 'slide_from_bottom', gestureEnabled: false }} />
          <Stack.Screen name="ready" options={{ gestureEnabled: false }} />
          <Stack.Screen name="review" options={{ animation: 'slide_from_bottom' }} />
          <Stack.Screen name="settings/[what]" />
        </Stack.Protected>
        <Stack.Protected guard={inside && !learning} redirectTo={door}>
          <Stack.Screen name="(start)" />
        </Stack.Protected>
        <Stack.Protected guard={phase === 'out'} redirectTo={door}>
          <Stack.Screen name="welcome" options={{ animation: 'none' }} />
          <Stack.Screen name="code" />
        </Stack.Protected>
        <Stack.Protected guard={broken} redirectTo={door}>
          <Stack.Screen name="trouble" options={{ animation: 'fade' }} />
        </Stack.Protected>
        {/* In the colour of the splash, which it follows for a moment. */}
        <Stack.Screen name="index" options={{ animation: 'none', contentStyle: { backgroundColor: color.sun } }} />
      </Stack>
      {/* Until then nothing can be touched: a second tap on the last button of the start would land on a tab and close his questions. */}
      {first && <View collapsable={false} style={StyleSheet.absoluteFill} />}
      <Toasts />
    </SafeAreaProvider>
  );
}
