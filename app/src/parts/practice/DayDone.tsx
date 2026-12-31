import { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';

import { useT } from '@/i18n';
import { when } from '@/i18n/when';
import { useLearner } from '@/state/app';
import { useNow } from '@/state/clock';
import { color, gap, round } from '@/theme';
import { Button, Cells, Screen, Stack, Txt } from '@/ui';
import { useReady } from '@/ui/useReady';

const BEAT = 170;

/** The day is done: its yellow cells fill one after another, and then his days in a row stand there. */
export function DayDone({ note, busy, onMore, onLeave }: { note: string | null; busy: boolean; onMore: () => void; onLeave: () => void }) {
  const t = useT();
  const d = t.practice.done;
  const { today } = useLearner();
  const now = useNow();
  const still = useReducedMotion();
  const [full, setFull] = useState(still ? today.total : 0);
  useEffect(() => {
    if (full >= today.total) return;
    const step = setTimeout(() => setFull(full + 1), full === 0 ? 420 : BEAT);
    return () => clearTimeout(step);
  }, [full, today.total]);
  const after = still ? undefined : FadeIn.delay(420 + today.total * BEAT).duration(260);
  const next = d.next(t.common.at(when(today.next_at, now)));
  const ready = useReady('done');
  const leave = () => ready() && onLeave();
  const more = () => ready() && onMore();

  if (!today.finished) {
    // Nothing to ask although the set is not done: the course is being updated, or its questions have run out.
    return (
      <Screen footer={<Button label={d.back} onPress={leave} />}>
        <View style={{ flex: 1, justifyContent: 'center', gap: gap.m }}>
          <Txt as="title">{d.nothing}</Txt>
          <Txt>{note ?? next}</Txt>
        </View>
      </Screen>
    );
  }
  return (
    <Screen
      ground="sun"
      footer={
        <Stack>
          {today.extras > 0 && <Button label={d.extras} busy={busy} onPress={more} />}
          <Button label={d.back} look={today.extras > 0 ? 'light' : 'main'} onPress={leave} />
          {today.more && today.extras === 0 && <Button label={d.more} look="light" busy={busy} onPress={more} />}
        </Stack>
      }
    >
      <View style={{ flex: 1, justifyContent: 'center', gap: gap.xl, paddingVertical: gap.xl }}>
        <View style={styles.tile}>
          <Txt as="huge" tone="paper" accessibilityRole="header">
            {d.title}
          </Txt>
          <Txt tone="onInk">{d.right(today.right, today.answered)}</Txt>
          <Cells of={today.total} full={full} on="ink" height={18} label={t.practice.progress} />
        </View>
        <Animated.View entering={after} style={{ paddingHorizontal: gap.s, gap: gap.s }}>
          {/* A record of one: his very first day. After a break he begins at one again, with a longer record. */}
          {today.streak > 0 && <Txt as="title">{today.record === 1 ? d.first : `🥵 ${d.streak(today.streak)}`}</Txt>}
          <Txt>{note ?? (today.extras > 0 ? `${d.waiting(today.extras)} ${next}` : next)}</Txt>
        </Animated.View>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  tile: { backgroundColor: color.ink, borderRadius: round.tile + 6, paddingHorizontal: gap.xl, paddingVertical: gap.xl + 4, gap: gap.xl, marginHorizontal: -6 },
});
