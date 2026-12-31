import Constants from 'expo-constants';
import { useState } from 'react';
import { Linking, Platform, View } from 'react-native';

import { useT } from '@/i18n';
import { open, useApp } from '@/state/app';
import { useSay } from '@/state/load';
import { gap } from '@/theme';
import { Button, Mark, Screen, Txt } from '@/ui';

/** Where a newer version is. The App Store gives the app a number when it is entered there, which belongs here then. */
const STORE = Platform.OS === 'android' ? `https://play.google.com/store/apps/details?id=${Constants.expoConfig?.android?.package}` : null;

/** The server could not be reached as the app opened, or this version is too old for it. */
export default function TroubleScreen() {
  const t = useT().common;
  const say = useSay();
  const { phase, trouble } = useApp((s) => s);
  const [busy, setBusy] = useState(false);
  const old = phase === 'outdated';
  const again = () => {
    setBusy(true);
    void open().finally(() => setBusy(false));
  };
  const update = STORE && <Button label={t.update.go} onPress={() => void Linking.openURL(STORE).catch(() => undefined)} />;
  return (
    <Screen ground="sun" footer={old ? update : <Button label={t.retry} busy={busy} onPress={again} />}>
      <View style={{ flex: 1, justifyContent: 'center', gap: gap.l }}>
        <Mark size={64} />
        <Txt as="title">{old ? t.update.title : say(trouble)}</Txt>
        {old && <Txt>{t.update.body}</Txt>}
      </View>
    </Screen>
  );
}
