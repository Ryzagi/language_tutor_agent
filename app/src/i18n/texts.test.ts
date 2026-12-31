import { textsOf } from '.';

/** Every text with the path to it; a text that is made from numbers is made from a few of them. */
function all(node: unknown, path = ''): [string, string][] {
  if (typeof node === 'string') return [[path, node]];
  if (typeof node === 'function') {
    return [1, 2, 5, 21].flatMap((n) => {
      try {
        const made: unknown = node(n, n + 3, n + 7);
        return typeof made === 'string' ? ([[`${path}(${n})`, made]] as [string, string][]) : [];
      } catch {
        return [];
      }
    });
  }
  if (node && typeof node === 'object') return Object.entries(node).flatMap(([k, v]) => all(v, `${path}.${k}`));
  return [];
}

const ru = all(textsOf('ru'));
const en = all(textsOf('en'));

it('has no long dash in English', () => expect(en.filter(([, t]) => /[—–]/.test(t))).toEqual([]));
it('has no Russian left in the English texts', () => expect(en.filter(([, t]) => /[а-яё]/i.test(t) && !/Русский/.test(t))).toEqual([]));
it('never speaks to him in a form that has a gender', () => {
  // "ты выбрал", "уверен", "готов", "сам": the past tense and short adjectives after "ты".
  expect(ru.filter(([, t]) => /(^|[^а-яё])ты (не |уже |ещё |сам )?[а-яё]+(л|ла|ся|лась|ен|на|ов|ова)([^а-яё]|$)/i.test(t))).toEqual([]);
});
it('leaves no text empty', () => expect([...ru, ...en].filter(([, t]) => !t.trim())).toEqual([]));
