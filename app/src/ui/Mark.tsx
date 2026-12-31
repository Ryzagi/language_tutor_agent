import { View } from 'react-native';
import Svg, { Rect } from 'react-native-svg';

import { color } from '@/theme';

import { Txt } from './Txt';

/** The logo: an L whose foot is the yellow block that fills a gap. */
export function Mark({ size = 44 }: { size?: number }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 132 132" accessible={false}>
      <Rect width={132} height={132} rx={34} fill={color.ink} />
      <Rect x={37} y={29} width={19} height={74} rx={5} fill={color.paper} />
      <Rect x={61.5} y={83} width={36} height={20} rx={5} fill={color.sun} />
    </Svg>
  );
}

export const Wordmark = () => (
  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 9 }}>
    <Mark size={30} />
    <Txt as="title" style={{ fontSize: 23, lineHeight: 30 }} accessibilityRole="header">
      Langcher
    </Txt>
  </View>
);
