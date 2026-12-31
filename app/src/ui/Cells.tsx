import { View } from 'react-native';

import { color, round } from '@/theme';

type Props = {
  of: number;
  full: number;
  /** The cells that were filled last, shown in the colour of a right answer. */
  fresh?: number;
  /** The one he is at. */
  at?: number;
  height?: number;
  on?: 'paper' | 'sun' | 'ink' | 'pale';
  label?: string;
};

/** On ink, what is still to come is the yellow gap, and what is behind him is filled in white. */
const empty = { paper: color.mist, sun: 'rgba(23,24,29,0.16)', ink: color.sun, pale: 'rgba(23,24,29,0.13)' } as const;

/** How far along something is, one cell for each step: a day's questions, or the fifteen steps of a theme. */
export function Cells({ of, full, fresh = 0, at, height = 9, on = 'paper', label }: Props) {
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={{ min: 0, max: of, now: full }}
      style={{ flexDirection: 'row', gap: of > 10 ? 3 : 6 }}
    >
      {Array.from({ length: of }, (_, i) => {
        const filled = on === 'ink' ? color.paper : color.ink;
        const ground = i < full - fresh ? filled : i < full ? color.right : i === at ? color.sun : empty[on];
        return <View key={i} style={{ flex: 1, height, borderRadius: Math.min(round.cell, height / 3), backgroundColor: ground }} />;
      })}
    </View>
  );
}
