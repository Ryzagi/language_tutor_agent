import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { api } from '@/api';
import { useT } from '@/i18n';
import { Failed } from '@/parts/start/Failed';
import { StepScreen } from '@/parts/start/StepScreen';
import { useStart, useStep } from '@/parts/start/useStep';
import { color, gap, round } from '@/theme';
import { Txt } from '@/ui';

/** The first question: one tap answers it and goes on. */
export default function Language() {
  const t = useT().start.language;
  const start = useStart();
  const { sent, failed, send } = useStep();
  if (!start) return null;
  const chosen = sent ?? start.language;
  return (
    <StepScreen step="language" title={t.title}>
      <View style={{ gap: 10 }}>
        {start.languages
          .filter((l) => l.ready)
          .map(({ code, name }) => {
            const on = chosen === code;
            const mine = t.names[code];
            return (
              <Pressable
                key={code}
                accessibilityRole="button"
                accessibilityLabel={mine ?? name}
                accessibilityState={{ selected: on, busy: sent === code, disabled: sent !== null }}
                disabled={sent !== null}
                onPress={() => send(code, () => api.setLanguage(code))}
                style={({ pressed }) => [styles.row, { backgroundColor: on || pressed ? color.ink : color.mist }]}
              >
                {({ pressed }) => (
                  <>
                    <View style={{ flex: 1 }}>
                      <Txt as="huge" accessibilityLanguage={code} style={{ color: on || pressed ? color.paper : color.ink }}>
                        {name}
                      </Txt>
                      {mine && mine !== name && <Txt style={{ color: on || pressed ? color.onInk : color.grey }}>{mine}</Txt>}
                    </View>
                    {sent === code && <ActivityIndicator color={color.paper} />}
                  </>
                )}
              </Pressable>
            );
          })}
        <Failed text={failed} />
      </View>
      <View style={{ paddingTop: gap.l }}>
        {start.languages
          .filter((l) => !l.ready)
          .map(({ code, name }) => (
            <View key={code} accessible accessibilityLabel={`${t.names[code] ?? name}, ${t.soon}`} style={styles.soon}>
              <Txt as="heading" tone="grey">
                {name}
              </Txt>
              <Txt tone="grey">{t.soon}</Txt>
            </View>
          ))}
      </View>
    </StepScreen>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: 116, borderRadius: round.tile - 6, paddingHorizontal: 22, paddingVertical: 14, flexDirection: 'row', alignItems: 'center' },
  soon: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', paddingHorizontal: 22, paddingVertical: gap.s },
});
