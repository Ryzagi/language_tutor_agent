import type { ReactNode } from 'react';
import { View } from 'react-native';

import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Cells, IconButton, Screen, Txt } from '@/ui';

const STEPS = ['language', 'interests', 'level'] as const;

type Props = { step: (typeof STEPS)[number]; title: string; note?: string; onBack?: () => void; children: ReactNode; footer?: ReactNode };

/** One question of the start: how far along he is, what is asked, and what he answers with. */
export function StepScreen({ step, title, note, onBack, children, footer }: Props) {
  const t = useT();
  const at = STEPS.indexOf(step);
  return (
    <Screen
      footer={footer}
      header={
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: gap.s, minHeight: 48, paddingLeft: onBack ? 0 : gap.s, paddingRight: gap.s }}>
          {onBack && <IconButton name="back" label={t.common.back} onPress={onBack} />}
          <View style={{ flex: 1 }}>
            <Cells of={STEPS.length} full={at} at={at} height={12} label={t.start.steps} />
          </View>
        </View>
      }
    >
      <View style={{ gap: gap.s, paddingTop: gap.l, paddingBottom: gap.xl }}>
        <Txt as="title" accessibilityRole="header">
          {title}
        </Txt>
        {note && <Txt tone="grey">{note}</Txt>}
      </View>
      {children}
    </Screen>
  );
}
