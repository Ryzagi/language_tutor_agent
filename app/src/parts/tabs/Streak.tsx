import { useState } from 'react';
import { Pressable, View } from 'react-native';

import type { Today } from '@/api/types';
import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Row, Sheet, Txt } from '@/ui';

/** His days in a row, and at a tap what stands behind them. Nothing before the first of them. */
export function Streak({ today }: { today: Today }) {
  const { common, tabs } = useT();
  const [open, setOpen] = useState(false);
  if (!today.streak) return null;
  return (
    <>
      <Pressable accessibilityRole="button" accessibilityLabel={tabs.streak.row(today.streak)} onPress={() => setOpen(true)} style={({ pressed }) => [{ minHeight: 44, justifyContent: 'center' }, pressed && { opacity: 0.5 }]}>
        <Txt as="label">🥵 {common.days(today.streak)}</Txt>
      </Pressable>
      <StreakSheet today={today} open={open} onClose={() => setOpen(false)} />
    </>
  );
}

/** What a streak is, what a freeze is, and how many he has. */
export function StreakSheet({ today, open, onClose }: { today: Today; open: boolean; onClose: () => void }) {
  const { common, tabs } = useT();
  const t = tabs.streak;
  return (
    <Sheet open={open} onClose={onClose}>
      <View style={{ gap: gap.l }}>
        <Txt as="huge" accessibilityRole="header">
          🥵 {t.row(today.streak)}
        </Txt>
        <View>
          <Row label={t.record} value={common.days(today.record)} />
          <Row label={`🥶 ${t.freezes}`} value={String(today.freezes)} />
        </View>
        <Txt tone="grey">{t.how}</Txt>
      </View>
    </Sheet>
  );
}
