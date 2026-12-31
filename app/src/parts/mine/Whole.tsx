import { Txt } from '@/ui';
import type { TxtProps } from '@/ui/Txt';

/** A word or a few. A single long one is set smaller where it would not fit, and is never broken in two. */
export function Whole({ text, ...rest }: Omit<TxtProps, 'children'> & { text: string }) {
  const single = !/\s/.test(text);
  return (
    <Txt {...(single && { numberOfLines: 1, adjustsFontSizeToFit: true, minimumFontScale: 0.5 })} {...rest}>
      {text}
    </Txt>
  );
}
