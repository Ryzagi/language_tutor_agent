import { StyleSheet, useWindowDimensions, View } from 'react-native';

import { useT } from '@/i18n';
import { color, gap, round } from '@/theme';
import { Txt } from '@/ui';

import { Fill, giant } from './Fill';

const PAD = 26;
/** The tile is a little wider than the text under it. */
const OUT = 8;
/** What a letter of the tagline takes at most, as a part of its size. */
const LETTER = 0.56;

/** The product in one look: a sentence with a gap, and the word that fills it. */
export function Tagline() {
  const { tagline, gap: word } = useT().start.welcome;
  const { width, height, fontScale } = useWindowDimensions();
  const lines = tagline.split('\n');
  const said = tagline.replace('___', word).replaceAll('\n', ' ');
  const longest = Math.max(...lines.map((l) => l.replace('___', word).length));
  // Much lower on a low phone, and lower where larger text needs the room.
  const size = Math.min((width - 2 * (gap.side - OUT + PAD)) / (longest * LETTER), ((height - 270) * 0.15) / Math.min(fontScale, 1.2));
  return (
    <View accessible accessibilityRole="header" accessibilityLabel={said} style={styles.tile}>
      {lines.map((line, i) => {
        const text = line.replace('___', '').trim();
        return (
          <View key={i} style={{ flexDirection: 'row', gap: size * 0.24 }}>
            {text !== '' && (
              <Txt maxFontSizeMultiplier={1} style={[giant(size), { color: color.paper }]}>
                {text}
              </Txt>
            )}
            {text !== line && <Fill word={word} size={size} after={800} />}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  tile: { backgroundColor: color.ink, borderRadius: round.tile, padding: PAD, marginHorizontal: -OUT, gap: 4 },
});
