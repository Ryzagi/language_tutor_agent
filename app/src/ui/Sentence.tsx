import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, { FadeIn, LinearTransition, useReducedMotion } from 'react-native-reanimated';

import { useT } from '@/i18n';
import { color, maxScale, round, type } from '@/theme';

import { Txt } from './Txt';
import { pieces, sizeFor, split, turns, type Piece } from './words';

type Props = {
  /** With ___ where the gap is. */
  text: string;
  /** What stands in the gap now; null leaves it open. */
  filled?: string | null;
  /** The language of the sentence: "en". */
  lang?: string;
  size?: number;
  label?: string;
};

const SPACE = 0.28;

/**
 * A sentence to learn from. Its gap is a yellow block, and the right word fills that block once he has answered.
 * Every word is a box of its own, since a block with round corners cannot stand inside a line of text on both systems.
 */
export function Sentence({ text, filled = null, lang, size = sizeFor(text), label }: Props) {
  const { blank } = useT().common;
  const said = label ?? text.replace(/_{3,}/, filled ?? blank);
  return (
    <View accessible accessibilityRole="text" accessibilityLabel={said} accessibilityLanguage={lang} style={{ gap: size * 0.3 }}>
      {turns(text).map((turn, i) => (
        <Turn key={i} who={turn.who} text={turn.text} filled={filled} size={size} />
      ))}
    </View>
  );
}

function Turn({ who, text, filled, size }: { who: string | null; text: string; filled: string | null; size: number }) {
  const { before, after } = split(text);
  const head = pieces(before);
  const tail = after === null ? [] : pieces(after);
  // What touches the gap must not be parted from it: "¡___" and "___."
  const lead = after !== null && head.length && !/\s$/.test(before) ? head.pop() : undefined;
  const trail = tail.length && after !== null && !/^\s/.test(after) ? tail.shift() : undefined;
  return (
    <View>
      {who && (
        <Txt as="label" tone="grey" style={{ marginBottom: 1 }}>
          {who}
        </Txt>
      )}
      <View style={styles.line}>
        {head.map((p, i) => (
          <Word key={`h${i}`} piece={p} size={size} />
        ))}
        {after !== null && (
          <View style={[styles.together, { marginRight: trail?.tight || (!trail && !tail.length) ? 0 : size * SPACE }]}>
            {lead && <Word piece={{ ...lead, tight: true }} size={size} />}
            <Gap filled={filled} size={size} />
            {trail && <Word piece={{ ...trail, tight: true }} size={size} />}
          </View>
        )}
        {tail.map((p, i) => (
          <Word key={`t${i}`} piece={p} size={size} />
        ))}
      </View>
    </View>
  );
}

const letters = (size: number) => ({ ...type.title, fontWeight: '700', fontSize: size, lineHeight: Math.round(size * 1.36), letterSpacing: -size * 0.022 }) as const;

const Word = ({ piece, size }: { piece: Piece; size: number }) => (
  <Txt style={[letters(size), { marginRight: piece.tight ? 0 : size * SPACE }]}>{piece.text}</Txt>
);

function Gap({ filled, size }: { filled: string | null; size: number }) {
  const still = useReducedMotion();
  // Open, it has no text to stretch it, and grows with the phone's text size all the same.
  const tall = size * Math.min(useWindowDimensions().fontScale, maxScale);
  const box = { borderRadius: round.block, minHeight: tall * 1.2 };
  return (
    <Animated.View layout={still ? undefined : LinearTransition.duration(220)} style={[styles.gap, box, filled === null ? { width: tall * 3.6 } : styles.full]}>
      {filled !== null && (
        // The block takes the width of its word first, and then the word comes up in it.
        <Animated.View entering={still ? undefined : FadeIn.delay(150).duration(170)}>
          <Txt style={letters(size)}>{filled}</Txt>
        </Animated.View>
      )}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  line: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center' },
  together: { flexDirection: 'row', alignItems: 'center', maxWidth: '100%' },
  gap: { backgroundColor: color.sun, overflow: 'hidden', flexShrink: 1 },
  full: { paddingHorizontal: 9 },
});
