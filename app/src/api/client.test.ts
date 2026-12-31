import { call, setToken, Trouble } from './client';

const answers = (...list: (Error | { status: number; body: string })[]) => {
  const fetch = jest.fn(async (_url: string, _init: RequestInit) => {
    const next = list.shift();
    if (!next || next instanceof Error) throw next ?? new Error('no more answers');
    return { status: next.status, text: async () => next.body } as Response;
  });
  globalThis.fetch = fetch as unknown as typeof globalThis.fetch;
  return fetch;
};
const ok = (value: unknown) => ({ status: 200, body: JSON.stringify(value) });
const trouble = (p: Promise<unknown>) => p.then(() => null, (e: Trouble) => [e.code, e.status, e.text]);

beforeEach(() => {
  jest.useFakeTimers({ advanceTimers: 100 });
  setToken('t0ken');
});
afterEach(() => jest.useRealTimers());

it('sends the token, the version and the body', async () => {
  const fetch = answers(ok({ a: 1 }));
  await expect(call('POST', '/v1/act', { act: 'x' })).resolves.toEqual({ a: 1 });
  const [url, init] = fetch.mock.calls[0]!;
  expect(url).toMatch(/^http:\/\/[^/]+\/v1\/act$/);
  expect(init).toMatchObject({ method: 'POST', body: '{"act":"x"}', headers: { Authorization: 'Bearer t0ken', 'X-Langcher': expect.stringMatching(/^(ios|android)\/\d/) } });
});

it('tries once more when an answer was lost, but never when a learner is made', async () => {
  let fetch = answers(new Error('net'), ok(1));
  await expect(call('POST', '/v1/next', {})).resolves.toBe(1);
  expect(fetch).toHaveBeenCalledTimes(2);
  fetch = answers(new Error('net'), ok(1));
  expect(await trouble(call('POST', '/v1/session', {}, true))).toEqual(['offline', 0, null]);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('says of a refusal whether it came to a second try, for the first may have got through', async () => {
  const gone = { status: 401, body: '{"error":"session"}' };
  answers(new Error('net'), gone, gone);
  for (const again of [true, false]) await expect(call('DELETE', '/v1/me')).rejects.toMatchObject({ code: 'session', again });
});

it('does not wait a second time for a connection that hangs', async () => {
  const fetch = jest.fn((_url: string, { signal }: RequestInit) => new Promise((_, no) => signal!.addEventListener('abort', () => no(new Error('aborted')))));
  globalThis.fetch = fetch as unknown as typeof globalThis.fetch;
  const asked = trouble(call('GET', '/v1/home'));
  await jest.advanceTimersByTimeAsync(15_000);
  expect(await asked).toEqual(['offline', 0, null]);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('drops what comes for a session that has ended, and never asks again in the name of the next one', async () => {
  answers(ok('his day'));
  let asked = trouble(call('GET', '/v1/home'));
  setToken(null);
  expect(await asked).toEqual(['left', 0, null]);

  answers({ status: 401, body: '{"error":"session"}' });
  asked = trouble(call('GET', '/v1/home'));
  setToken('another');
  expect(await asked).toEqual(['left', 0, null]);

  const fetch = answers(new Error('net'), ok(1));
  asked = trouble(call('PATCH', '/v1/settings', { paused: true }));
  await jest.advanceTimersByTimeAsync(300);
  setToken('one more');
  expect(await asked).toEqual(['left', 0, null]);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("gives the server's own code and line", async () => {
  answers({ status: 409, body: '{"error":"old"}' });
  expect(await trouble(call('POST', '/v1/next', {}))).toEqual(['old', 409, null]);
  answers({ status: 400, body: '{"error":"soon","text":"Скоро."}' });
  expect(await trouble(call('PUT', '/v1/start/language', {}))).toEqual(['soon', 400, 'Скоро.']);
});

it('takes a page that is not ours for no connection', async () => {
  answers({ status: 200, body: '<html>Wi-Fi login' }, { status: 502, body: '<html>Bad gateway' });
  expect(await trouble(call('GET', '/v1/home'))).toEqual(['offline', 502, null]);
});

it('reads an empty answer', async () => {
  answers({ status: 204, body: '' });
  await expect(call('DELETE', '/v1/me')).resolves.toBeNull();
});
