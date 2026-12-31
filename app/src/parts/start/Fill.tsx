import { StyleSheet, View } from 'react-native';
import Animated, { FadeInDown, useReducedMotion } from 'react-native-reanimated';

import { color, type } from '@/theme';
import { Txt } from '@/ui';

/**
 * Letters far larger than any text of the app. The phone's text size leaves them alone: they are as wide as fits. The
 * padding gives back what the tight spacing takes from the last letter, which iOS would cut off.
 */
export const giant = (size: number) => ({ ...type.huge, fontSize: size, lineHeight: Math.round(size * 1.17), letterSpacing: -size * 0.032, paddingRight: size * 0.032 }) as const;

/** The yellow gap, very large: it stands empty for a moment, and then its word comes up in it, once. */
export function Fill({ word, size, after }: { word: string; size: number; after: number }) {
  const still = useReducedMotion();
  // Capitals and digits have nothing below the line, so in the middle of the line they stand too high.
  const lower = word === word.toUpperCase() ? size * 0.09 : 0;
  return (
    <View style={[styles.gap, { borderRadius: size * 0.2, paddingHorizontal: size * 0.16 }]}>
      <Animated.View entering={still ? undefined : FadeInDown.delay(after).duration(280)}>
        <Txt maxFontSizeMultiplier={1} style={[giant(size), { top: lower }]}>
          {word}
        </Txt>
      </Animated.View>
    </View>
  );
}

const styles = StyleSheet.create({ gap: { backgroundColor: color.sun, overflow: 'hidden', alignSelf: 'flex-start' } });
