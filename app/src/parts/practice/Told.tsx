import { useState } from 'react';
import { View } from 'react-native';

import type { Card } from '@/api/types';
import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Button, Rich, Stack, Txt } from '@/ui';
import { useReady } from '@/ui/useReady';

import { headed } from './steps';

/** News of the coach on a screen of its own: its first line large, and the rest under it. */
export function Told({ card }: { card: Card }) {
  const { sign, title, rest } = headed(card.text);
  return (
    <View style={{ gap: gap.m, paddingVertical: gap.xl }}>
      {sign && (
        <Txt accessible={false} style={{ fontSize: 58, lineHeight: 72 }}>
          {sign}
        </Txt>
      )}
      {title && (
        <Txt as="title" accessibilityRole="header">
          {title}
        </Txt>
      )}
      {rest !== '' && <Rich text={rest} />}
    </View>
  );
}

/** What he can answer to it, or only go on. `onAct` gives false when the tap did not get through and he may tap again. */
export function Choices({ card, busy, onAct, onNext }: { card: Card; busy: boolean; onAct: (act: string) => Promise<boolean>; onNext: () => void }) {
  const t = useT().common;
  /** The button he tapped. It keeps turning until the next screen is here. */
  const [chosen, setChosen] = useState<string | null>(null);
  const ready = useReady(card.text);
  if (card.buttons.length === 0) return <Button label={t.next} busy={busy} onPress={() => ready() && onNext()} />;
  return (
    <Stack>
      {card.buttons.map((b) => (
        <Button
          key={b.act}
          label={b.label}
          look={b.main ? 'main' : 'quiet'}
          busy={chosen === b.act}
          disabled={chosen !== null && chosen !== b.act}
          onPress={() => {
            if (!ready()) return;
            setChosen(b.act);
            void onAct(b.act).then((done) => !done && setChosen(null));
          }}
        />
      ))}
    </Stack>
  );
}
