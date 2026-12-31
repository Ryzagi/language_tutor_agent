import { useState } from 'react';
import { View } from 'react-native';

import { api } from '@/api';
import type { ThemeCell, ThemeRef } from '@/api/types';
import { useT } from '@/i18n';
import { useLoad } from '@/state/load';
import { gap } from '@/theme';
import { Button, Cells, Rule, Sheet, Txt, Wait } from '@/ui';

export type Looked = ThemeRef & { state: ThemeCell['state'] | 'gap'; steps?: { counter: number; top: number }; test_out?: string | null };

type Props = {
  /** Null while no theme is open. */
  theme: Looked | null;
  onClose: () => void;
  /** "I know this": the sheet is to be closed first, since the questions open under it. */
  onKnow?: (act: string) => void;
};

/** A theme looked up: how it stands with him, its rule, and the way to pass it at once. */
export function ThemeSheet({ theme, onClose, onKnow }: Props) {
  const t = useT().tabs.plan;
  // The last one stays while the sheet slides away.
  const [last, setLast] = useState(theme);
  if (theme && theme !== last) setLast(theme);
  const act = last?.test_out;
  return (
    <Sheet
      open={theme !== null}
      onClose={onClose}
      footer={
        act &&
        onKnow && (
          <>
            <Txt as="small" tone="grey" center>
              {t.knowNote}
            </Txt>
            {/* A second tap may still find it while the sheet slides away. */}
            <Button label={t.know} onPress={() => theme && onKnow(act)} />
          </>
        )
      }
    >
      {last && <Inside key={last.id} theme={last} />}
    </Sheet>
  );
}

function Inside({ theme }: { theme: Looked }) {
  const { common, tabs } = useT();
  const rule = useLoad(() => api.themeRule(theme.id));
  const { steps } = theme;
  return (
    <View style={{ gap: gap.xl - 4 }}>
      <View style={{ gap: gap.s }}>
        <Txt as="title" accessibilityRole="header">
          {theme.title}
        </Txt>
        <Txt as="label" tone="grey">
          {tabs.plan.state[theme.state]}
          {steps && `, ${common.outOf(steps.counter, steps.top)}`}
        </Txt>
        {steps && <Cells of={steps.top} full={steps.counter} />}
        {steps && (
          <Txt as="small" tone="grey">
            {tabs.plan.cells}
          </Txt>
        )}
      </View>
      {rule.value ? <Rule card={rule.value} words={common.rule} title={false} /> : <Wait load={rule} />}
    </View>
  );
}
