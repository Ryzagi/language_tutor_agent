import { useEffect, useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, View } from 'react-native';
import Animated, { Easing, FadeIn, SlideInDown, useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api } from '@/api';
import type { Answered, Question } from '@/api/types';
import { useT } from '@/i18n';
import { lostSession } from '@/state/app';
import { useSay } from '@/state/load';
import { color, gap, round } from '@/theme';
import { Button, Cells, Fade, Icon, Link, say, Txt } from '@/ui';

const looks = {
  right: { ground: color.rightPale, title: color.right },
  wrong: { ground: color.missPale, title: color.miss },
  dont_know: { ground: color.mist, title: color.ink },
} as const;

const rise = SlideInDown.duration(300).easing(Easing.out(Easing.cubic));

/** Why the right answer is right, and why his own was not. */
export function Explanation({ q, a, onRule }: { q: Question; a: Answered; onRule: () => void }) {
  const t = useT().practice;
  const still = useReducedMotion();
  const title = a.outcome === 'right' ? t.right : a.outcome === 'wrong' ? t.wrong : t.unknown;
  const { ground, title: ink } = looks[a.outcome];
  useEffect(() => AccessibilityInfo.announceForAccessibility(title), [title]);
  return (
    <Animated.View entering={still ? FadeIn.duration(120) : rise} style={[styles.sheet, { backgroundColor: ground }]}>
      <Txt as="title" accessibilityRole="header" style={{ color: ink }}>
        {title}
      </Txt>
      {a.again && <Txt>{t.already}</Txt>}
      {a.heard_miss && <Txt>{t.heardMiss}</Txt>}
      {a.also && <Said label={q.sound ? t.alsoHeard : t.also} text={a.also} lang={q.lang} />}
      <Txt>{a.why}</Txt>
      {a.mine && <Said label={t.yours} text={a.mine.text} lang={q.lang} reading={a.mine.reading} why={a.mine.why ?? t.yoursOther} />}
      {a.others.length > 0 && <Others label={q.kind === 'build' ? t.mistakes : t.others(a.others.length)} others={a.others} lang={q.lang} />}
      {a.gloss && <Said label={t.gloss} text={a.gloss.word} lang={q.lang} why={a.gloss.translation} />}
      <Steps a={a} />
      <View style={styles.links}>
        <Link label={t.rule} onPress={onRule} />
        <Report serial={a.serial} />
      </View>
    </Animated.View>
  );
}

function Said({ label, text, reading, why, lang }: { label: string; text: string; reading?: string | null; why?: string; lang: string }) {
  return (
    <View style={{ gap: 2 }}>
      <Txt as="small" tone="grey">
        {label}
      </Txt>
      <Txt bold accessibilityLanguage={lang}>
        {text}
      </Txt>
      {reading && (
        <Txt as="small" tone="grey">
          {reading}
        </Txt>
      )}
      {why && <Txt>{why}</Txt>}
    </View>
  );
}

function Others({ label, others, lang }: { label: string; others: Answered['others']; lang: string }) {
  const [open, setOpen] = useState(false);
  return (
    <View style={{ gap: gap.m }}>
      <Pressable accessibilityRole="button" accessibilityState={{ expanded: open }} onPress={() => setOpen(!open)} style={({ pressed }) => [styles.fold, pressed && { opacity: 0.6 }]}>
        <Txt as="label" style={{ flexShrink: 1 }}>
          {label}
        </Txt>
        <View style={open && { transform: [{ rotate: '180deg' }] }}>
          <Icon name="down" size={18} />
        </View>
      </Pressable>
      {open &&
        others.map((o, i) => (
          <View key={i} style={{ gap: 2 }}>
            <Txt bold accessibilityLanguage={lang}>
              {o.text}
            </Txt>
            {o.reading && (
              <Txt as="small" tone="grey">
                {o.reading}
              </Txt>
            )}
            <Txt>{o.why}</Txt>
          </View>
        ))}
    </View>
  );
}

/** How the answer moved its theme. */
function Steps({ a }: { a: Answered }) {
  const t = useT().practice;
  const c = a.counter;
  return (
    <View style={{ gap: gap.s }}>
      <View style={styles.theme}>
        <Txt as="label" style={{ flexShrink: 1 }}>
          {a.theme.title}
          {a.theme.term && a.theme.term !== a.theme.title && <Txt as="label" tone="grey">{`  ${a.theme.term}`}</Txt>}
        </Txt>
        {c && <Txt as="label">{`${c.after}/${c.top}`}</Txt>}
      </View>
      {c && <Cells of={c.top} full={c.after} fresh={Math.max(0, c.after - c.before)} on="pale" label={t.counter(c.after, c.top)} />}
      {c?.days_left ? <Txt as="small">{t.daysLeft(c.days_left)}</Txt> : null}
    </View>
  );
}

function Report({ serial }: { serial: number }) {
  const t = useT().practice;
  const why = useSay();
  const [done, setDone] = useState(false);
  const report = async () => {
    setDone(true);
    try {
      say((await api.report(serial)).toast);
    } catch (e) {
      setDone(false);
      if (!lostSession(e)) say(why(e));
    }
  };
  return <Link label={t.report} disabled={done} onPress={() => void report()} />;
}

/** The way on, always in reach under the explanation. */
export function Onward({ a, busy, onForward, onLater }: { a: Answered; busy: boolean; onForward: () => void; onLater: () => void }) {
  const t = useT();
  const edge = useSafeAreaInsets();
  const still = useReducedMotion();
  const { ground } = looks[a.outcome];
  return (
    <Animated.View entering={still ? FadeIn.duration(120) : rise} style={[styles.onward, { backgroundColor: ground, paddingBottom: Math.max(edge.bottom, gap.l) }]}>
      <Fade ground={ground} />
      {a.extras && (
        <Txt as="small" center>
          {t.practice.extrasNext}
        </Txt>
      )}
      <Button label={t.common.next} busy={busy} onPress={onForward} />
      {/* Once the day is done nothing else would come before them. */}
      {a.extras && !a.today.finished && <Button label={t.practice.later} look="light" disabled={busy} onPress={onLater} />}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  sheet: { marginTop: 'auto', borderTopLeftRadius: round.tile, borderTopRightRadius: round.tile, paddingHorizontal: gap.side, paddingTop: gap.xl, paddingBottom: gap.s, gap: gap.l },
  fold: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: gap.s, minHeight: 44 },
  theme: { flexDirection: 'row', justifyContent: 'space-between', gap: gap.m },
  links: { flexDirection: 'row', justifyContent: 'space-between', flexWrap: 'wrap', columnGap: gap.xl },
  onward: { paddingHorizontal: gap.side, paddingTop: gap.xs, gap: 10 },
});
