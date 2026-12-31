import { useEffect } from 'react';
import { AccessibilityInfo } from 'react-native';

import type { Color } from '@/theme';
import { Txt } from '@/ui';

/** Why his last tap brought nothing. It stands beside what he tapped, until he tries again. */
export function Failed({ text, tone }: { text: string | null; tone?: Color }) {
  useEffect(() => {
    if (text) AccessibilityInfo.announceForAccessibility(text);
  }, [text]);
  return text ? <Txt tone={tone}>{text}</Txt> : null;
}
