import { Pressable, StyleSheet, View } from 'react-native';
import Animated, { FadeIn, LinearTransition, useReducedMotion } from 'react-native-reanimated';

import { useT } from '@/i18n';
import { color } from '@/theme';
import { Txt } from '@/ui';

type Props = { tiles: string[]; put: number[]; lang: string; disabled: boolean };

/** The words he has put, in his order, inside the yellow block. A touch takes one back. */
export function Put({ tiles, put, lang, disabled, hint, onTake }: Props & { hint: string; onTake: (tile: number) => void }) {
  const t = useT().practice;
  const still = useReducedMotion();
  if (put.length === 0) {
    return (
      <Txt as="label" tone="onSun" style={{ paddingHorizontal: 5, paddingVertical: 11 }}>
        {hint}
      </Txt>
    );
  }
  return (
    <View style={styles.row}>
      {put.map((n) => (
        <Animated.View key={n} entering={still ? undefined : FadeIn.duration(120)} layout={still ? undefined : LinearTransition.duration(160)}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={tiles[n]}
            accessibilityLanguage={lang}
            accessibilityHint={t.takeBack}
            disabled={disabled}
            onPress={() => onTake(n)}
            style={({ pressed }) => [styles.tile, { backgroundColor: color.paper }, pressed && { opacity: 0.6 }]}
          >
            <Word text={tiles[n]!} />
          </Pressable>
        </Animated.View>
      ))}
    </View>
  );
}

/** The words still to put. One that was put leaves its place empty, so that the others stay where they are. */
export function Pool({ tiles, put, lang, disabled, onPut }: Props & { onPut: (tile: number) => void }) {
  return (
    <View style={[styles.row, { justifyContent: 'center' }]}>
      {tiles.map((text, n) => {
        const gone = put.includes(n);
        return (
          <Pressable
            key={n}
            accessibilityRole="button"
            accessibilityLabel={text}
            accessibilityLanguage={lang}
            accessibilityElementsHidden={gone}
            importantForAccessibility={gone ? 'no-hide-descendants' : 'yes'}
            disabled={disabled || gone}
            onPress={() => onPut(n)}
            style={({ pressed }) => [styles.tile, { backgroundColor: pressed ? color.ink : color.mist }, gone && { opacity: 0.45 }]}
          >
            {({ pressed }) => <Word text={text} tone={pressed ? color.paper : color.ink} hidden={gone} />}
          </Pressable>
        );
      })}
    </View>
  );
}

const Word = ({ text, tone = color.ink, hidden }: { text: string; tone?: string; hidden?: boolean }) => (
  <Txt as="heading" style={{ fontWeight: '600', fontSize: 18.5, letterSpacing: -0.2, color: tone, opacity: hidden ? 0 : 1 }}>
    {text}
  </Txt>
);

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  tile: { minHeight: 46, minWidth: 46, borderRadius: 13, paddingHorizontal: 14, paddingVertical: 9, alignItems: 'center', justifyContent: 'center' },
});
