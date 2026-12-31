import { Pressable, StyleSheet, View } from 'react-native';

import type { ThemeCell } from '@/api/types';
import { useT } from '@/i18n';
import { round } from '@/theme';

import { cellColor } from './ThemeRow';

/** His level as one block, a cell for each theme in its order: it fills as he learns. */
export function LevelBlock({ themes, onOpen }: { themes: ThemeCell[]; onOpen: (theme: ThemeCell) => void }) {
  const { state } = useT().tabs.plan;
  return (
    <View style={styles.block}>
      {themes.map((theme) => (
        // The space between two cells belongs to them, so that a finger finds each.
        <Pressable
          key={theme.id}
          accessibilityRole="button"
          accessibilityLabel={`${theme.title}, ${state[theme.state]}`}
          onPress={() => onOpen(theme)}
          style={({ pressed }) => [styles.place, pressed && { opacity: 0.5 }]}
        >
          <View style={[styles.cell, { backgroundColor: cellColor[theme.state] }]} />
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  // Wider than the text around it: eight cells in a row are then 44 points each on the narrowest phone.
  block: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -11 },
  // Not quite an eighth: on some widths eight whole eighths round to more than the row, and the last one falls out of it.
  place: { width: '12.49%', aspectRatio: 1, padding: 3 },
  cell: { flex: 1, borderRadius: round.block },
});
