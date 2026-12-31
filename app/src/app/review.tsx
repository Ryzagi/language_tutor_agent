import { router } from 'expo-router';
import { useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, View } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';

import { api } from '@/api';
import type { Word } from '@/api/types';
import { useT } from '@/i18n';
import { useOutbox } from '@/parts/mine/useOutbox';
import { Whole } from '@/parts/mine/Whole';
import { useLearner } from '@/state/app';
import { useLoad } from '@/state/load';
import { color, gap, type } from '@/theme';
import { Button, Progress, Screen, Txt, Wait } from '@/ui';
import { useReady } from '@/ui/useReady';

const close = () => (router.canGoBack() ? router.back() : router.replace('/words'));

/** The words that are due, one at a time, up to ten in a round. */
export default function Review() {
  const t = useT().mine.review;
  const [round, setRound] = useState(0);
  const load = useLoad(api.wordsDue, String(round));
  if (!load.value || load.busy || load.error) {
    return (
      <Screen header={<Progress onClose={close} closeLabel={t.close} />}>
        <Wait load={load} />
      </Screen>
    );
  }
  return <Round key={round} words={load.value.words} onMore={() => setRound(round + 1)} />;
}

function Round({ words, onMore }: { words: Word[]; onMore: () => void }) {
  const { review: t } = useT().mine;
  const { me } = useLearner();
  const still = useReducedMotion();
  const outbox = useOutbox();
  const [answers, setAnswers] = useState<boolean[]>([]);
  const [open, setOpen] = useState(false);
  const at = answers.length;
  const word = words[at];
  const ready = useReady(`${at} ${open}`);

  if (!word) return <End words={words} answers={answers} outbox={outbox} onMore={onMore} />;

  const show = () => {
    if (!ready()) return;
    setOpen(true);
    AccessibilityInfo.announceForAccessibility(word.translation);
  };
  const answer = (known: boolean) => {
    if (!ready()) return;
    outbox.send(word, known, at + 1 === words.length);
    setAnswers([...answers, known]);
    setOpen(false);
  };
  return (
    <Screen
      header={<Progress onClose={close} closeLabel={t.close} of={words.length} full={at} label={t.place(at + 1, words.length)} />}
      footer={
        open ? (
          <View style={styles.pair}>
            <Button label={t.no} look="quiet" onPress={() => answer(false)} style={{ flex: 1 }} />
            <Button label={t.yes} onPress={() => answer(true)} style={{ flex: 1 }} />
          </View>
        ) : (
          <Button label={t.show} onPress={show} />
        )
      }
    >
      <Whole text={word.word} as="huge" accessibilityRole="header" accessibilityLanguage={me.course} style={styles.word} />
      <Pressable
        accessibilityRole={open ? 'text' : 'button'}
        accessibilityLabel={open ? word.translation : t.show}
        disabled={open}
        onPress={show}
        style={({ pressed }) => [styles.gap, pressed && { opacity: 0.8 }]}
      >
        {open && (
          <Animated.View entering={still ? undefined : FadeIn.duration(170)}>
            <Whole text={word.translation} style={styles.letters} />
          </Animated.View>
        )}
      </Pressable>
      {open && word.example && (
        <Animated.View entering={still ? undefined : FadeIn.duration(170)}>
          <Txt accessibilityLanguage={me.course} style={styles.example}>
            {word.example}
          </Txt>
        </Animated.View>
      )}
    </Screen>
  );
}

/** What came of the round: how many he knows, the ones that will come again, and more when more are due. */
function End({ words, answers, outbox, onMore }: { words: Word[]; answers: boolean[]; outbox: ReturnType<typeof useOutbox>; onMore: () => void }) {
  const { common, mine } = useT();
  const t = mine.review;
  const due = useLearner().home.words_due;
  const ready = useReady('end');
  const known = answers.filter(Boolean).length;
  const missed = words.filter((_, i) => !answers[i]);
  const header = <Progress onClose={close} closeLabel={t.close} of={words.length} full={words.length} label={common.outOf(words.length, words.length)} />;

  if (!words.length) {
    return (
      <Screen header={<Progress onClose={close} closeLabel={t.close} />} footer={<Button label={common.done} onPress={close} />}>
        <Txt as="huge" accessibilityRole="header" style={styles.word}>
          {t.nothing}
        </Txt>
      </Screen>
    );
  }
  if (outbox.stuck) {
    return (
      <Screen header={header} footer={<Button label={t.resend} busy={outbox.busy} onPress={outbox.again} />}>
        <Txt as="huge" accessibilityRole="header" style={styles.word}>
          {t.stuck}
        </Txt>
        <Txt style={{ marginTop: gap.m }}>{t.stuckBody}</Txt>
      </Screen>
    );
  }
  return (
    <Screen
      header={header}
      footer={
        !outbox.busy && due > 0 ? (
          <>
            <Button label={t.more(due)} onPress={() => ready() && onMore()} />
            <Button label={common.done} look="quiet" onPress={() => ready() && close()} />
          </>
        ) : (
          // Until the last answer has arrived it is not known whether more are due.
          <Button label={common.done} busy={outbox.busy} onPress={() => ready() && close()} />
        )
      }
    >
      <Txt as="huge" accessibilityRole="header" style={styles.word}>
        {known ? t.known(known, words.length) : t.reviewed(words.length)}
      </Txt>
      {known === 0 && <Txt style={{ marginTop: gap.m }}>{t.noneKnown}</Txt>}
      {known === words.length && <Txt style={{ marginTop: gap.m }}>{t.allKnown}</Txt>}
      {missed.length > 0 && (
        <View style={{ marginTop: gap.xxl, gap: gap.l }}>
          <Txt as="label" tone="grey" accessibilityRole="header">
            {t.again}
          </Txt>
          {missed.map((w) => (
            <View key={w.id} accessible>
              <Txt as="heading">{w.word}</Txt>
              <Txt tone="grey">{w.translation}</Txt>
            </View>
          ))}
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  pair: { flexDirection: 'row', gap: 10 },
  word: { marginTop: gap.xxl },
  gap: { marginTop: gap.l, minHeight: 104, borderRadius: 24, backgroundColor: color.sun, justifyContent: 'center', paddingHorizontal: 20, paddingVertical: gap.l },
  letters: { ...type.title, fontWeight: '700' },
  example: { marginTop: gap.xl, fontSize: 19, lineHeight: 28 },
});
