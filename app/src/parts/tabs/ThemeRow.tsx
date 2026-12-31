import { Pressable, StyleSheet, View } from 'react-native';

import type { ThemeBar, ThemeCell } from '@/api/types';
import { useT } from '@/i18n';
import { color, gap } from '@/theme';
import { Cells, Icon, Txt } from '@/ui';

/** A theme he practises, with its steps to learned. */
export function ThemeProgress({ theme, on = 'paper', onPress }: { theme: ThemeBar; on?: 'paper' | 'sun'; onPress: () => void }) {
  const { common, tabs } = useT();
  const { title, counter, top } = theme;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title}, ${common.outOf(counter, top)}`}
      accessibilityHint={tabs.openRule}
      onPress={onPress}
      style={({ pressed }) => [styles.progress, pressed && { opacity: 0.5 }]}
    >
      <View style={styles.names}>
        <Txt as="label" style={{ flex: 1 }}>
          {title}
        </Txt>
        <Txt as="label">
          {counter}/{top}
        </Txt>
        {/* In the plan it stands above names that open the same way and show it. */}
        {on === 'paper' && <Icon name="forward" size={18} ink={color.grey} />}
      </View>
      <Cells of={top} full={counter} on={on} />
    </Pressable>
  );
}

/** What each state of a theme looks like in the block of the level, and in the list below it. */
export const cellColor: Record<ThemeCell['state'], string> = {
  passed: color.ink,
  known: color.ink,
  active: color.sun,
  paused: color.mist,
  next: color.mist,
  ahead: color.mist,
};

/** A theme by its name alone. `state` puts its cell of the level's block beside it. */
export function ThemeName({ title, state, onPress }: { title: string; state?: ThemeCell['state']; onPress: () => void }) {
  const { plan } = useT().tabs;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={state ? `${title}, ${plan.state[state]}` : title}
      onPress={onPress}
      style={({ pressed }) => [styles.name, pressed && { opacity: 0.5 }]}
    >
      {state && <View style={[styles.dot, { backgroundColor: cellColor[state] }]} />}
      <Txt as="label" style={{ flex: 1 }}>
        {title}
      </Txt>
      <Icon name="forward" size={18} ink={color.grey} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  progress: { gap: gap.s, paddingVertical: gap.s },
  names: { flexDirection: 'row', gap: gap.s, alignItems: 'center' },
  name: { flexDirection: 'row', alignItems: 'center', gap: gap.m, minHeight: 48, paddingVertical: gap.s },
  dot: { width: 16, height: 16, borderRadius: 5 },
});
