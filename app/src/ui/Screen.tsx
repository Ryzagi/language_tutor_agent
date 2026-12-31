import type { ComponentProps, ReactNode } from 'react';
import { KeyboardAvoidingView, ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, gap } from '@/theme';

import { IconButton } from './Button';
import { Fade } from './Fade';
import { Txt } from './Txt';

type Props = {
  children: ReactNode;
  ground?: 'paper' | 'sun' | 'mist';
  /** Stays in its place while the rest scrolls. */
  header?: ReactNode;
  footer?: ReactNode;
  /** The tab bar below it already keeps clear of the phone's edge. */
  tabs?: boolean;
  /** The content fills the screen, so that its last part can stand at the bottom. */
  fill?: boolean;
  /** Pulling it down asks for what is new. */
  refreshControl?: ComponentProps<typeof ScrollView>['refreshControl'];
};

/** The frame of a screen: its ground, the phone's own edges, and what stays at the top and at the bottom. */
export function Screen({ children, ground = 'paper', header, footer, tabs, fill = true, refreshControl }: Props) {
  const edge = useSafeAreaInsets();
  const bottom = tabs ? gap.l : Math.max(edge.bottom, gap.l);
  return (
    <KeyboardAvoidingView behavior="padding" style={[styles.all, { backgroundColor: color[ground], paddingTop: edge.top }]}>
      {header && <View style={styles.header}>{header}</View>}
      <ScrollView
        contentContainerStyle={[styles.content, fill && { flexGrow: 1 }, { paddingBottom: footer ? gap.l : bottom + gap.s }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
        alwaysBounceVertical={!!refreshControl}
        refreshControl={refreshControl}
      >
        {children}
      </ScrollView>
      {footer && (
        <View style={[styles.footer, { paddingBottom: bottom }]}>
          <Fade ground={color[ground]} />
          {footer}
        </View>
      )}
    </KeyboardAvoidingView>
  );
}

/** The top line of a screen that was opened over another one: the way back, and its name. */
export function Bar({ title, onBack, backLabel, close, right }: { title?: string; onBack?: () => void; backLabel: string; close?: boolean; right?: ReactNode }) {
  return (
    <View style={styles.bar}>
      <View style={styles.side}>{onBack && <IconButton name={close ? 'close' : 'back'} label={backLabel} onPress={onBack} />}</View>
      <Txt as="heading" center numberOfLines={1} accessibilityRole="header" style={{ flex: 1 }}>
        {title}
      </Txt>
      <View style={[styles.side, { alignItems: 'flex-end' }]}>{right}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  all: { flex: 1 },
  header: { paddingHorizontal: gap.side - 8, paddingVertical: gap.xs },
  content: { paddingHorizontal: gap.side },
  footer: { paddingHorizontal: gap.side, paddingTop: gap.xs, gap: 10 },
  bar: { flexDirection: 'row', alignItems: 'center', minHeight: 48 },
  side: { minWidth: 44 },
});
