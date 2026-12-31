import { read } from './markup';

const flat = (source: string) => read(source).map((b) => [b.quote ? (b.folded ? 'fold' : 'quote') : 'text', b.runs.map((r) => r.text + (r.styles.length ? `/${r.styles.join('')}` : '')).join('|')]);

it('reads bold, italics and what is hidden', () => {
  expect(flat('🎉 <b>Тема выучена: <i>will</i></b> &lt;ok&gt; &amp; <tg-spoiler>да</tg-spoiler>')).toEqual([['text', '🎉 |Тема выучена: /b|will/bi| <ok> & |да/hidden']]);
});

it('sets quotes apart and drops the empty lines around them', () => {
  expect(flat('Верно.\n\n<blockquote>have <b>taken</b></blockquote>\n\n<blockquote expandable>раз\nдва</blockquote>\nДальше?')).toEqual([
    ['text', 'Верно.'],
    ['quote', 'have |taken/b'],
    ['fold', 'раз\nдва'],
    ['text', 'Дальше?'],
  ]);
});

it('shows a broken text as well as it can', () => {
  expect(flat('5 < 6 и <b>жирно')).toEqual([['text', '5 |<| 6 и |жирно/b']]);
  expect(flat('</b>просто <a href="x">ссылка</a>')).toEqual([['text', 'просто |ссылка']]);
});
