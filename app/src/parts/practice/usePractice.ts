import { router } from 'expo-router';
import * as Haptics from 'expo-haptics';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api, Trouble } from '@/api';
import type { Answered, AnswerRequest, Card, NextResponse, Question } from '@/api/types';
import { useT } from '@/i18n';
import { getApp, heard, keep, load, lostSession, take, together, useLearner } from '@/state/app';
import { useSay } from '@/state/load';
import { hush, say } from '@/ui';

import { after, beyond, type Step } from './steps';

export type Stage =
  | { at: 'loading' }
  | { at: 'failed'; why: string; how: () => Promise<NextResponse> }
  /** What the coach has to say, one card at a time, and what comes when all are read. */
  | { at: 'news'; cards: Card[]; then: Step | Question }
  /** A new theme: its rule before its first question. */
  | { at: 'theme'; question: Question }
  | { at: 'question'; question: Question; answered: Answered | null }
  | { at: 'done'; note: string | null; day: number };

const asking = (question: Question): Stage => ({ at: 'question', question, answered: null });
/** A new theme begins with its rule. */
const opening = (question: Question): Stage => (question.card ? { at: 'theme', question } : asking(question));
/** The question he has before him, to be read now instead of heard, does not begin with its rule again. */
const following = (question: Question) => (now: Stage) => (now.at === 'question' && now.question.serial === question.serial ? asking(question) : opening(question));

/** Closed by now, of a day that has passed, or not to be shown any more: asked again, it would be refused again. */
const closed = (e: unknown) => e instanceof Trouble && ['old', 'gone', 'expired'].includes(e.code);

/** Everything that happens between opening an exercise and leaving: one question after another, and the news between. */
export function usePractice(outside: boolean, then: string | null) {
  const t = useT().practice;
  const why = useSay();
  const [stage, setStage] = useState<Stage>({ at: 'loading' });
  /** What he has just handed in, until the server has said what it is worth. */
  const [sent, setSent] = useState<AnswerRequest | null>(null);
  const [busy, setBusy] = useState(false);
  /** The next question, asked for while he reads the answer to this one. */
  const [ahead, setAhead] = useState<Promise<NextResponse> | null>(null);
  const [nextSound, setNextSound] = useState<string | null>(null);
  /** The button of a short test he asked for while a question was open: it begins once that one is answered. */
  const wanted = useRef(then);
  /** He has left. What still comes for this screen is news for the first one. */
  const left = useRef(false);

  const show = useCallback((r: NextResponse) => {
    take({ today: r.today });
    if (left.current) return keep(r.cards);
    setSent(null);
    setAhead(null);
    setNextSound(null);
    const none = r.today.finished && r.today.settings_due ? 'ready' : 'done';
    if (r.cards.length > 0) setStage({ at: 'news', cards: r.cards, then: r.question ?? none });
    else if (r.question) setStage(following(r.question));
    else if (none === 'ready') router.replace('/ready');
    else setStage({ at: 'done', note: r.toast, day: r.today.day });
  }, []);

  const ask = useCallback(
    (how: () => Promise<NextResponse>) =>
      how()
        .catch((e) => {
          if (how === api.next || !closed(e)) throw e;
          return api.next();
        })
        .then(show)
        .catch((e) => {
          if (!lostSession(e)) setStage({ at: 'failed', why: why(e), how });
        })
        .finally(() => setBusy(false)),
    [show, why],
  );

  /** What he has been told and has not read. If he leaves now, it waits for him on the first screen. */
  const unread = useRef<Card[]>([]);
  useEffect(() => {
    unread.current = stage.at === 'news' ? stage.cards : stage.at === 'question' && stage.answered ? stage.answered.cards : [];
  }, [stage]);

  const first = useRef(outside ? api.more : api.next);
  useEffect(() => {
    left.current = false;
    void ask(first.current);
    return () => {
      left.current = true;
      keep(unread.current);
      // His day has moved: the first screen asks for it again.
      void load();
    };
  }, [ask]);

  const { today } = useLearner();
  const over = stage.at === 'done' && stage.day !== today.day;
  useEffect(() => {
    // The end of a day stood open until the next one: the first screen has its questions.
    if (over) router.back();
  }, [over]);

  const again = (how: () => Promise<NextResponse>) => {
    setBusy(true);
    void ask(how);
  };

  const go = (step: Step | Question) => {
    // As the last answer of the server left it, which may be newer than what is drawn.
    const day = getApp().home?.today;
    if (typeof step === 'object') setStage(opening(step));
    else if (step === 'news' && stage.at === 'question' && stage.answered) setStage({ at: 'news', cards: stage.answered.cards, then: beyond(stage.question, stage.answered) });
    // The question it waited for is answered, be it the last one of his day or of another short test.
    else if (wanted.current) again(test(wanted.current));
    else if (step === 'ready') router.replace('/ready');
    else if (step === 'close') router.back();
    // Not when his next day has begun since: its questions wait.
    else if (step === 'done' && day?.finished) setStage({ at: 'done', note: null, day: day.day });
    // One that was asked for on an earlier day has made way for those of this one.
    else again(() => (ahead ? ahead.then((r) => (r.today.day === day?.day ? r : api.next()), api.next) : api.next()));
  };

  const test = (name: string) => async () => {
    wanted.current = null;
    const r = await api.act(name);
    heard(name);
    // Why it does not begin, when it does not.
    say(r.toast);
    return r.question || r.cards.length > 0 ? r : api.next();
  };

  const answer = async (question: Question, body: AnswerRequest) => {
    if (sent || busy) return;
    setSent(body);
    hush();
    try {
      const answered = await api.answer(question.serial, body);
      const right = answered.outcome === 'right';
      void (right ? Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success) : Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Soft)).catch(() => undefined);
      const moved = answered.counter;
      take({ today: answered.today, learning: getApp().home?.learning.map((t) => (moved && t.id === answered.theme.id ? { ...t, counter: moved.after } : t)) ?? [] });
      if (left.current) return keep(answered.cards);
      setSent(null);
      setStage({ at: 'question', question, answered });
      if (after(question, answered) !== 'next' || answered.extras || wanted.current) return;
      const coming = api.next();
      setAhead(coming);
      coming
        .then((r) => {
          setNextSound(r.question?.sound ?? null);
          // If he leaves now, he has not seen what came with it.
          if (left.current) keep(r.cards);
          else unread.current = r.cards;
        })
        .catch(() => undefined);
    } catch (e) {
      setSent(null);
      if (lostSession(e)) return;
      say(closed(e) ? t.closed : why(e));
      // Whatever is open now takes its place.
      if (closed(e)) again(api.next);
    }
  };

  /** A button on a card. What it brings comes before the cards that are left. False when the tap did not get through. */
  const act = async (name: string): Promise<boolean> => {
    if (stage.at !== 'news') return false;
    hush();
    try {
      const r = await api.act(name);
      unread.current = stage.cards.slice(1);
      heard(name);
      take({ me: r.me, today: r.today });
      say(r.toast);
      if (left.current) {
        keep(r.cards);
        return true;
      }
      if (r.question && r.toast) wanted.current = name;
      if (r.test) router.replace('/settings/test');
      // The cards that are left come again with his day; a question that is open now would wait behind them.
      else if (r.question) setStage(r.cards.length > 0 ? { at: 'news', cards: r.cards, then: r.question } : opening(r.question));
      else if (r.cards.length > 0) setStage({ ...stage, cards: [...r.cards, ...stage.cards.slice(1)] });
      else read();
      return true;
    } catch (e) {
      if (!lostSession(e)) say(why(e));
      return false;
    }
  };

  /** The card on top is read. */
  const read = () => {
    if (stage.at !== 'news') return;
    unread.current = stage.cards.slice(1);
    if (stage.cards.length > 1) setStage({ ...stage, cards: stage.cards.slice(1) });
    else go(stage.then);
  };

  const later = () => {
    const news = unread.current;
    again(() => api.later().then((r) => ({ ...r, cards: together(news, r.cards) })));
  };

  return {
    stage,
    sent,
    busy,
    nextSound,
    answer,
    act,
    read,
    begin: (question: Question) => setStage(asking(question)),
    forward: () => stage.at === 'question' && stage.answered && go(after(stage.question, stage.answered)),
    later,
    more: () => again(api.more),
    readInstead: (question: Question) => again(() => api.cannotListen(question.serial)),
    retry: () => stage.at === 'failed' && again(stage.how),
  };
}
