import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Alert, Pressable, StyleSheet, View } from 'react-native';

import { api } from '@/api';
import type { Today } from '@/api/types';
import { useT } from '@/i18n';
import { when } from '@/i18n/when';
import { Toggle } from '@/parts/mine/Toggle';
import { useReminders } from '@/parts/mine/useReminders';
import { useSave } from '@/parts/mine/useSave';
import { StreakSheet } from '@/parts/tabs/Streak';
import { forget, useLearner } from '@/state/app';
import { useNow } from '@/state/clock';
import { color, gap, round } from '@/theme';
import { Button, Icon, Row, Screen, Sentence, Txt } from '@/ui';

// `navigate`: a second tap finds the setting open and does not open another over it.
const go = (what: string) => () => router.navigate(`/settings/${what}`);

/** What he learns and at which level, his days in a row, and everything that can be set. */
export default function ProfileTab() {
  const { common, mine } = useT();
  const t = mine.profile;
  const { me, today } = useLearner();
  const { wanted, save } = useSave();
  const reminders = useReminders();
  const [leaving, setLeaving] = useState(false);
  const now = useNow();

  const paused = wanted.paused ?? me.paused;
  const picked = me.interests_offered.filter((i) => me.interests.includes(i.id)).map((i) => i.label);

  const resume = () => void save({ paused: false });
  const ask = (title: string, body: string, label: string, onPress: () => void) =>
    Alert.alert(title, body, [{ text: common.cancel, style: 'cancel' }, { text: label, onPress }], { cancelable: true });
  const pause = () => ask(t.pauseAsk, t.pauseBody, t.pause, () => void save({ paused: true }));
  const leave = async () => {
    setLeaving(true);
    // Without the server's word too: what matters to him is that this phone no longer knows him.
    await api.signOut().catch(() => undefined);
    await forget();
  };
  const signOut = () => ask(t.signOutAsk, t.signOutBody, t.signOut, () => void leave());

  return (
    <Screen tabs>
      <View style={styles.top}>
        <Sentence text={t.learning(me.course_name[0]!.toUpperCase() + me.course_name.slice(1))} filled={me.level} size={34} />
        <Streak today={today} />
      </View>

      {paused && (
        <View style={styles.paused}>
          <View style={{ gap: gap.xs }}>
            <Txt as="heading" accessibilityRole="header">
              {t.paused}
            </Txt>
            <Txt>{t.pausedBody}</Txt>
          </View>
          <Button label={t.resume} busy={wanted.paused !== undefined} onPress={resume} />
        </View>
      )}

      <View style={styles.group}>
        <Line
          label={t.questions}
          value={String(me.questions)}
          under={me.questions_next === null ? undefined : t.questionsNext(me.questions_next, common.at(when(today.next_at, now)))}
          onPress={go('questions')}
        />
        <Row label={t.time} value={me.time} onPress={go('time')} />
        <Line label={t.interests} under={picked.join(', ')} onPress={go('interests')} />
        <Row label={t.level} value={me.level} onPress={go('level')} />
      </View>
      <View style={styles.group}>
        <Row label={t.explain} value={mine.languages[me.explain]} onPress={go('explain')} />
        <Row label={t.app} value={mine.languages[me.ui]} onPress={go('app')} />
        <Toggle label={t.sound} on={wanted.sound ?? me.sound} onChange={(sound) => void save({ sound })} />
        <Toggle label={t.reminders} on={reminders.on} onChange={(on) => void reminders.turn(on)} />
      </View>
      <View style={styles.group}>
        <Row label={paused ? t.resume : t.pause} onPress={paused ? resume : pause} />
        <Row label={t.about} onPress={go('about')} />
        {!me.guest && (leaving ? <Row label={t.signOut}>{<ActivityIndicator color={color.ink} />}</Row> : <Row label={t.signOut} onPress={signOut} />)}
        <Row label={t.delete} tone="miss" onPress={go('delete')} />
      </View>
    </Screen>
  );
}

/** A row with more to say than fits beside its name: that stands under it, in full. */
function Line({ label, value, under, onPress }: { label: string; value?: string; under?: string; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={[label, value, under].filter(Boolean).join(', ')} onPress={onPress} style={({ pressed }) => [styles.line, pressed && { opacity: 0.6 }]}>
      <View style={styles.name}>
        <Txt as="label" style={{ flex: 1 }}>
          {label}
        </Txt>
        {value && (
          <Txt as="label" tone="grey">
            {value}
          </Txt>
        )}
        <Icon name="forward" size={18} ink={color.grey} />
      </View>
      {under && (
        <Txt as="small" tone="grey" style={{ marginTop: gap.xs, marginRight: gap.xxl }}>
          {under}
        </Txt>
      )}
    </Pressable>
  );
}

/** Days in a row, the record, and the freezes that save them; at a tap, how all that works. Before the first day, how it begins. */
function Streak({ today }: { today: Today }) {
  const t = useT().mine.profile;
  const [open, setOpen] = useState(false);
  if (!today.record) return <Txt tone="grey">{t.noStreak}</Txt>;
  const numbers = [
    { n: today.streak, sign: '🥵', of: t.inRow(today.streak) },
    { n: today.record, of: t.record },
    ...(today.freezes > 0 ? [{ n: today.freezes, sign: '🥶', of: t.freezes(today.freezes) }] : []),
  ];
  return (
    <>
      <Pressable accessibilityRole="button" accessibilityLabel={numbers.map(({ n, of }) => `${n} ${of}`).join(', ')} onPress={() => setOpen(true)} style={({ pressed }) => [styles.numbers, pressed && { opacity: 0.6 }]}>
        {numbers.map((one) => (
          <Number key={one.of} {...one} />
        ))}
      </Pressable>
      <StreakSheet today={today} open={open} onClose={() => setOpen(false)} />
    </>
  );
}

const Number = ({ n, sign, of }: { n: number; sign?: string; of: string }) => (
  <View>
    <Txt as="title">{sign ? `${sign} ${n}` : n}</Txt>
    <Txt as="small" tone="grey">
      {of}
    </Txt>
  </View>
);

const styles = StyleSheet.create({
  top: { marginTop: gap.xl, gap: gap.xl },
  numbers: { flexDirection: 'row', flexWrap: 'wrap', columnGap: gap.xxl, rowGap: gap.l },
  paused: { marginTop: gap.xxl, backgroundColor: color.mist, borderRadius: round.tile - 6, padding: gap.xl - 4, gap: gap.l },
  group: { marginTop: gap.xxl },
  /** As high as a `Row`, and higher by what stands under it. */
  line: { minHeight: 56, justifyContent: 'center', paddingVertical: gap.l },
  name: { flexDirection: 'row', alignItems: 'center', gap: 6 },
});
