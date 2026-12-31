import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { api } from '@/api';
import { useT } from '@/i18n';
import { Failed } from '@/parts/start/Failed';
import { StepScreen } from '@/parts/start/StepScreen';
import { useStart, useStep } from '@/parts/start/useStep';
import { color, gap, round } from '@/theme';
import { Button, Cells, Icon, Txt } from '@/ui';

/** Where to begin: from nothing, at a level he names, or where the test puts him. */
export default function Level() {
  const t = useT().start.level;
  const start = useStart();
  const { sent, failed, send } = useStep();
  const [naming, setNaming] = useState(false);
  if (!start) return null;
  const choose = (level: string) => send(level, () => api.setLevel(level));
  const wait = sent !== null;
  // A1 to C1 stand in one line, the longer names of the Chinese levels three by three.
  const across = start.levels.some((l) => l.label.length > 2) ? 3 : Math.max(5, start.levels.length);
  return (
    <StepScreen step="level" title={t.title(start.language ?? '')} note={t.note} onBack={() => router.dismissTo('/interests')}>
      <View style={{ gap: 10 }}>
        <Way label={t.zero} on={sent === 'zero'} disabled={wait} onPress={() => choose('zero')}>
          {sent === 'zero' && <ActivityIndicator color={color.paper} />}
        </Way>
        {start.levels.length > 0 && (
          <Way label={t.know} expanded={naming} disabled={wait} onPress={() => setNaming(!naming)}>
            <View style={naming && { transform: [{ rotate: '180deg' }] }}>
              <Icon name="down" size={20} />
            </View>
          </Way>
        )}
        {naming && (
          <View style={styles.levels}>
            {start.levels.map(({ code, label }) => (
              <View key={code} style={{ width: `${Math.floor(1000 / across) / 10}%`, padding: gap.s / 2 }}>
                <Way label={label} on={sent === code} disabled={wait} onPress={() => choose(code)} small />
              </View>
            ))}
          </View>
        )}
        <Failed text={failed} />
      </View>
      {start.test > 0 && (
        <View style={styles.bottom}>
          <View style={styles.tile}>
            <View style={{ gap: gap.xs }}>
              <Txt as="title" style={{ color: color.paper }}>
                {t.unsure}
              </Txt>
              <Txt tone="onInk">{t.test(start.test)}</Txt>
            </View>
            <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
              <Cells of={start.test} full={0} height={12} on="ink" />
            </View>
            <Button label={t.take} look="light" disabled={wait} onPress={() => router.push('/test')} />
          </View>
        </View>
      )}
    </StepScreen>
  );
}

type WayProps = { label: string; onPress: () => void; disabled: boolean; on?: boolean; expanded?: boolean; small?: boolean; children?: React.ReactNode };

function Way({ label, onPress, disabled, on = false, expanded, small, children }: WayProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ expanded, disabled, busy: on }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.way, small && styles.small, { backgroundColor: on ? color.ink : color.mist }, pressed && { opacity: 0.8 }]}
    >
      <Txt as="heading" style={{ flexShrink: 1, color: on ? color.paper : color.ink }}>
        {label}
      </Txt>
      {children}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  way: { minHeight: 64, borderRadius: round.button, paddingHorizontal: 20, paddingVertical: gap.m, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: gap.s },
  levels: { flexDirection: 'row', flexWrap: 'wrap', margin: -gap.s / 2 },
  small: { minHeight: 56, paddingHorizontal: gap.xs, justifyContent: 'center' },
  bottom: { flexGrow: 1, justifyContent: 'flex-end', paddingTop: gap.xl },
  tile: { backgroundColor: color.ink, borderRadius: round.tile, padding: gap.xl, marginHorizontal: -8, gap: gap.l + 2 },
});
