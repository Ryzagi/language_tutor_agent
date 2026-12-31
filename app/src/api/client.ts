/**
 * One request to the server: its address, the session's token, a time limit, and one more try when an answer was lost
 * on the way. Trying again is safe, since the server answers a repeated request with what the first one brought. Only
 * the request that makes a new learner is never repeated.
 */
import Constants from 'expo-constants';
import { Platform } from 'react-native';

import type { Refusal } from './types';

export const version = Constants.expoConfig?.version ?? '0.0.0';

const LIMIT = 15_000;
const PAUSE = 700;
/** A connection that failed as fast as this is tried again. One that hung for longer would only hang once more. */
const QUICK = 5000;

/**
 * Why a request brought nothing. `code` is the server's own, or one of the app's: "offline" when the server was never
 * reached, "left" when the session it was asked for has ended since, "phone" when the phone would not tell who he is.
 */
export class Trouble extends Error {
  /** An earlier try of the same request brought no answer. The server may have done what it asked for all the same. */
  again = false;

  constructor(
    readonly code: string,
    readonly status: number,
    /** A line of the server's to show, in his language. */
    readonly text: string | null = null,
  ) {
    super(code);
  }
}

/** The dev server: on the machine that runs the bundler, which a simulator, an emulator and a phone each see. */
function devAddress(): string {
  if (!__DEV__) throw new Error('EXPO_PUBLIC_API_URL was not set for this build, so it does not know its server');
  const host = Constants.expoConfig?.hostUri?.split(':')[0];
  const here = !host || host === 'localhost' || host === '127.0.0.1';
  const port = process.env.EXPO_PUBLIC_API_PORT ?? '8787';
  return `http://${here ? (Platform.OS === 'android' ? '10.0.2.2' : '127.0.0.1') : host}:${port}`;
}

export const address = process.env.EXPO_PUBLIC_API_URL ?? devAddress();

let token: string | null = null;
export const setToken = (value: string | null): void => {
  token = value;
};

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export async function call<T>(method: Method, path: string, body?: object, once = false): Promise<T> {
  const mine = token;
  const began = Date.now();
  try {
    return await ofMine(mine, send<T>(method, path, body));
  } catch (e) {
    const lost = e instanceof Trouble && (e.code === 'offline' || e.code === 'down');
    if (!lost || once || Date.now() - began > QUICK) throw e;
    await new Promise((go) => setTimeout(go, PAUSE));
    return ofMine(mine, mine === token ? send<T>(method, path, body) : Promise.reject(e)).catch((late: unknown) => {
      if (late instanceof Trouble) late.again = true;
      throw late;
    });
  }
}

/** What comes for a session that has ended since, or has made way for another, says nothing to the one there is now. */
async function ofMine<T>(mine: string | null, answer: Promise<T>): Promise<T> {
  const value = await answer.catch((e: unknown) => {
    throw mine === token ? e : new Trouble('left', 0);
  });
  if (mine !== token) throw new Trouble('left', 0);
  return value;
}

async function send<T>(method: Method, path: string, body?: object): Promise<T> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), LIMIT);
  let status: number;
  let text: string;
  try {
    const answer = await fetch(address + path, {
      method,
      signal: stop.signal,
      headers: {
        'X-Langcher': `${Platform.OS}/${version}`,
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    status = answer.status;
    text = await answer.text();
  } catch {
    throw new Trouble('offline', 0);
  } finally {
    clearTimeout(timer);
  }
  let value: unknown = null;
  try {
    value = text ? JSON.parse(text) : null;
  } catch {
    // Not ours: a hotel's login page, or a proxy's error page. It is as if the server had not been reached.
    throw new Trouble('offline', status);
  }
  if (status >= 200 && status < 300) return value as T;
  const refusal = (value ?? {}) as Partial<Refusal>;
  throw new Trouble(refusal.error ?? (status >= 502 ? 'down' : 'fault'), status, refusal.text ?? null);
}
