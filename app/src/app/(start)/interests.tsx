import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { api } from '@/api';
import { useT } from '@/i18n';
import { GamesNotice } from '@/parts/GamesNotice';
import { Failed } from '@/parts/start/Failed';
import { StepScreen } from '@/parts/start/StepScreen';
import { useStart, useStep } from '@/parts/start/useStep';
import { color, gap, round } from '@/theme';
import { Button, Txt } from '@/ui';

/** What his sentences will be about: as many as he likes, one at least. */
export default function Interests() {
  const { start: t, common } = useT();
  const start = useStart();
  const { sent, failed, send } = useStep();
  // One he picked for another language may not be offered in this one: he could neither see it nor take it back.
  const [picked, setPicked] = useState(() => (start?.picked ?? []).filter((id) => start?.interests.some((i) => i.id === id)));
  if (!start) return null;
  const turn = (id: string) => setPicked((now) => (now.includes(id) ? now.filter((p) => p !== id) : [...now, id]));
  const blocks = (games: boolean) => (
    <View style={styles.flow}>
      {start.interests
        .filter((i) => i.game === games)
        .map(({ id, label }) => {
          const on = picked.includes(id);
          return (
            <Pressable
              key={id}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: on, disabled: sent !== null }}
              disabled={sent !== null}
              onPress={() => turn(id)}
              style={({ pressed }) => [styles.block, { backgroundColor: on ? color.ink : color.mist }, pressed && { opacity: 0.8 }]}
            >
              <Txt as="heading" style={{ fontSize: 17.5, color: on ? color.paper : color.ink }}>
                {label}
              </Txt>
            </Pressable>
          );
        })}
    </View>
  );
  return (
    <StepScreen
      step="interests"
      title={t.interests.title}
      note={t.interests.note}
      onBack={() => router.dismissTo('/language')}
      footer={
        <>
          <Failed text={failed} />
          <Button label={common.next} busy={sent !== null} disabled={picked.length === 0} onPress={() => send('picked', () => api.setInterests(picked))} />
        </>
      }
    >
      {blocks(false)}
      {start.interests.some((i) => i.game) && (
        <View style={{ paddingTop: gap.xl, gap: gap.m }}>
          <Txt as="heading" accessibilityRole="header">
            {t.interests.games}
          </Txt>
          {blocks(true)}
          <GamesNotice short />
        </View>
      )}
    </StepScreen>
  );
}

const styles = StyleSheet.create({
  flow: { flexDirection: 'row', flexWrap: 'wrap', gap: gap.s },
  block: { minHeight: 56, borderRadius: round.button, paddingHorizontal: 14, paddingVertical: gap.m, justifyContent: 'center' },
});
