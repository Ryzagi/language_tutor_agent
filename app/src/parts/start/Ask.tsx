import type { ReactNode } from 'react';
import { Modal, Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, gap, round } from '@/theme';
import { Txt } from '@/ui';

/** A short question over the screen he is on, no taller than its words and its buttons. A tap beside it changes nothing. */
export function Ask({ open, onClose, title, body, children }: { open: boolean; onClose: () => void; title: string; body: string; children: ReactNode }) {
  const edge = useSafeAreaInsets();
  return (
    <Modal visible={open} transparent animationType="fade" statusBarTranslucent navigationBarTranslucent onRequestClose={onClose}>
      <Pressable accessible={false} onPress={onClose} style={styles.shade} />
      <View accessibilityViewIsModal style={[styles.card, { paddingBottom: Math.max(edge.bottom, gap.l) }]}>
        <View style={{ gap: gap.s, paddingBottom: gap.l }}>
          <Txt as="title" accessibilityRole="header">
            {title}
          </Txt>
          <Txt>{body}</Txt>
        </View>
        {children}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  shade: { flex: 1, marginBottom: -round.tile, backgroundColor: 'rgba(23,24,29,0.5)' },
  card: { backgroundColor: color.paper, borderTopLeftRadius: round.tile, borderTopRightRadius: round.tile, paddingHorizontal: gap.side, paddingTop: gap.xl + 2, gap: 10 },
});
