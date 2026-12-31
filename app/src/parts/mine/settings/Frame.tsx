import { router } from 'expo-router';
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Bar, Screen, Txt } from '@/ui';

export const back = () => (router.canGoBack() ? router.back() : router.replace('/profile'));

/** One setting on a screen of its own: the way back, what is asked, and a line on what a choice will bring. */
export function Frame({ title, body, footer, children }: { title: string; body?: string; footer?: ReactNode; children?: ReactNode }) {
  const t = useT().common;
  return (
    <Screen header={<Bar backLabel={t.back} onBack={back} />} footer={footer}>
      <Txt as="title" accessibilityRole="header" style={{ marginTop: gap.s }}>
        {title}
      </Txt>
      {body && <Txt style={{ marginTop: gap.m }}>{body}</Txt>}
      <View style={{ marginTop: gap.xl, gap: gap.xl }}>{children}</View>
    </Screen>
  );
}
