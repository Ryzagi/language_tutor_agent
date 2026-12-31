import { View } from 'react-native';

import { useT } from '@/i18n';
import { Pick } from '@/ui';

const numbers = [1, 3, 5, 10] as const;
export type Pace = (typeof numbers)[number];

/** How many questions a day, and what each number means for new themes. */
export function PacePick({ value, onPick, disabled }: { value: number | null; onPick: (n: Pace) => void; disabled?: boolean }) {
  const t = useT().common;
  return (
    <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
      {numbers.map((n) => (
        <Pick key={n} label={t.questions(n)} note={t.pace[n]} on={value === n} disabled={disabled} onPress={() => onPick(n)} />
      ))}
    </View>
  );
}
