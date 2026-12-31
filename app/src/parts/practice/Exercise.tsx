import { useState } from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';
import Animated, { FadeIn, useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api } from '@/api';
import type { Answered, AnswerRequest, Question } from '@/api/types';
import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Answers, Button, Link, Rich, Sentence, Txt } from '@/ui';
import { useReady } from '@/ui/useReady';

import { Blank } from './Blank';
import { Explanation, Onward } from './Explanation';
import { Recording } from './Recording';
import { RuleSheet } from './RuleSheet';
import { readable, whole } from './steps';
import { Pool, Put } from './Tiles';

type Props = {
  question: Question;
  answered: Answered | null;
  sent: AnswerRequest | null;
  busy: boolean;
  onAnswer: (body: AnswerRequest) => void;
  onCannotListen: () => void;
  onForward: () => void;
  onLater: () => void;
};

/**
 * One exercise from the question to its explanation, on one screen: the sentence stays where it is, the yellow block in
 * it fills, and the explanation comes up from below where the answers were.
 */
export function Exercise({ question: q, answered: a, sent, busy, onAnswer, onCannotListen, onForward, onLater }: Props) {
  const t = useT().practice;
  const edge = useSafeAreaInsets();
  const still = useReducedMotion();
  const [put, setPut] = useState<number[]>([]);
  const [rule, setRule] = useState(false);
  // Pinyin he did not ask for would give the answers away, so theirs opens with the sentence's.
  const [read, setRead] = useState(q.reading_open);
  const options = read ? q.options : q.options.map((o) => ({ ...o, reading: null }));
  const build = q.kind === 'build';
  const bottom = Math.max(edge.bottom, gap.l);
  // One thing at a time: an answer and a wish not to listen would pass each other on the way.
  const off = sent !== null || busy;
  const ready = useReady(a ? 'answered' : 'asked');
  const answer = (body: AnswerRequest) => ready() && onAnswer(body);
  const cannotListen = () => ready() && !off && onCannotListen();

  return (
    <View style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ flexGrow: 1 }} showsVerticalScrollIndicator={false} bounces={false} overScrollMode="never">
        <Animated.View entering={still ? undefined : FadeIn.duration(160)} style={styles.top}>
          <Prompt q={q} a={a} read={read} onRead={() => setRead(true)} onCannotListen={cannotListen}>
            {build && !a && (
              <Blank filled={null} tall>
                <Put tiles={q.tiles} put={put} lang={q.lang} disabled={off} hint={q.sound ? t.tapHeard : q.spare ? t.tapSpare : t.tap} onTake={(n) => setPut(put.filter((x) => x !== n))} />
              </Blank>
            )}
          </Prompt>
        </Animated.View>
        {a ? (
          <Explanation q={q} a={a} onRule={() => setRule(true)} />
        ) : (
          <View style={[styles.low, { paddingBottom: build ? gap.s : bottom - 6 }]}>
            {build ? (
              <Pool tiles={q.tiles} put={put} lang={q.lang} disabled={off} onPut={(n) => setPut([...put, n])} />
            ) : (
              <Answers options={options} lang={q.kind === 'pick_meaning' ? undefined : q.lang} picked={sent && 'option' in sent ? sent.option : null} off={off} onPick={(option) => answer({ option })} />
            )}
            <View style={styles.links}>
              <Link label={t.dontKnow} disabled={off} onPress={() => answer({ dont_know: true })} />
              {build && q.sound !== null && <Link label={t.cannotListen} disabled={off} onPress={cannotListen} />}
              {q.rule && <Link label={t.rule} onPress={() => setRule(true)} />}
            </View>
          </View>
        )}
      </ScrollView>
      {build && !a && (
        <View style={{ paddingHorizontal: gap.side, paddingBottom: bottom }}>
          <Button label={t.check} disabled={busy || put.length < q.fewest} busy={sent !== null && 'built' in sent} onPress={() => answer({ built: put })} />
        </View>
      )}
      {a && <Onward a={a} busy={busy} onForward={() => ready() && onForward()} onLater={() => ready() && onLater()} />}
      <RuleSheet open={rule} ask={() => (a ? api.themeRule(a.theme.id) : api.questionRule(q.serial))} onClose={() => setRule(false)} />
    </View>
  );
}

type PromptProps = { q: Question; a: Answered | null; read: boolean; onRead: () => void; onCannotListen: () => void; children: React.ReactNode };

/** What is asked, and once it is answered the same with the right answer in its place. */
function Prompt({ q, a, read, onRead, onCannotListen, children }: PromptProps) {
  const t = useT().practice;
  const [seen, setSeen] = useState({ text: false, translation: false });
  // A recording that does not play here: the server gives the question to be read instead, and counts it so.
  const [deaf, setDeaf] = useState(false);
  const build = q.kind === 'build';
  const inside = /_{3,}/.test(q.sentence);
  const heard = q.sound !== null;
  const hidden = heard && !build && !seen.text && !a;
  const shown = q.cue?.say ?? q.sentence;
  const kind = build || !q.cue ? (heard ? t.heard : t.kinds)[q.kind] : t.cue(q.cue.lead, q.lang);
  const aside = q.repeated ? t.repeated : q.purpose === 'extra' ? t.extra : q.purpose === 'review' ? t.review : q.run ? t.run(q.run.n, q.run.of) : null;
  const reading = a ? a.full_reading : read ? q.reading : null;
  const unread = !read && (q.reading !== null || q.options.some((o) => o.reading));
  // What he hears while he builds it is all there is to go by: the Russian sentence would tell him the answer.
  const ask = !hidden && !(build && heard);
  return (
    <View style={{ gap: gap.m }}>
      {q.note && !a && <Rich text={q.note} as="small" />}
      <View>
        <Txt as="label" tone="grey" accessibilityRole="header">
          {kind}
        </Txt>
        {aside && (
          <Txt as="small" tone="grey">
            {aside}
          </Txt>
        )}
      </View>
      {heard && <Recording key={q.sound} url={q.sound!} size="big" auto={a ? false : 'always'} onFail={() => setDeaf(true)} />}
      {ask && <Sentence text={shown} filled={inside && a ? a.full.filled : null} lang={q.cue ? 'ru' : q.lang} />}
      {children}
      {!inside && (!build || a) && <Blank filled={a ? whole(q, a.full) : null} lang={q.kind === 'pick_meaning' ? 'ru' : q.lang} />}
      {reading && !hidden && <Txt tone="grey">{readable(reading)}</Txt>}
      {seen.translation && !a && <Txt tone="grey">{q.translation}</Txt>}
      {a?.meaning && <Txt tone="grey">{a.meaning}</Txt>}
      {!a && (
        <View style={styles.looks}>
          {hidden && <Link label={t.readText} icon="eye" onPress={deaf ? onCannotListen : () => setSeen({ ...seen, text: true })} />}
          {unread && <Link label={t.reading} icon="eye" onPress={onRead} />}
          {!hidden && q.translation && !seen.translation && <Link label={t.translation} icon="eye" onPress={() => setSeen({ ...seen, translation: true })} />}
        </View>
      )}
      {a?.sound && <Recording key={a.sound} url={a.sound} size="small" auto="aloud" />}
    </View>
  );
}

const styles = StyleSheet.create({
  top: { paddingHorizontal: gap.side, paddingTop: gap.l, paddingBottom: gap.xl },
  low: { marginTop: 'auto', paddingHorizontal: gap.side - 4, gap: gap.xs },
  links: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 6, columnGap: gap.l, flexWrap: 'wrap' },
  looks: { flexDirection: 'row', flexWrap: 'wrap', columnGap: gap.xl },
});
