import { router, Stack } from 'expo-router';
import { useEffect, useState } from 'react';
import { BackHandler, Platform, StyleSheet, TextInput, View } from 'react-native';

import { api, Trouble } from '@/api';
import { useT } from '@/i18n';
import { codeOf, whole } from '@/parts/start/code';
import { Failed } from '@/parts/start/Failed';
import { useBot } from '@/parts/start/useBot';
import { signIn } from '@/state/app';
import { useLoad, useSay } from '@/state/load';
import { color, gap, round, type } from '@/theme';
import { Bar, Button, Link, Screen, Txt } from '@/ui';

/** For one who learns in the bot already: its code signs this phone in as him. */
export default function Code() {
  const { start: t, common } = useT();
  const why = useSay();
  const openBot = useBot();
  const hello = useLoad(api.hello);
  const bot = hello.value?.bot;
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<{ text: string; wrong: boolean } | null>(null);

  // No way back while the code is on its way: on the first screen he could begin as someone new before it is answered.
  useEffect(() => {
    if (!busy) return;
    const key = BackHandler.addEventListener('hardwareBackPress', () => true);
    return () => key.remove();
  }, [busy]);

  const enter = async (from: string) => {
    setBusy(true);
    setFailed(null);
    try {
      await signIn(from);
    } catch (e) {
      const wrong = e instanceof Trouble && e.code === 'code';
      setFailed({ text: wrong ? t.code.wrong : why(e), wrong });
      setBusy(false);
    }
  };
  const typing = (typed: string) => {
    const now = codeOf(typed);
    // While a code is on its way the field keeps it, and so keeps the keyboard too.
    if (busy || now === code) return;
    setCode(now);
    setFailed(null);
    if (whole(now)) void enter(now);
  };

  return (
    <Screen
      header={<Bar backLabel={common.back} onBack={busy ? undefined : () => router.dismissTo('/welcome')} />}
      footer={<Button label={t.code.enter} busy={busy} disabled={!whole(code)} onPress={() => void enter(code)} />}
    >
      <Stack.Screen options={{ gestureEnabled: !busy }} />
      <View style={{ paddingTop: gap.s, gap: gap.l }}>
        <Txt as="title" accessibilityRole="header">
          {t.code.title}
        </Txt>
        <TextInput
          accessibilityLabel={t.code.field}
          autoCapitalize="characters"
          autoComplete="off"
          autoCorrect={false}
          autoFocus
          keyboardType={Platform.OS === 'ios' ? 'ascii-capable' : 'visible-password'}
          maxFontSizeMultiplier={1}
          onChangeText={typing}
          onSubmitEditing={() => whole(code) && !busy && void enter(code)}
          placeholder={t.code.form}
          placeholderTextColor="rgba(23,24,29,0.22)"
          returnKeyType="go"
          selectionColor={color.ink}
          spellCheck={false}
          submitBehavior="submit"
          style={styles.field}
          value={code}
        />
        <View>
          {failed ? <Failed text={failed.text} tone={failed.wrong ? 'miss' : 'ink'} /> : <Txt tone="grey">{bot || hello.busy ? t.code.how : t.code.howByHand}</Txt>}
          {bot && <Link label={t.bot} tone="ink" onPress={() => openBot(bot)} />}
        </View>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  field: { ...type.huge, fontSize: 42, lineHeight: undefined, letterSpacing: 1, color: color.ink, backgroundColor: color.sun, borderRadius: round.button, height: 88, textAlign: 'center' },
});
