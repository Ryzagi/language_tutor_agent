import type { ReactNode } from 'react';
import { StyleSheet } from 'react-native';
import Animated, { FadeIn, LinearTransition, useReducedMotion } from 'react-native-reanimated';

import { color } from '@/theme';
import { Sentence } from '@/ui';
import { sizeFor } from '@/ui/words';

/**
 * The place the answer goes when all of it is missing: a reply, a translation, a sentence to build. The same yellow
 * block as the gap in a sentence, on a line of its own.
 */
export function Blank({ filled, lang, children, tall }: { filled: string | null; lang?: string; children?: ReactNode; tall?: boolean }) {
  const still = useReducedMotion();
  return (
    <Animated.View layout={still ? undefined : LinearTransition.duration(220)} style={[styles.block, tall && filled === null && styles.tall]}>
      {filled === null ? (
        children
      ) : (
        <Animated.View entering={still ? undefined : FadeIn.delay(150).duration(170)}>
          <Sentence text={filled} lang={lang} size={Math.min(sizeFor(filled), 24)} />
        </Animated.View>
      )}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  block: { backgroundColor: color.sun, borderRadius: 16, minHeight: 50, paddingHorizontal: 14, paddingVertical: 9, justifyContent: 'center', overflow: 'hidden' },
  tall: { minHeight: 118, paddingHorizontal: 9, justifyContent: 'flex-start' },
});
