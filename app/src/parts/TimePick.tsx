import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { useT } from '@/i18n';
import { color, gap, round } from '@/theme';
import { Link, Txt } from '@/ui';

const usual = [
  ['morning', '09:00'],
  ['day', '13:00'],
  ['evening', '19:00'],
  ['night', '21:00'],
] as const;
const halves = Array.from({ length: 48 }, (_, i) => `${String((i + 12) >> 1).padStart(2, '0')}:${i % 2 ? '30' : '00'}`).map((t) => (t >= '24:00' ? `${String(Number(t.slice(0, 2)) - 24).padStart(2, '0')}${t.slice(2)}` : t));

/** When his day begins: four usual hours, or any half hour, from six in the morning on. */
export function TimePick({ value, onPick, disabled }: { value: string | null; onPick: (time: string) => void; disabled?: boolean }) {
  const t = useT().common;
  const other = value !== null && !usual.some(([, time]) => time === value);
  const [all, setAll] = useState(other);
  return (
    <View style={{ gap: gap.s }}>
      <View accessibilityRole="radiogroup" style={styles.grid}>
        {usual.map(([name, time]) => (
          <Hour key={time} time={time} label={t.dayPart[name]} on={value === time} disabled={disabled} onPick={onPick} />
        ))}
      </View>
      {all ? (
        <View accessibilityRole="radiogroup" style={styles.grid}>
          {halves.map((time) => (
            <Hour key={time} time={time} on={value === time} disabled={disabled} onPick={onPick} />
          ))}
        </View>
      ) : (
        <Link label={t.otherTime} onPress={() => setAll(true)} />
      )}
    </View>
  );
}

function Hour({ time, label, on, disabled, onPick }: { time: string; label?: string; on: boolean; disabled?: boolean; onPick: (time: string) => void }) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ checked: on, disabled: !!disabled }}
      accessibilityLabel={label ? `${label}, ${time}` : time}
      disabled={disabled}
      onPress={() => onPick(time)}
      style={({ pressed }) => [styles.hour, label ? styles.big : styles.small, { backgroundColor: on ? color.ink : color.mist }, pressed && { opacity: 0.8 }]}
    >
      {label && (
        <Txt as="small" style={{ color: on ? color.onInk : color.grey }}>
          {label}
        </Txt>
      )}
      <Txt as={label ? 'title' : 'label'} maxFontSizeMultiplier={1.2} style={[{ color: on ? color.paper : color.ink }, label !== undefined && { fontSize: 25, lineHeight: 31 }]}>
        {time}
      </Txt>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  hour: { borderRadius: round.button, flexGrow: 1 },
  big: { flexBasis: '45%', paddingHorizontal: 18, paddingVertical: 13 },
  small: { flexBasis: '22%', alignItems: 'center', justifyContent: 'center', minHeight: 48 },
});
