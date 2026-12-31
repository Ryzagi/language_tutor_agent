import type { ReactNode } from 'react';
import { Modal, Platform, ScrollView, StyleSheet, View } from 'react-native';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';

import { useT } from '@/i18n';
import { color, gap } from '@/theme';

import { IconButton } from './Button';
import { Fade } from './Fade';

/** Something looked up in passing, over the screen he is on: a rule, a choice in the settings. */
export function Sheet({ open, onClose, children, footer }: { open: boolean; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  return (
    <Modal visible={open} animationType="slide" presentationStyle={Platform.OS === 'ios' ? 'pageSheet' : 'fullScreen'} onRequestClose={onClose}>
      <SafeAreaProvider>
        <Inside onClose={onClose} footer={footer}>
          {children}
        </Inside>
      </SafeAreaProvider>
    </Modal>
  );
}

function Inside({ onClose, children, footer }: { onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const edge = useSafeAreaInsets();
  const { close } = useT().common;
  const bottom = Math.max(edge.bottom, gap.l);
  return (
    <View style={[styles.all, { paddingTop: Platform.OS === 'ios' ? gap.s : edge.top }]}>
      <View style={styles.top}>
        <IconButton name="close" label={close} onPress={onClose} />
      </View>
      <ScrollView contentContainerStyle={{ paddingHorizontal: gap.side, paddingBottom: footer ? gap.l : bottom + gap.s }} showsVerticalScrollIndicator={false}>
        {children}
      </ScrollView>
      {footer && (
        <View style={{ paddingHorizontal: gap.side, paddingTop: gap.m, paddingBottom: bottom, gap: 10 }}>
          <Fade ground={color.paper} />
          {footer}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  all: { flex: 1, backgroundColor: color.paper },
  top: { alignItems: 'flex-end', paddingHorizontal: gap.side - 10 },
});
