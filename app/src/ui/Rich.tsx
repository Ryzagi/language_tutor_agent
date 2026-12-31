import { useState } from 'react';
import { Pressable, StyleSheet, View, type TextStyle } from 'react-native';

import { useT } from '@/i18n';
import { color, gap, round, type Color, type Type } from '@/theme';

import { Icon } from './Icon';
import { read, type Block, type Style } from './markup';
import { Txt } from './Txt';

const looks: Record<Style, TextStyle> = {
  b: { fontWeight: '700' },
  i: { fontStyle: 'italic' },
  u: { textDecorationLine: 'underline' },
  s: { textDecorationLine: 'line-through' },
  code: { fontWeight: '700' },
  hidden: {},
};

/** A text of the server's with its markup: bold, quotes, folded quotes, and words hidden until they are touched. */
export function Rich({ text, as = 'body', tone = 'ink', strong = tone, quote = color.mist }: { text: string; as?: Type; tone?: Color; /** What is bold. */ strong?: Color; quote?: string }) {
  return (
    <View style={{ gap: gap.m }}>
      {read(text).map((block, i) =>
        block.quote ? (
          <Quote key={i} block={block} as={as} ground={quote} />
        ) : (
          <Runs key={i} block={block} as={as} tone={tone} strong={strong} />
        ),
      )}
    </View>
  );
}

function Runs({ block, as, tone, strong = tone, lines }: { block: Block; as: Type; tone: Color; strong?: Color; lines?: number }) {
  const [open, setOpen] = useState(false);
  return (
    <Txt as={as} tone={tone} numberOfLines={lines}>
      {block.runs.map((run, i) => {
        const hidden = run.styles.includes('hidden') && !open;
        return (
          <Txt key={i} as={as} tone={run.styles.includes('b') ? strong : tone} onPress={hidden ? () => setOpen(true) : undefined} style={[run.styles.map((s) => looks[s]), hidden && styles.hidden]}>
            {run.text}
          </Txt>
        );
      })}
    </Txt>
  );
}

function Quote({ block, as, ground }: { block: Block; as: Type; ground: string }) {
  const t = useT().common;
  const [open, setOpen] = useState(!block.folded);
  if (!block.folded) return <View style={[styles.quote, { backgroundColor: ground }]}>{<Runs block={block} as={as} tone="ink" />}</View>;
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ expanded: open }} accessibilityHint={open ? undefined : t.show} onPress={() => setOpen(!open)} style={[styles.quote, styles.fold, { backgroundColor: ground }]}>
      <View style={{ flex: 1 }}>
        <Runs block={block} as={as} tone="ink" lines={open ? undefined : 3} />
      </View>
      <View style={open && { transform: [{ rotate: '180deg' }] }}>
        <Icon name="down" size={18} ink={color.grey} />
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  quote: { borderRadius: round.button, paddingHorizontal: gap.l, paddingVertical: gap.m },
  fold: { flexDirection: 'row', gap: gap.s, alignItems: 'flex-end' },
  // The colour of its ground: Android draws a transparent text in the usual one.
  hidden: { color: color.line, backgroundColor: color.line },
});
