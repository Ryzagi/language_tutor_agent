/**
 * What the app and the server say to each other, under /v1. The server's side is src/coach/api in this repository, and
 * both are changed together: a field is only ever added, never renamed or removed, while an app that reads it is in use.
 *
 * Every request but `hello` and `POST /v1/session` carries `Authorization: Bearer <token>`. All of them carry
 * `X-Langcher: <ios|android>/<version>`.
 */

/** The language of the app's own texts, and of the texts the server sends with them. */
export type Ui = "ru" | "en";

/**
 * Text with a little markup, the same the bot sends to Telegram: <b>, <i>, <u>, <code>, <blockquote>,
 * <blockquote expandable>, <tg-spoiler>, the entities &lt; &gt; &amp; &quot;, and newlines. `src/ui/Rich.tsx` draws it.
 */
export type Rich = string;

/** Plain text with the words that carry the form in *asterisks*. */
export type Marked = string;

// ------------------------------------------------------------------------------------------------------------ start

/** GET /v1/hello, without a session: asked on the first screen. */
export type Hello = {
  /** New learners may start without Telegram now. */
  open: boolean;
  /** Opens the bot so that it sends the code for the app; null when the server knows no bot. */
  bot: string | null;
  /** An app older than this asks to be updated ("0.1.0"). */
  min_version: string;
};

/**
 * POST /v1/session: a new learner, or with `code` the one the bot gave it to.
 * Errors: 403 "full" (no new learners now), 404 "code" (wrong, used or out of time), 429 "slow".
 */
export type SessionRequest = {
  ui: Ui;
  /** The phone's time zone, "Europe/Moscow". */
  zone: string;
  code?: string;
};
export type SessionResponse = { token: string; home: Home };

/** Where a learner stands in the start. The steps before "done" may be taken again in any order. */
export type Step = "language" | "interests" | "level" | "test" | "done";

/** What the start offers. The same as in the bot, but for the games where their names are hidden in the app alone. */
export type Start = {
  languages: { code: string; name: string; ready: boolean }[];
  /** The one picked, null before that. */
  language: string | null;
  /** `game`: the label is a game's name, so the app says whose it is. */
  interests: { id: string; label: string; game: boolean }[];
  picked: string[];
  /** The levels he may name as his own; none in a course that has only the first. */
  levels: { code: string; label: string }[];
  /** How many questions the level test asks; 0 when the course has none. */
  test: number;
};
// PUT  /v1/start/language   { language }                 -> Home   (400 "soon" for a language that is not ready)
// PUT  /v1/start/interests  { interests: string[] }      -> Home   (at least one)
// POST /v1/start/level      { level: "zero" | "A1".. }   -> Home   (its step is "done": the first questions follow)

/** A question of the level test. POST /v1/test begins one, or gives the open question of one left half way. */
export type Test = {
  run: number;
  n: number;
  of: number;
  sentence: string;
  reading: string | null;
  reading_open: boolean;
  options: Option[];
};
/** POST /v1/test/answer. `option` null is "I don't know". */
export type TestAnswerRequest = { run: number; n: number; option: number | null };
/** The next question, or once the test is over its result: the level, and in `text` what was missed and why. */
export type TestResponse = { test: Test; result: null } | { test: null; result: { level: string; text: Rich } };
// POST /v1/test/leave { run } -> TestResponse with the result so far; before any answer 409 "old": take `start/level`.

// ------------------------------------------------------------------------------------------------------------- home

/** GET /v1/home: everything the first screen shows. `?open=1` when the app was just opened. */
export type Home = {
  step: Step;
  /** Null once the step is "done". */
  start: Start | null;
  /** The rest is null, or empty, until the step is "done". */
  me: Me | null;
  today: Today | null;
  /** The themes he practises now. */
  learning: ThemeBar[];
  words_due: number;
  /** What the coach has to say: an offer that still stands. */
  cards: Card[];
  min_version: string;
};

export type Me = {
  /** No Telegram stands behind him: signing out would lose everything, so it is not offered. */
  guest: boolean;
  ui: Ui;
  /** The language of the explanations. */
  explain: Ui;
  course: string;
  /** In the language of the app: "английский". */
  course_name: string;
  level: string;
  interests: string[];
  /** All there are to pick from. `game` as in the start. */
  interests_offered: { id: string; label: string; game: boolean }[];
  /** Questions a day, and the number chosen that starts with his next day, if any. */
  questions: number;
  questions_next: number | null;
  /** When his day begins, by his own clock: "19:00". */
  time: string;
  zone: string;
  sound: boolean;
  paused: boolean;
  /** The levels he may set by hand now. `act` goes to POST /v1/act. */
  levels: { label: string; act: string }[];
};

export type Today = {
  /** His day of learning, from 1. It begins at his time, not at midnight. */
  day: number;
  /** The day's set: its questions, and how many of them are behind him. */
  total: number;
  done: number;
  /** The set is done. */
  finished: boolean;
  /** Extra exercises on what he missed that are still to come. */
  extras: number;
  /** One more question outside the set can be had. */
  more: boolean;
  /** His answers today, the extra ones too, and how many were right. */
  answered: number;
  right: number;
  /** One thing of his own to open the day with, until its first question is asked. */
  line: Rich | null;
  /** When his next day begins, with the offset. */
  next_at: string;
  /** Days in a row, with today in it once its set is done. */
  streak: number;
  record: number;
  freezes: number;
  /** After his first questions: how many a day and when is still to be asked. */
  settings_due: boolean;
  /** He may say that it is too hard, or too easy: "h" and "e" for POST /v1/act. */
  hard: string | null;
  easy: string | null;
};

export type ThemeRef = { id: string; title: string };
export type ThemeBar = ThemeRef & { counter: number; top: number };

/** News of the coach without a screen of its own: a theme learned, an offer, a new level. */
export type Card = {
  text: Rich;
  /** A tap sends `act` to POST /v1/act. */
  buttons: { label: string; act: string; main: boolean }[];
};
/**
 * POST /v1/act { act }: what the tap brought. A question or a test, when there is one, opens at once. A short test waits
 * for the question that is open: that one comes then, and `toast` says so.
 */
export type ActResponse = {
  toast: string | null;
  cards: Card[];
  question: Question | null;
  test: Test | null;
  me: Me;
  today: Today;
};

// --------------------------------------------------------------------------------------------------------- practice

export type Option = { text: string; reading: string | null };

export type Question = {
  serial: number;
  /** "extra" practises what he missed, "review" an old theme; "test_out" and "level_check" are short tests. */
  purpose: "main" | "extra" | "one_more" | "review" | "check" | "test_out" | "level_check";
  kind: "fill_gap" | "pick_word" | "pick_sentence" | "pick_reply" | "pick_meaning" | "build";
  /** The course, for the language of its texts: "en". */
  lang: string;
  /** What the question shows, ___ where a gap is. */
  sentence: string;
  /** A Russian cue taken apart, "Как сказать: «…»?": its lead without the colon, and what to say. Null for any other. */
  cue: { lead: string; say: string } | null;
  /** How the sentence is read (pinyin), its gap kept; shown at once when `reading_open`, else at a tap. */
  reading: string | null;
  reading_open: boolean;
  /** In Russian, for the first levels only: shown at a tap. */
  translation: string | null;
  /** What he picks from; empty for "build". */
  options: Option[];
  /** The words he builds the sentence from, in the order shown; empty for every other kind. */
  tiles: string[];
  /** The fewest tiles that can be a whole sentence: before that it cannot be handed in. */
  fewest: number;
  /** Some of the tiles are left over. */
  spare: boolean;
  /** The recording heard with the question. `sentence` is then hidden until he asks to read it; for "build" there is
   * nothing to read, and he may say that he cannot listen. */
  sound: string | null;
  /** He has had this question before. */
  repeated: boolean;
  /** The rule may be looked at before answering. */
  rule: boolean;
  /** A new theme: its rule comes first. */
  card: RuleCard | null;
  /** Question n of a short test. */
  run: { n: number; of: number } | null;
  /** On the day's first question: what became of his streak. */
  note: Rich | null;
};

/** POST /v1/next, /v1/more (outside the set), /v1/later (the extras put off): the open question or the next one. */
export type NextResponse = {
  /** Null when there is none: the day is done, or `toast` says why. */
  question: Question | null;
  today: Today;
  cards: Card[];
  toast: string | null;
};
// POST /v1/questions/{serial}/cannot-listen -> NextResponse with the same question to read
// GET  /v1/questions/{serial}/rule          -> RuleCard
// POST /v1/questions/{serial}/report        -> { toast: string }    after it was answered: something is wrong with it

/** POST /v1/questions/{serial}/answer: one of the three. */
export type AnswerRequest = { option: number } | { built: number[] } | { dont_know: true };
/**
 * Errors: 404 "gone", 409 "old" (it cannot be answered now), 410 "expired" (its day has passed, or it names a game and
 * such names are hidden now; the three requests above give this one too).
 */
export type Answered = {
  serial: number;
  outcome: "right" | "wrong" | "dont_know";
  /** He answered it before, in the bot perhaps, and otherwise than now: this is that answer's explanation. */
  again: boolean;
  theme: ThemeRef & { term: string | null };
  /** The correct sentence; `filled` is what stands in its gap, null when it has none to show. */
  full: { before: string; filled: string | null; after: string };
  full_reading: string | null;
  why: string;
  /** His own wrong choice. `why` is null for a sentence he built that is none of the known mistakes. */
  mine: { text: string; reading: string | null; why: string | null } | null;
  /** The other wrong options, folded at first. */
  others: { text: string; reading: string | null; why: string }[];
  /** What he built is right too, though it is not the sentence above. */
  also: string | null;
  /** In Russian, of a sentence he heard and has not read. */
  meaning: string | null;
  /** He built it by ear and missed: that costs him nothing. */
  heard_miss: boolean;
  gloss: { word: string; translation: string } | null;
  /** The recording of the correct sentence, unless he has just heard it. */
  sound: string | null;
  /** How the answer moved its theme; null when it moved none. `days_left`: at the top, the days still needed. */
  counter: { before: number; after: number; top: number; days_left: number | null } | null;
  /** The short test this question was of; `over` when it has ended with this answer. */
  run: { n: number; of: number; over: boolean } | null;
  /** Extra exercises come next: while the day is not finished they may be put off behind its own (POST /v1/later). */
  extras: boolean;
  cards: Card[];
  today: Today;
};

export type RuleCard = {
  theme: string;
  title: string;
  summary: string;
  /** The forms, one a line; run on in one line when `inline`. */
  forms: string[];
  inline: boolean;
  examples: Marked[];
  /** The mistake a Russian speaker makes here. */
  trap: string | null;
};

// ------------------------------------------------------------------------------------------------------------- plan

/** GET /v1/plan */
export type Plan = {
  level: string;
  /** Themes of his level: learned, and in all. */
  passed: number;
  total: number;
  active: ThemeBar[];
  paused: ThemeBar[];
  /** Themes of lower levels that he closes first. */
  gaps: ThemeRef[];
  /** Every theme of his level in its order. */
  themes: ThemeCell[];
  stats: { answers: number; right: number; mistakes: { title: string; hits: number }[] };
};
export type ThemeCell = ThemeRef & {
  /** "known": a check or the test found that he knows it. "next": one of the next three. */
  state: "passed" | "known" | "active" | "paused" | "next" | "ahead";
  /** Starts "I know this", five questions that pass the theme; null when it may not be taken now. */
  test_out: string | null;
};
// GET /v1/themes/{id}/rule -> RuleCard

// ------------------------------------------------------------------------------------------------------------ words

/** GET /v1/words?page=0 , the newest first */
export type Words = { total: number; due: number; pages: number; words: Word[] };
/** GET /v1/words/due, up to ten, the one that has waited longest first: { words: Word[] } */
export type Word = {
  id: number;
  word: string;
  translation: string;
  learned: boolean;
  /** Reviews passed in a row, of `stages` that make it learned. */
  stage: number;
  stages: number;
  due_day: number;
  /** The sentence it came from. */
  example: string | null;
};
// POST /v1/words/{id} { due_day, known } -> { due: number }     `due_day` names the review: a second tap changes nothing

// --------------------------------------------------------------------------------------------------------- settings

/** PATCH /v1/settings: any of these. `first` answers the questions asked after the first set (`settings_due`). */
export type SettingsRequest = {
  ui?: Ui;
  explain?: Ui;
  sound?: boolean;
  questions?: 1 | 3 | 5 | 10;
  time?: string;
  zone?: string;
  interests?: string[];
  paused?: boolean;
  first?: true;
};
export type SettingsResponse = { me: Me; today: Today; toast: string | null };
// DELETE /v1/session -> 204   signs this phone out
// DELETE /v1/me      -> 204   deletes him and everything of his, in the bot too

/** Every refusal: a code for the app, and at times a line to show, in his language. 401 "session": start again. */
export type Refusal = { error: string; text?: string };
