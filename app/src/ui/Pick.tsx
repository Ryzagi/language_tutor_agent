import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { color, gap, round } from '@/theme';

import { Icon } from './Icon';
import { Txt } from './Txt';

type Props = {
  label: string;
  note?: string;
  on: boolean;
  onPress: () => void;
  /** Several may be chosen: a box to tick, for one who has the screen read aloud. */
  many?: boolean;
  disabled?: boolean;
  wide?: boolean;
};

/** One of several to choose from; a chosen one turns to ink, as an answer does. */
export function Pick({ label, note, on, onPress, many, disabled, wide = true }: Props) {
  return (
    <Pressable
      accessibilityRole={many ? 'checkbox' : 'radio'}
      accessibilityState={{ checked: on, disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.pick, wide && { alignSelf: 'stretch' }, { backgroundColor: on ? color.ink : color.mist }, disabled && { opacity: 0.45 }, pressed && { opacity: 0.8 }]}
    >
      <View style={{ flexShrink: 1 }}>
        <Txt as="label" style={{ fontSize: 17.5, lineHeight: 23, color: on ? color.paper : color.ink }}>
          {label}
        </Txt>
        {note && (
          <Txt as="small" style={{ color: on ? color.onInk : color.grey }}>
            {note}
          </Txt>
        )}
      </View>
    </Pressable>
  );
}

/** A line of the settings: what it is, how it stands, and a way in. */
export function Row({ label, value, onPress, children, tone = 'ink' }: { label: string; value?: string; onPress?: () => void; children?: ReactNode; tone?: 'ink' | 'miss' }) {
  const body = (
    <>
      <Txt as="label" tone={tone} style={value === undefined ? { flexShrink: 1 } : { flexShrink: 0, maxWidth: '62%' }}>
        {label}
      </Txt>
      <View style={styles.value}>
        {value !== undefined && (
          <Txt as="label" tone="grey" numberOfLines={2} style={{ flexShrink: 1, textAlign: 'right' }}>
            {value}
          </Txt>
        )}
        {children}
        {onPress && !children && <Icon name="forward" size={18} ink={color.grey} />}
      </View>
    </>
  );
  if (!onPress) return <View style={styles.row}>{body}</View>;
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [styles.row, pressed && { opacity: 0.6 }]}>
      {body}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  pick: { minHeight: 60, borderRadius: round.button, paddingHorizontal: 18, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: gap.s },
  row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: gap.m, paddingVertical: gap.s },
  value: { flexDirection: 'row', alignItems: 'center', justifyContent: 'flex-end', gap: 6, flexShrink: 1 },
});
