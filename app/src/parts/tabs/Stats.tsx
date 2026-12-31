import { StyleSheet, View } from 'react-native';

import type { Plan } from '@/api/types';
import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Txt } from '@/ui';

/** His answers in this course, and the mistakes that came back most often in two weeks. */
export function Stats({ stats }: { stats: Plan['stats'] }) {
  const t = useT().tabs.stats;
  return (
    <View style={{ gap: gap.xl }}>
      <View style={{ gap: gap.xs }}>
        <Txt as="heading" accessibilityRole="header">
          {t.title}
        </Txt>
        {stats.answers > 0 ? <Txt as="title">{t.right(stats.right, stats.answers)}</Txt> : <Txt tone="grey">{t.none}</Txt>}
      </View>
      {stats.answers > 0 && (
        <View style={{ gap: gap.m }}>
          <Txt as="heading" accessibilityRole="header">
            {t.mistakes}
          </Txt>
          {stats.mistakes.length === 0 && <Txt tone="grey">{t.noMistakes}</Txt>}
          {stats.mistakes.map(({ title, hits }, i) => (
            <View key={i} accessible style={styles.row}>
              <Txt as="label" style={{ flex: 1 }}>
                {title}
              </Txt>
              <Txt as="label" tone="grey">
                {t.times(hits)}
              </Txt>
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({ row: { flexDirection: 'row', gap: gap.l } });
