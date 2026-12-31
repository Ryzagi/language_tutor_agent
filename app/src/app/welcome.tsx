import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, View } from 'react-native';

import { api, Trouble } from '@/api';
import { useT } from '@/i18n';
import { Failed } from '@/parts/start/Failed';
import { Tagline } from '@/parts/start/Tagline';
import { useBot } from '@/parts/start/useBot';
import { usePrivacy } from '@/parts/usePrivacy';
import { heed, signIn, speak, useApp } from '@/state/app';
import { useLoad, useSay } from '@/state/load';
import { gap } from '@/theme';
import { Button, Link, Screen, Txt, Wordmark } from '@/ui';

/** What it is, in one look, and the way in: a tap makes a learner, without a name or a password. */
export default function Welcome() {
  const { start: t, common } = useT();
  const why = useSay();
  const openBot = useBot();
  const openPrivacy = usePrivacy();
  const ui = useApp((s) => s.ui);
  const hello = useLoad(api.hello);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const least = hello.value?.min_version;
  useEffect(() => {
    if (least) heed(least);
  }, [least]);
  // Until the server says otherwise he may start: the request itself is the real answer.
  const full = refused || hello.value?.open === false;
  const bot = hello.value?.bot;

  const begin = async () => {
    setBusy(true);
    setFailed(null);
    try {
      await signIn();
    } catch (e) {
      const code = e instanceof Trouble ? e.code : null;
      if (code === 'full') {
        setRefused(true);
        AccessibilityInfo.announceForAccessibility(t.welcome.full);
        // `slow` is about everybody who starts in this hour, not about him.
      } else setFailed(code === 'down' ? t.welcome.down : code === 'slow' ? t.welcome.busy : why(e));
      setBusy(false);
    }
  };
  const enter = () => router.push('/code');

  return (
    <Screen
      ground="sun"
      header={
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 8, minHeight: 48 }}>
          <Wordmark />
          <Link label={t.otherUi} tone="onSun" disabled={busy} onPress={() => speak(ui === 'ru' ? 'en' : 'ru')} />
        </View>
      }
      footer={
        <>
          <Failed text={full ? null : failed} />
          {!full && <Button label={t.welcome.begin} busy={busy} onPress={() => void begin()} />}
          {full && bot && <Button label={t.bot} onPress={() => openBot(bot)} />}
          {full && !bot && <Button label={t.welcome.haveCode} onPress={enter} />}
          <View style={{ alignItems: 'center' }}>
            {(!full || bot) && <Link label={t.welcome.haveCode} tone="onSun" disabled={busy} onPress={enter} />}
            <Link small label={common.privacy} tone="onSun" onPress={openPrivacy} />
          </View>
        </>
      }
    >
      <View style={{ paddingTop: gap.s, gap: gap.xl }}>
        <Tagline />
        <View style={{ gap: gap.s }}>
          <Txt as="title" maxFontSizeMultiplier={1.15} style={{ fontSize: 24, lineHeight: 29 }}>
            {full ? t.welcome.full : t.welcome.finds}
          </Txt>
          {/* Makes room for why it did not work: a low phone has none for both. */}
          {(full || !failed) && <Txt tone="onSun">{full ? t.welcome.fullHow : t.welcome.what}</Txt>}
        </View>
      </View>
    </Screen>
  );
}
