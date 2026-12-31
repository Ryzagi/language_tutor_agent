/** Every request the app makes, by name. The shapes are in `types.ts`. */
import { call } from './client';
import type {
  ActResponse,
  Answered,
  AnswerRequest,
  Hello,
  Home,
  NextResponse,
  Plan,
  RuleCard,
  SessionRequest,
  SessionResponse,
  SettingsRequest,
  SettingsResponse,
  TestAnswerRequest,
  TestResponse,
  Word,
  Words,
} from './types';

export { Trouble } from './client';

export const api = {
  hello: () => call<Hello>('GET', '/v1/hello'),
  signIn: (body: SessionRequest) => call<SessionResponse>('POST', '/v1/session', body, true),
  signOut: () => call<null>('DELETE', '/v1/session'),
  deleteMe: () => call<null>('DELETE', '/v1/me'),

  home: (opened: boolean) => call<Home>('GET', opened ? '/v1/home?open=1' : '/v1/home'),

  setLanguage: (language: string) => call<Home>('PUT', '/v1/start/language', { language }),
  setInterests: (interests: string[]) => call<Home>('PUT', '/v1/start/interests', { interests }),
  setLevel: (level: string) => call<Home>('POST', '/v1/start/level', { level }),
  test: () => call<TestResponse>('POST', '/v1/test', {}),
  testAnswer: (body: TestAnswerRequest) => call<TestResponse>('POST', '/v1/test/answer', body),
  testLeave: (run: number) => call<TestResponse>('POST', '/v1/test/leave', { run }),

  next: () => call<NextResponse>('POST', '/v1/next', {}),
  more: () => call<NextResponse>('POST', '/v1/more', {}),
  later: () => call<NextResponse>('POST', '/v1/later', {}),
  answer: (serial: number, body: AnswerRequest) => call<Answered>('POST', `/v1/questions/${serial}/answer`, body),
  cannotListen: (serial: number) => call<NextResponse>('POST', `/v1/questions/${serial}/cannot-listen`, {}),
  questionRule: (serial: number) => call<RuleCard>('GET', `/v1/questions/${serial}/rule`),
  report: (serial: number) => call<{ toast: string }>('POST', `/v1/questions/${serial}/report`, {}),
  act: (act: string) => call<ActResponse>('POST', '/v1/act', { act }),

  plan: () => call<Plan>('GET', '/v1/plan'),
  themeRule: (id: string) => call<RuleCard>('GET', `/v1/themes/${encodeURIComponent(id)}/rule`),

  words: (page: number) => call<Words>('GET', `/v1/words?page=${page}`),
  wordsDue: () => call<{ words: Word[] }>('GET', '/v1/words/due'),
  reviewWord: (id: number, due_day: number, known: boolean) =>
    call<{ due: number }>('POST', `/v1/words/${id}`, { due_day, known }),

  settings: (body: SettingsRequest) => call<SettingsResponse>('PATCH', '/v1/settings', body),
};
