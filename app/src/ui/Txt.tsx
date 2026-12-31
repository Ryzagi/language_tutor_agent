import { Text, type TextProps } from 'react-native';

import { color, maxScale, type, type Color, type Type } from '@/theme';

export type TxtProps = TextProps & { as?: Type; tone?: Color; center?: boolean; bold?: boolean };

/** All text of the app goes through here: the font, the sizes, and how far the phone's text size may stretch them. */
export function Txt({ as = 'body', tone = 'ink', center, bold, style, ...rest }: TxtProps) {
  return (
    <Text
      maxFontSizeMultiplier={maxScale}
      {...rest}
      style={[type[as], { color: color[tone] }, bold && { fontWeight: '700' }, center && { textAlign: 'center' }, style]}
    />
  );
}
