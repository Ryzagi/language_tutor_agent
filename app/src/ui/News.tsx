import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { Card } from '@/api/types';
import { color, gap, round } from '@/theme';

import { Button, Stack } from './Button';
import { Rich } from './Rich';

/** News of the coach: a theme learned, an offer. `onAct` sends the button's action and settles when it is done. */
export function News({ card, onAct, ground = 'mist' }: { card: Card; onAct: (act: string) => Promise<unknown>; ground?: 'mist' | 'paper' }) {
  const [busy, setBusy] = useState<string | null>(null);
  const press = (act: string) => {
    setBusy(act);
    void onAct(act).finally(() => setBusy(null));
  };
  return (
    <View style={[styles.card, { backgroundColor: color[ground] }]}>
      <Rich text={card.text} quote={ground === 'mist' ? color.paper : color.mist} />
      {card.buttons.length > 0 && (
        <Stack>
          {card.buttons.map((b) => (
            <Button key={b.act} label={b.label} look={b.main ? 'main' : ground === 'mist' ? 'light' : 'quiet'} busy={busy === b.act} disabled={busy !== null && busy !== b.act} onPress={() => press(b.act)} />
          ))}
        </Stack>
      )}
    </View>
  );
}

const styles = StyleSheet.create({ card: { borderRadius: round.tile - 6, padding: gap.xl - 4, gap: gap.l } });
