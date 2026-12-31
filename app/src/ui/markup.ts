/** Reads the little markup the server's texts carry, the same that Telegram takes. */

export type Style = 'b' | 'i' | 'u' | 's' | 'code' | 'hidden';
export type Run = { text: string; styles: Style[] };
export type Block = { quote: boolean; folded: boolean; runs: Run[] };

const TOKEN = /<(\/?)([a-z-]+)([^>]*)>|([^<]+|<)/gi;
const names: Record<string, Style> = { b: 'b', strong: 'b', i: 'i', em: 'i', u: 'u', s: 's', code: 'code', 'tg-spoiler': 'hidden' };
const entities: Record<string, string> = { lt: '<', gt: '>', amp: '&', quot: '"', '#x27': "'", '#39': "'" };

export const plain = (text: string): string => text.replace(/&([a-z0-9#]+);/gi, (all, name: string) => entities[name.toLowerCase()] ?? all);

export function read(source: string): Block[] {
  const blocks: Block[] = [{ quote: false, folded: false, runs: [] }];
  const open: Style[] = [];
  for (const [, closing, tag, rest, text] of source.matchAll(TOKEN)) {
    const now = blocks[blocks.length - 1]!;
    if (text !== undefined) now.runs.push({ text: plain(text), styles: [...open] });
    else if (tag?.toLowerCase() === 'blockquote') blocks.push({ quote: !closing, folded: !closing && /expandable/.test(rest ?? ''), runs: [] });
    else {
      const style = names[tag?.toLowerCase() ?? ''];
      if (!style) continue;
      if (closing) open.splice(open.lastIndexOf(style), open.includes(style) ? 1 : 0);
      else open.push(style);
    }
  }
  return blocks.map(trimmed).filter((b) => b.runs.length > 0);
}

/** Without the empty lines at its two ends, which the space between blocks takes the place of. */
function trimmed(block: Block): Block {
  const runs = block.runs.map((r) => ({ ...r }));
  while (runs[0] && !(runs[0].text = runs[0].text.trimStart())) runs.shift();
  for (let last = runs[runs.length - 1]; last && !(last.text = last.text.trimEnd()); last = runs[runs.length - 1]) runs.pop();
  return { ...block, runs };
}
