/** What follows what while he answers. No drawing and no requests here, so that it can be tested. */
import type { Answered, Question, Today } from '@/api/types';

export type Step = 'next' | 'news' | 'ready' | 'done' | 'close';

type Behind = Pick<Answered, 'run' | 'extras' | 'today'>;
type Asked = Pick<Question, 'purpose' | 'run'>;

/** What his tap on "Next" brings after an answer: first what the coach has to say about it. */
export const after = (q: Asked, a: Behind & Pick<Answered, 'cards'>): Step => (a.cards.length > 0 ? 'news' : beyond(q, a));

/** And once that has been read. */
export function beyond({ purpose, run: asked }: Asked, { run, extras, today }: Behind): Step {
  // A short test was opened from the plan or from an offer: once it is over, or no longer there, he goes back.
  if (asked) return run && !run.over ? 'next' : 'close';
  // Questions on his mistake follow at once, except after the day's last one: the day's end offers them. Begun there or
  // on the first screen, they come one after another.
  if (!today.finished || extras || (purpose === 'extra' && today.extras > 0)) return 'next';
  return today.settings_due ? 'ready' : 'done';
}

/** The cells on top: the questions of the short test he is in, or else of the day. None for a question beyond a day that is done. */
export function progress(q: Pick<Question, 'run' | 'purpose'>, a: Pick<Answered, 'run'> | null, today: Pick<Today, 'done' | 'total' | 'finished'>): { of: number; full: number } {
  if (q.run) return { of: q.run.of, full: a ? (a.run?.n ?? q.run.n) : q.run.n - 1 };
  if (today.finished && (q.purpose === 'extra' || q.purpose === 'one_more')) return { of: 0, full: 0 };
  return { of: today.total, full: today.done };
}

/** The whole right answer where the sentence has no gap: a reply, a translation, a meaning. */
export function whole(q: Pick<Question, 'sentence'>, full: Answered['full']): string {
  const said = full.before + (full.filled ?? '') + full.after;
  return said.startsWith(`${q.sentence} — `) ? said.slice(q.sentence.length + 3) : said;
}

/** Pinyin with its gap. */
export const readable = (reading: string): string => reading.replace(/_{3,}/g, ' … ').replace(/\s+/g, ' ').trim();

/** A card's text in parts: the sign it opens with, its first line when all of that is bold, and what is left. */
export function headed(text: string): { sign: string | null; title: string | null; rest: string } {
  const m = /^(?:(\p{Extended_Pictographic}\uFE0F?)\s*)?<b>([^<]+)<\/b>(?:\n+([\s\S]*))?$/u.exec(text.trim());
  return m ? { sign: m[1] ?? null, title: plain(m[2]!), rest: m[3] ?? '' } : { sign: null, title: null, rest: text };
}

const plain = (html: string): string => html.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, '&');
