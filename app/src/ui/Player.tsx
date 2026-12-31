import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { Sound } from '@/sound/useSound';
import { color, gap, round } from '@/theme';

import { Icon } from './Icon';
import { Txt } from './Txt';

const BARS = 38;

/** A drawing that is always the same for one recording. It is not measured from the sound. */
function shape(seed: string): number[] {
  let h = 7;
  for (const c of seed) h = (h * 31 + c.charCodeAt(0)) % 9973;
  return Array.from({ length: BARS }, (_, i) => {
    const edge = i < 2 || i > BARS - 3 ? 0.35 : 1;
    return 0.18 + 0.82 * Math.abs(Math.sin(i * 1.7 + h) * Math.sin(i * 0.43 + h * 2)) * edge;
  });
}

type Props = { sound: Sound; seed: string; label: string; failed: string; size?: 'big' | 'small'; ground?: 'paper' | 'pale' };

/** A recording: a button, and how far along it is. */
export function Player({ sound, seed, label, failed, size = 'small', ground = 'paper' }: Props) {
  const big = size === 'big';
  const side = big ? 72 : 48;
  if (sound.state === 'failed') return <Txt as="small" tone="grey">{failed}</Txt>;
  const rest = ground === 'pale' ? 'rgba(23,24,29,0.2)' : '#c3c8d0';
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ busy: sound.state === 'loading' }}
      disabled={sound.state === 'loading'}
      onPress={sound.toggle}
      style={({ pressed }) => [styles.row, pressed && { opacity: 0.8 }]}
    >
      <View style={[styles.button, { width: side, height: side, borderRadius: big ? 24 : 16 }]}>
        {sound.state === 'loading' ? (
          <ActivityIndicator color={color.sun} />
        ) : (
          <Icon name={sound.state === 'playing' ? 'pause' : 'play'} size={big ? 32 : 22} ink={color.sun} />
        )}
      </View>
      <View style={[styles.bars, { height: big ? 46 : 30 }]}>
        {shape(seed).map((h, i) => (
          <View key={i} style={{ flex: 1, height: `${h * 100}%`, borderRadius: 2, backgroundColor: i / BARS < sound.at ? color.ink : rest }} />
        ))}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: gap.m },
  button: { backgroundColor: color.ink, alignItems: 'center', justifyContent: 'center', borderRadius: round.button },
  bars: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 3 },
});
