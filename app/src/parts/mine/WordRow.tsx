import { useState } from 'react';
import { Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { Word } from '@/api/types';
import { useT } from '@/i18n';
import { color, gap, maxScale } from '@/theme';
import { Cells, Txt } from '@/ui';

import { Whole } from './Whole';

/** A line of the word. How far it is stands in the middle of the first one, however large the phone's text is. */
const LINE = 28;

/**
 * A word, its translation, and how far it is. One that is due hides its translation behind the yellow block, as the
 * review does; a tap fills the block and opens the sentence the word came from.
 */
export function WordRow({ word: w, due, lang }: { word: Word; due: boolean; lang: string }) {
  const t = useT().mine.words;
  const [open, setOpen] = useState(false);
  const scale = Math.min(useWindowDimensions().fontScale, maxScale);
  const hidden = due && !open;
  const said = [w.word, hidden ? t.hidden : w.translation, w.learned ? t.learned : t.stage(w.stage, w.stages), open && w.example].filter(Boolean).join(', ');
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={said}
      accessibilityHint={open || !w.example ? undefined : t.showSentence}
      accessibilityState={{ expanded: open }}
      disabled={!due && !w.example}
      onPress={() => setOpen(!open)}
      style={({ pressed }) => [styles.row, pressed && { opacity: 0.6 }]}
    >
      <View style={styles.line}>
        <Whole text={w.word} as="title" accessibilityLanguage={lang} style={styles.word} />
        <View style={[styles.far, { height: LINE * scale }, !w.learned && { width: w.stages * 13 }]}>
          {w.learned ? (
            <Txt as="small" tone="grey">
              {t.learned}
            </Txt>
          ) : (
            <Cells of={w.stages} full={w.stage} height={6} />
          )}
        </View>
      </View>
      {due ? (
        <View style={[styles.gap, hidden && { minWidth: Math.min(220, 28 + w.translation.length * 8) }]}>
          <Txt style={hidden && { opacity: 0 }} numberOfLines={hidden ? 1 : undefined}>
            {hidden ? ' ' : w.translation}
          </Txt>
        </View>
      ) : (
        <Txt tone="grey">{w.translation}</Txt>
      )}
      {open && w.example && (
        <Txt accessibilityLanguage={lang} style={{ marginTop: gap.s }}>
          {w.example}
        </Txt>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: { paddingVertical: gap.m, minHeight: 64 },
  line: { flexDirection: 'row', gap: gap.l },
  word: { flex: 1, fontSize: 22, lineHeight: LINE, letterSpacing: -0.5, fontWeight: '700' },
  far: { justifyContent: 'center' },
  gap: { alignSelf: 'flex-start', maxWidth: '100%', backgroundColor: color.sun, borderRadius: 7, paddingHorizontal: 8, paddingVertical: 1, marginTop: 2 },
});
