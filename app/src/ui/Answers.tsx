import { Pressable, StyleSheet, View } from 'react-native';

import type { Option } from '@/api/types';
import { color, round } from '@/theme';

import { Txt } from './Txt';

type Props = {
  options: Option[];
  /** The one he has touched: it turns to ink, and none can be touched any more. */
  picked: number | null;
  /** Something else was handed in: none can be touched, and none is his. */
  off?: boolean;
  onPick: (index: number) => void;
  lang?: string;
};

const wide = (text: string): number => [...text].reduce((n, c) => n + (c > '\u2e80' ? 2 : 1), 0);

/** What he answers with. Four short answers stand two by two, all others under one another. */
export function Answers({ options, picked, off = picked !== null, onPick, lang }: Props) {
  const pairs = options.length === 4 && options.every((o) => wide(o.text) <= 14 && wide(o.reading ?? '') <= 18);
  const long = options.some((o) => wide(o.text) > 44);
  // Whole sentences are easier to compare when they begin under one another.
  const left = !pairs && options.some((o) => wide(o.text) > 26);
  return (
    <View accessibilityRole="radiogroup" style={pairs ? styles.pairs : styles.column}>
      {options.map((option, i) => {
        const on = picked === i;
        return (
          <Pressable
            key={i}
            accessibilityRole="button"
            accessibilityLabel={option.text}
            accessibilityLanguage={lang}
            accessibilityState={{ selected: on, disabled: off }}
            disabled={off}
            onPress={() => onPick(i)}
            style={({ pressed }) => [styles.option, pairs && styles.half, left && { alignItems: 'flex-start' }, off && !on && { opacity: 0.45 }, { backgroundColor: on || pressed ? color.ink : color.mist }]}
          >
            {({ pressed }) => (
              <>
                <Txt as="heading" center={!left} style={{ fontWeight: '600', fontSize: long ? 17 : 18.5, letterSpacing: -0.2, color: on || pressed ? color.paper : color.ink }}>
                  {option.text}
                </Txt>
                {option.reading && (
                  <Txt as="small" center={!left} style={{ color: on || pressed ? color.onInk : color.grey }}>
                    {option.reading}
                  </Txt>
                )}
              </>
            )}
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  column: { gap: 10 },
  pairs: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  option: { minHeight: 60, borderRadius: round.button, paddingHorizontal: 16, paddingVertical: 11, alignItems: 'center', justifyContent: 'center' },
  half: { flexBasis: '45%', flexGrow: 1, minHeight: 66 },
});
