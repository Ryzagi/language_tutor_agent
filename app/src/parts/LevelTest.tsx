import { useEffect, useEffectEvent, useState } from 'react';
import { ActivityIndicator, BackHandler, StyleSheet, useWindowDimensions, View } from 'react-native';

import { api, Trouble } from '@/api';
import type { Test, TestResponse } from '@/api/types';
import { useT } from '@/i18n';
import { lostSession, useApp } from '@/state/app';
import { useLoad, useSay } from '@/state/load';
import { color, gap, round } from '@/theme';
import { Answers, Button, Link, Progress, Rich, say, Screen, Sentence, Txt, Wait } from '@/ui';

import { Ask } from './start/Ask';
import { readable } from './practice/steps';
import { Failed } from './start/Failed';
import { Fill } from './start/Fill';

type Props = {
  /** Begins the test, or takes up one left half way. */
  begin: () => Promise<TestResponse>;
  /** He has seen his result. A promise keeps the button turning until it settles. */
  onEnd: () => void | Promise<void>;
  /** He left before his first answer, so there is no result. */
  onLeave: () => void;
};

/** The least time an answer stays on the screen, in milliseconds. */
const SEEN = 350;

/** The server is past this question already, or has closed this test: what it holds now is what counts. */
const past = (e: unknown): e is Trouble => e instanceof Trouble && (e.code === 'old' || e.code === 'gone');

/** The level test from its first question to its result: in the start, and again later from the profile. It is a whole screen. */
export function LevelTest({ begin, onEnd, onLeave }: Props) {
  const t = useT().start.test;
  const why = useSay();
  const first = useLoad(begin);
  const [later, setLater] = useState<TestResponse | null>(null);
  /** His answer to the question on the screen, from the tap until the next question is here. */
  const [given, setGiven] = useState<{ option: number | null } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const now = later ?? first.value;
  const test = now?.test ?? null;

  // The same answer again after a failure, never another one: the server may have had the first already.
  const answer = async (of: Test, option: number | null) => {
    setGiven({ option });
    setFailed(null);
    try {
      const asked = api.testAnswer({ run: of.run, n: of.n, option }).catch((e: unknown) => {
        if (!past(e)) throw e;
        // The server's own line says why the test begins anew, when it does.
        say(e.text);
        return begin();
      });
      // What he picked is seen for a moment, and the second tap of a double one cannot answer a question he has not read.
      const [next] = await Promise.all([asked, new Promise((go) => setTimeout(go, SEEN))]);
      // He may have stopped the test meanwhile, and then its result stays.
      setLater((shown) => (shown?.result ? shown : next));
      setGiven(null);
    } catch (e) {
      if (!lostSession(e)) setFailed(why(e));
    }
  };

  const back = useEffectEvent(() => {
    if (test) setAsking(true);
    else if (now) void onEnd();
    else onLeave();
    return true;
  });
  useEffect(() => {
    const key = BackHandler.addEventListener('hardwareBackPress', () => back());
    return () => key.remove();
  }, []);

  if (now?.result) return <Result {...now.result} onEnd={onEnd} />;
  if (!test) {
    return (
      <Screen header={<Progress onClose={onLeave} closeLabel={t.stop} />}>
        <Wait load={first} />
      </Screen>
    );
  }
  return (
    <>
      {/* A new question is a new screen, so that it begins at its top. */}
      <Question key={`${test.run} ${test.n}`} test={test} given={given} failed={failed} onAnswer={(option) => void answer(test, option)} onClose={() => setAsking(true)} />
      <Stop open={asking} test={test} answered={test.n > 1 || given !== null} onStay={() => setAsking(false)} onLeave={onLeave} onResult={setLater} />
    </>
  );
}

type QuestionProps = { test: Test; given: { option: number | null } | null; failed: string | null; onAnswer: (option: number | null) => void; onClose: () => void };

function Question({ test, given, failed, onAnswer, onClose }: QuestionProps) {
  const { start, common } = useT();
  const t = start.test;
  const lang = useApp((s) => s.home?.me?.course ?? s.home?.start?.language ?? undefined);
  const [read, setRead] = useState(test.reading_open);
  const hidden = !read && (test.reading !== null || test.options.some((o) => o.reading));
  const options = read ? test.options : test.options.map((o) => ({ ...o, reading: null }));
  return (
    <Screen
      header={<Progress onClose={onClose} closeLabel={t.stop} of={test.of} full={test.n - 1} label={common.outOf(test.n, test.of)} />}
      footer={
        failed && given ? (
          <>
            <Failed text={failed} />
            <Button label={t.again} onPress={() => onAnswer(given.option)} />
          </>
        ) : (
          <View style={styles.foot}>
            <Link label={t.dontKnow} disabled={given !== null} onPress={() => onAnswer(null)} />
            {given && <Late />}
          </View>
        )
      }
    >
      <View style={styles.question}>
        <View style={{ gap: gap.m }}>
          <Sentence text={test.sentence} lang={lang} />
          {read && test.reading && <Txt tone="grey">{readable(test.reading)}</Txt>}
          {hidden && <Link label={t.reading} icon="eye" onPress={() => setRead(true)} />}
        </View>
        {/* -1: nothing is picked, and nothing can be any more. */}
        <Answers options={options} picked={given && (given.option ?? -1)} onPick={onAnswer} lang={lang} />
      </View>
    </Screen>
  );
}

/** Turns only once the answer has been on its way for a while: most are there before it would be seen. */
function Late() {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setOn(true), 600);
    return () => clearTimeout(timer);
  }, []);
  return on ? <ActivityIndicator color={color.ink} /> : null;
}

type StopProps = { open: boolean; test: Test; answered: boolean; onStay: () => void; onLeave: () => void; onResult: (r: TestResponse) => void };

/** Asked once before the test is left: with answers it ends in a result, without any it just closes. */
function Stop({ open, test, answered, onStay, onLeave, onResult }: StopProps) {
  const t = useT().start.test;
  const why = useSay();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stop = async () => {
    if (!answered) {
      onStay();
      return onLeave();
    }
    setBusy(true);
    setError(null);
    try {
      onResult(await api.testLeave(test.run));
    } catch (e) {
      if (past(e)) {
        say(e.text);
        onStay();
        onLeave();
      } else if (!lostSession(e)) setError(why(e));
    }
    setBusy(false);
  };
  return (
    <Ask open={open} onClose={() => !busy && onStay()} title={t.stopAsk} body={answered ? t.stopSome : t.stopNone}>
      <Failed text={error} />
      <Button label={t.stop} look="quiet" busy={busy} onPress={() => void stop()} />
      <Button label={t.goOn} disabled={busy} onPress={onStay} />
    </Ask>
  );
}

/** The last gap of the test, and what fills it is his level. */
function Result({ level, text, onEnd }: { level: string; text: string; onEnd: Props['onEnd'] }) {
  const { start, common } = useT();
  const { width } = useWindowDimensions();
  const [busy, setBusy] = useState(false);
  const end = async () => {
    setBusy(true);
    await onEnd();
    setBusy(false);
  };
  return (
    <Screen footer={<Button label={common.next} busy={busy} onPress={() => void end()} />}>
      <View style={{ paddingTop: gap.l, gap: gap.xl }}>
        <View accessible accessibilityRole="header" accessibilityLabel={`${start.test.result} ${level}`} style={styles.tile}>
          <Txt as="title" style={{ color: color.paper }}>
            {start.test.result}
          </Txt>
          <Fill word={level} size={Math.min(132, (width - 110) / (level.length * 0.62))} after={350} />
        </View>
        <Rich text={text} />
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  question: { flex: 1, justifyContent: 'space-between', gap: gap.xl, paddingTop: gap.l },
  foot: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  tile: { backgroundColor: color.ink, borderRadius: round.tile, padding: gap.xl + 2, marginHorizontal: -8, gap: gap.m },
});
