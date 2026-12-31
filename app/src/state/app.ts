/**
 * What the app knows between screens: who is signed in, the last answer about his day, and the language it speaks.
 * The server is the only place where his learning is kept; this is the last look at it, thrown away with the app.
 */
import * as SecureStore from 'expo-secure-store';
import { useSyncExternalStore } from 'react';

import { api, Trouble } from '@/api';
import { setToken, version } from '@/api/client';
import type { Card, Home, Me, Today, Ui } from '@/api/types';
import { phoneUi } from '@/i18n/phone';
import { clearReminders } from '@/reminders';
import { phoneZone } from '@/zone';

export type AppState = {
  /** "opening" until it is known who he is; "out" with nobody signed in; "broken" when the server gave no answer. */
  phase: 'opening' | 'out' | 'in' | 'broken' | 'outdated';
  ui: Ui;
  home: Home | null;
  /** News he was told while he answered and has not read yet, or not answered. The server does not send it again. */
  told: Card[];
  trouble: Trouble | null;
  /** The start is just behind him: his first questions open at once, without a stop at the first screen. */
  first: boolean;
};

const TOKEN = 'token';
const UI = 'ui';
/** Requests for his day within this time of each other, in milliseconds, are one: several screens may want it at once. */
const TOGETHER = 1000;

let state: AppState = { phase: 'opening', ui: 'ru', home: null, told: [], trouble: null, first: false };
let loadedAt = 0;
/** Counts what is said of him, so that an answer on its way meanwhile is known to be older. */
let said = 0;
/** The request for his day that is on its way; when it was sent, and how many there have been. */
let asking: Promise<void> | null = null;
let sentAt = 0;
let asks = 0;
/** He has just opened the app, and the server has not been told. */
let opening = false;
const listeners = new Set<() => void>();

function set(patch: Partial<AppState>): void {
  state = { ...state, ...patch };
  listeners.forEach((tell) => tell());
}

export const getApp = (): AppState => state;

const subscribe = (tell: () => void): (() => void) => {
  listeners.add(tell);
  return () => listeners.delete(tell);
};

/** A part of the state; the component draws again when that part changes. */
export function useApp<T>(pick: (s: AppState) => T): T {
  return useSyncExternalStore(subscribe, () => pick(state));
}

/** Where he belongs now: the screen that opens when the app does, and when the one he is on closes to him. */
export function place({ phase, home }: AppState): '/trouble' | '/welcome' | '/language' | '/interests' | '/level' | '/test' | '/today' {
  if (phase === 'broken' || phase === 'outdated') return '/trouble';
  if (phase !== 'in' || !home) return '/welcome';
  return home.step === 'done' ? '/today' : `/${home.step}`;
}

/** The learner and his day. Only for screens behind the start, where both are known. */
export function useLearner(): { home: Home; me: Me; today: Today } {
  const home = useApp((s) => s.home);
  if (!home?.me || !home.today) throw new Error('no learner yet');
  return { home, me: home.me, today: home.today };
}

/** As the app opens, and again while that has not worked: find the session kept on this phone and ask for his day. */
export async function open(): Promise<void> {
  try {
    const kept = SecureStore.getItem(UI);
    set({ ui: kept === 'ru' || kept === 'en' ? kept : phoneUi() });
    const token = await SecureStore.getItemAsync(TOKEN);
    if (!token) return set({ phase: 'out' });
    setToken(token);
  } catch {
    // Not the same as nobody: a new session would take the place of the one that could not be read this once.
    return fail(new Trouble('phone', 0));
  }
  await load(true);
}

/** Ask for his day again. `opened` when the app has just been opened, which the server counts. */
export function load(opened = false): Promise<void> {
  if (state.phase === 'out') return Promise.resolve();
  opening ||= opened;
  // One sent a moment ago may be older than what he has done: it asks once more. One that hangs gives way to a new one.
  if (asking && Date.now() - sentAt < TOGETHER) said++;
  else asking = ask(++asks);
  return asking;
}

async function ask(mine: number): Promise<void> {
  try {
    let before: number;
    let home: Home;
    do {
      before = said;
      sentAt = Date.now();
      const opened = opening;
      opening = false;
      home = await api.home(opened);
      if (mine !== asks) return;
      // Again when something newer has been said of him while this was on its way.
    } while (before !== said);
    asking = null;
    takeHome(home);
  } catch (e) {
    if (mine !== asks) return;
    asking = null;
    fail(e);
  }
}

/** News from two places, each piece once. */
export const together = (first: Card[], then: Card[]): Card[] => [...without(first, then), ...then];
const without = (cards: Card[], others: Card[]) => cards.filter((c) => !others.some((other) => same(c, other)));
/** An offer is known by its buttons too: it may have come in another language. */
const same = (a: Card, b: Card) => a.text === b.text || (a.buttons.length > 0 && a.buttons[0]!.act === b.buttons[0]?.act);

/** What the coach has to say to him on the first screen: what he has not read, and what came with his day. */
export function useNews(): Card[] {
  const told = useApp((s) => s.told);
  const cards = useApp((s) => s.home?.cards);
  return together(told, cards ?? []);
}

/** News he leaves unread waits for him on the first screen. */
export function keep(news: Card[]): void {
  if (state.home && news.length > 0) set({ told: together(state.told, news) });
}

/** He has tapped the button `act`: the card it stands on is answered. */
export function heard(act: string): void {
  if (!state.home) return;
  const open = (c: Card) => !c.buttons.some((b) => b.act === act);
  set({ told: state.told.filter(open), home: { ...state.home, cards: state.home.cards.filter(open) } });
}

/** He has seen these, and there is nothing to answer. */
export const read = (news: Card[]): void => set({ told: without(state.told, news) });

/** Ask again only when what is shown may be out of date: ten minutes old, or his next day has begun. */
export async function freshen(opened = false): Promise<void> {
  if (state.phase === 'broken') return open();
  if (state.phase !== 'in') return;
  const next = state.home?.today?.next_at;
  if (Date.now() - loadedAt > 600_000 || (next && Date.parse(next) <= Date.now())) await (opened ? load(true) : (asking ?? load()));
}

/** `first` when this answer ended the start. */
export function takeHome(home: Home, first = false): void {
  loadedAt = Date.now();
  said++;
  if (olderThan(version, home.min_version)) return set({ phase: 'outdated' });
  if (home.me) speak(home.me.ui);
  set({ phase: 'in', home, told: without(state.told, home.cards), trouble: null, first });
}

/** His first questions were opened. */
export const begun = (): void => set({ first: false });

/** What any other answer says of him or of his day. */
export function take(patch: Partial<Pick<Home, 'me' | 'today' | 'words_due' | 'learning'>>): void {
  if (!state.home) return;
  said++;
  if (patch.me) speak(patch.me.ui);
  set({ home: { ...state.home, ...patch } });
}

/** A new learner, or with `code` the one the bot gave it to. */
export async function signIn(code?: string): Promise<void> {
  const { token, home } = await api.signIn({ ui: state.ui, zone: phoneZone() ?? 'Europe/Moscow', ...(code ? { code } : {}) });
  // A phone that cannot keep it lets him learn until the app is closed; asked again, the server would make one more of him.
  await SecureStore.setItemAsync(TOKEN, token).catch(() => undefined);
  setToken(token);
  takeHome(home);
}

/** Forget the session on this phone. The caller has told the server, if it could be told. */
export async function forget(): Promise<void> {
  // First of all: whatever is still on its way for him is for nobody now.
  setToken(null);
  asks++;
  asking = null;
  await SecureStore.deleteItemAsync(TOKEN).catch(() => undefined);
  await clearReminders();
  set({ phase: 'out', home: null, told: [], trouble: null, first: false });
}

/** The language of the app itself. */
export function speak(ui: Ui): void {
  if (ui === state.ui) return;
  try {
    SecureStore.setItem(UI, ui);
  } catch {
    // The server knows it too.
  }
  set({ ui });
}

/** A failure that is about the session and not about one screen is handled here; true when it was. */
export function lostSession(e: unknown): boolean {
  if (!(e instanceof Trouble) || (e.code !== 'session' && e.code !== 'left')) return false;
  if (e.code === 'session' && state.phase !== 'out') void forget();
  return true;
}

function fail(e: unknown): void {
  if (lostSession(e)) return;
  const trouble = e instanceof Trouble ? e : new Trouble('fault', 0);
  // A day already on the screen stays there: an old look is better than an error page.
  set(state.home ? { trouble } : { phase: 'broken', trouble });
}

/** The oldest version the server still speaks with, as he hears of it before he has signed in. */
export function heed(least: string): void {
  if (olderThan(version, least)) set({ phase: 'outdated' });
}

/** "0.9.0" is older than "0.10.0". */
export function olderThan(mine: string, least: string): boolean {
  const [a, b] = [mine, least].map((v) => v.split('.').map(Number)) as [number[], number[]];
  for (let i = 0; i < 3; i++) if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) < (b[i] ?? 0);
  return false;
}
