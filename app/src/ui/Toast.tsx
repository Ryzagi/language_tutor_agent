import { useEffect, useSyncExternalStore } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet } from 'react-native';
import Animated, { FadeInUp, FadeOut } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, gap, round } from '@/theme';

import { Txt } from './Txt';

let line: { text: string; n: number } | null = null;
let count = 0;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());

/** A short line at the top, clear of the buttons, that goes by itself: something was done, or could not be. */
export function say(text: string | null | undefined): void {
  if (!text) return;
  line = { text, n: ++count };
  AccessibilityInfo.announceForAccessibility(text);
  tell();
}

/** Takes the line away: this one if it still stands there, or without `n` any, as when he tries again what it was about. */
export function hush(n = line?.n): void {
  if (!line || line.n !== n) return;
  line = null;
  tell();
}

export function Toasts() {
  const edge = useSafeAreaInsets();
  const now = useSyncExternalStore((l) => (listeners.add(l), () => void listeners.delete(l)), () => line);
  useEffect(() => {
    if (!now) return;
    const t = setTimeout(() => hush(now.n), 2600 + now.text.length * 35);
    return () => clearTimeout(t);
  }, [now]);
  if (!now) return null;
  return (
    <Animated.View key={now.n} entering={FadeInUp.duration(180)} exiting={FadeOut.duration(140)} style={[styles.place, { top: Math.max(edge.top, gap.s) + 6 }]}>
      <Pressable onPress={() => hush(now.n)} style={styles.toast}>
        <Txt as="label" style={{ color: color.paper }}>
          {now.text}
        </Txt>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  place: { position: 'absolute', left: gap.l, right: gap.l, alignItems: 'center', pointerEvents: 'box-none' },
  toast: { backgroundColor: color.ink, borderRadius: round.button, paddingHorizontal: gap.l, paddingVertical: gap.m, maxWidth: 460, shadowColor: '#000', shadowOpacity: 0.18, shadowRadius: 14, shadowOffset: { width: 0, height: 6 }, elevation: 6 },
});
