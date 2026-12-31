/** How a sentence is cut into the pieces that a line may break between. No drawing here, so that it can be tested. */

export type Piece = { text: string; /** No space follows it. */ tight: boolean };
export type Line = { who: string | null; pieces: Piece[]; gapAt: number };

const GAP = /_{3,}/;
const HAN = /[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]/;
/** Signs that stay with the word before them, and those that stay with the one after. */
const CLOSING = /^[\s.,!?;:)\]»”’…。，！？；：）】》、」』]+$/;
const OPENING = /^[(\[«“‘¿¡（【《「『]+$/;
/** "Rita: ", "A: ", "Tank player: " at the start of a turn. */
const WHO = /^((?:\p{Lu}[\p{L}'’.]*)(?: \p{L}[\p{L}'’.]*)?): /u;
const TURN = /(?<=[.!?…。！？"”»)])\s+(?=(?:\p{Lu}[\p{L}'’.]*)(?: \p{L}[\p{L}'’.]*)?: )/u;

/** The two sides of the gap; `after` is null for a sentence without one. */
export function split(sentence: string): { before: string; after: string | null } {
  const found = GAP.exec(sentence);
  if (!found) return { before: sentence, after: null };
  return { before: sentence.slice(0, found.index), after: sentence.slice(found.index + found[0].length) };
}

/** A conversation written in one line, one turn a line; any other text as it is. */
export function turns(text: string): { who: string | null; text: string }[] {
  if (!WHO.test(text)) return [{ who: null, text }];
  return text.split(TURN).map((turn) => {
    const who = WHO.exec(turn);
    return who ? { who: who[1] ?? null, text: turn.slice(who[0].length) } : { who: null, text: turn };
  });
}

/** `text` in pieces: words, and in Chinese single characters, each with the signs that belong to it. */
export function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const parts = HAN.test(word) ? (word.match(/[\p{Script=Latin}\d'’.%-]+|./gu) ?? []) : [word];
    let open = '';
    const mine: string[] = [];
    for (const part of parts) {
      if (OPENING.test(part) && parts.length > 1) open += part;
      else if (CLOSING.test(part) && mine.length && !open) mine[mine.length - 1] += part;
      else {
        mine.push(open + part);
        open = '';
      }
    }
    if (open) mine.push(open);
    mine.forEach((t, i) => out.push({ text: t, tight: i < mine.length - 1 }));
  }
  const last = out[out.length - 1];
  if (last && !/\s$/.test(text)) last.tight = true;
  return out;
}

/** Longer sentences are set smaller, so that four long answers still fit under them. */
export function sizeFor(sentence: string): number {
  const wide = [...sentence].reduce((n, c) => n + (HAN.test(c) ? 2 : 1), 0);
  return wide <= 60 ? 29 : wide <= 100 ? 25 : 21.5;
}
