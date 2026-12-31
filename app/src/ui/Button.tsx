import { ActivityIndicator, Pressable, StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';

import { color, round } from '@/theme';

import { Icon, type IconName } from './Icon';
import { Txt } from './Txt';

type Look = 'main' | 'light' | 'quiet';
const looks: Record<Look, { ground: string; ink: string }> = {
  main: { ground: color.ink, ink: color.paper },
  /** On ink. */
  light: { ground: color.paper, ink: color.ink },
  /** Beside a main one. */
  quiet: { ground: color.mist, ink: color.ink },
};

type Props = {
  label: string;
  onPress: () => void;
  look?: Look;
  /** Its request is on the way: it turns, and cannot be pressed again. */
  busy?: boolean;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  hint?: string;
};

/** A button that says what it does. One `main` on a screen. */
export function Button({ label, onPress, look = 'main', busy, disabled, style, hint }: Props) {
  const off = disabled || busy;
  const { ground, ink } = looks[look];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled: !!off, busy: !!busy }}
      disabled={off}
      onPress={onPress}
      style={({ pressed }) => [styles.button, { backgroundColor: ground }, disabled && styles.off, pressed && styles.pressed, style]}
    >
      {busy ? (
        <ActivityIndicator color={ink} />
      ) : (
        <Txt as="heading" center style={{ color: ink }}>
          {label}
        </Txt>
      )}
    </Pressable>
  );
}

type LinkProps = { label: string; onPress: () => void; icon?: IconName; tone?: 'grey' | 'ink' | 'onSun' | 'miss'; disabled?: boolean; /** What has to be there, and is not what he came for. */ small?: boolean };

/** An action in words alone, for what is seldom wanted. */
export function Link({ label, onPress, icon, tone = 'grey', disabled, small }: LinkProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      hitSlop={8}
      onPress={onPress}
      style={({ pressed }) => [styles.link, small && styles.small, (pressed || disabled) && { opacity: 0.5 }]}
    >
      {icon && <Icon name={icon} size={20} ink={color[tone]} />}
      <Txt as={small ? 'small' : 'label'} tone={tone}>
        {label}
      </Txt>
    </Pressable>
  );
}

/** A sign alone, on a square a finger can find. `label` is what is read aloud. */
export function IconButton({ name, label, onPress, ink }: { name: IconName; label: string; onPress: () => void; ink?: string }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} hitSlop={6} onPress={onPress} style={({ pressed }) => [styles.icon, pressed && { opacity: 0.5 }]}>
      <Icon name={name} size={26} ink={ink} />
    </Pressable>
  );
}

/** Buttons under one another, evenly apart. */
export const Stack = ({ children }: { children: React.ReactNode }) => <View style={{ gap: 10 }}>{children}</View>;

const styles = StyleSheet.create({
  button: { minHeight: 58, borderRadius: round.button, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 18, paddingVertical: 12 },
  off: { opacity: 0.35 },
  pressed: { transform: [{ scale: 0.98 }], opacity: 0.9 },
  link: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44 },
  small: { minHeight: 28 },
  icon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
