import { Pressable, StyleSheet, Switch, View } from 'react-native';

import { color, gap } from '@/theme';
import { Txt } from '@/ui';

/** A line of the settings that is on or off. All of it can be touched, and it is read aloud as one switch. */
export function Toggle({ label, on, onChange }: { label: string; on: boolean; onChange: (on: boolean) => void }) {
  return (
    <Pressable accessibilityRole="switch" accessibilityLabel={label} accessibilityState={{ checked: on }} onPress={() => onChange(!on)} style={styles.row}>
      <Txt as="label" style={{ flex: 1 }}>
        {label}
      </Txt>
      <View pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <Switch value={on} trackColor={{ true: color.ink, false: color.line }} thumbColor={color.paper} ios_backgroundColor={color.line} />
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({ row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: gap.m, paddingVertical: gap.s } });
