import { pieces, sizeFor, split, turns } from './words';

const said = (text: string) => pieces(text).map((p) => p.text);

describe('split', () => {
  it('parts a sentence at its gap', () => {
    expect(split('Where ___ you from?')).toEqual({ before: 'Where ', after: ' you from?' });
    expect(split('Are you tired?')).toEqual({ before: 'Are you tired?', after: null });
  });
});

describe('turns', () => {
  it('gives each speaker a line', () => {
    expect(turns('A: 您好，客服！ B: 我不是客服。 A: 对不起！')).toEqual([
      { who: 'A', text: '您好，客服！' },
      { who: 'B', text: '我不是客服。' },
      { who: 'A', text: '对不起！' },
    ]);
    expect(turns("Receptionist: Would you mind? Rita: No, of course not. Leo: Not at all.").map((t) => t.who)).toEqual(['Receptionist', 'Rita', 'Leo']);
    expect(turns('Pablo: He terminado. Ana: ¡___ por el proyecto!')[1]).toEqual({ who: 'Ana', text: '¡___ por el proyecto!' });
  });
  it('leaves other colons alone', () => {
    for (const text of ['See you on Friday: bring snacks.', 'One ring meant "Buy bread". Two meant one thing: "I love you".', "He asked. Listen: it's late."]) {
      expect(turns(text)).toEqual([{ who: null, text }]);
    }
  });
});

describe('pieces', () => {
  it('keeps words whole and Chinese in single characters with their signs', () => {
    expect(said("This one isn't mine.")).toEqual(['This', 'one', "isn't", 'mine.']);
    expect(said('不是，我叫Anna。')).toEqual(['不', '是，', '我', '叫', 'Anna。']);
    expect(said('他说：“你好！”')).toEqual(['他', '说：', '“你', '好！”']);
  });
  it('puts a space between words only', () => {
    expect(pieces('to go').map((p) => p.tight)).toEqual([false, true]);
    expect(pieces('to go ').map((p) => p.tight)).toEqual([false, false]);
    expect(pieces('你好').map((p) => p.tight)).toEqual([true, true]);
  });
});

it('sets longer sentences smaller', () => {
  expect(sizeFor('Where are my keys?')).toBeGreaterThan(sizeFor('x'.repeat(90)));
  expect(sizeFor('x'.repeat(90))).toBeGreaterThan(sizeFor('x'.repeat(150)));
  expect(sizeFor('你'.repeat(40))).toBeLessThan(sizeFor('x'.repeat(40)));
});
