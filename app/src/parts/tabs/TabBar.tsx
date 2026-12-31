import type { BottomTabBarProps } from 'expo-router/js-tabs';
import { Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useT } from '@/i18n';
import { color, gap, round } from '@/theme';
import { Fade, Txt } from '@/ui';

/** Four words on the ground of the screen above them, the chosen one on ink. */
export function TabBar({ state, navigateToTab }: Pick<BottomTabBarProps, 'state' | 'navigateToTab'>) {
  const names = useT().tabs.bar;
  const edge = useSafeAreaInsets();
  const sun = state.routes[state.index]?.name === 'today';
  const ground = sun ? color.sun : color.paper;
  return (
    <View accessibilityRole="tablist" style={[styles.bar, { paddingBottom: Math.max(edge.bottom, gap.s), backgroundColor: ground }]}>
      <Fade ground={ground} />
      {state.routes.map((route, i) => {
        const on = i === state.index;
        return (
          <Pressable
            key={route.key}
            accessibilityRole="tab"
            accessibilityState={{ selected: on }}
            onPress={() => !on && navigateToTab(route.key)}
            style={({ pressed }) => [styles.tab, on && { backgroundColor: color.ink }, pressed && !on && { opacity: 0.5 }]}
          >
            {/* Four words share one line, so they grow less than the rest of the text. */}
            <Txt as="label" maxFontSizeMultiplier={1.1} numberOfLines={1} style={{ color: on ? color.paper : sun ? color.onSun : color.grey }}>
              {names[route.name as keyof typeof names]}
            </Txt>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: gap.side - 8, paddingTop: gap.s },
  tab: { minHeight: 46, borderRadius: round.button, paddingHorizontal: 14, justifyContent: 'center' },
});
