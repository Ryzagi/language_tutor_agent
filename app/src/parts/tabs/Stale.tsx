import { StyleSheet, View } from 'react-native';

import { useT } from '@/i18n';
import { gap } from '@/theme';
import { Link, Txt } from '@/ui';

/** Beside something shown before: a newer answer could not be had. */
export function Stale({ onAgain, busy, on = 'paper' }: { onAgain: () => void; busy: boolean; on?: 'paper' | 'sun' }) {
  const t = useT().tabs.stale;
  return (
    <View style={styles.row}>
      <Txt as="small" tone={on === 'sun' ? 'onSun' : 'grey'} style={{ flex: 1 }}>
        {t.text}
      </Txt>
      <Link label={t.again} tone="ink" disabled={busy} onPress={onAgain} />
    </View>
  );
}

const styles = StyleSheet.create({ row: { flexDirection: 'row', alignItems: 'center', gap: gap.l, marginBottom: gap.m } });
