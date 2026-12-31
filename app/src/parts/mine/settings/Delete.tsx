import { useRef, useState } from 'react';
import { View } from 'react-native';

import { api, Trouble } from '@/api';
import { useT } from '@/i18n';
import { forget, lostSession, useLearner } from '@/state/app';
import { useSay } from '@/state/load';
import { color, gap } from '@/theme';
import { Button, say, Txt } from '@/ui';

import { back, Frame } from './Frame';

export function Delete() {
  const t = useT().mine.delete;
  const why = useSay();
  const { me } = useLearner();
  const [busy, setBusy] = useState(false);
  /** A try that brought no answer may have got through all the same. */
  const unheard = useRef(false);
  const erase = async () => {
    setBusy(true);
    try {
      await api.deleteMe();
      await forget();
      say(t.done);
    } catch (e) {
      setBusy(false);
      if (e instanceof Trouble && (e.again || e.code === 'offline' || e.code === 'down')) unheard.current = true;
      if (!lostSession(e)) say(why(e));
      // No session any more: it went with everything else, or it had been closed before, and then nothing is deleted.
      else if (unheard.current) say(t.done);
      else say(me.guest ? t.closed : `${t.closed} ${t.inBot}`);
    }
  };
  return (
    <Frame
      title={t.title}
      body={me.guest ? t.body : `${t.body} ${t.bot}`}
      footer={
        <>
          <Button label={t.yes} busy={busy} onPress={() => void erase()} style={{ backgroundColor: color.miss }} />
          <Button label={t.no} look="quiet" disabled={busy} onPress={back} />
        </>
      }
    >
      <View style={{ gap: gap.m }}>
        <Txt as="heading" accessibilityRole="header">
          {t.stays}
        </Txt>
        <Txt>{t.copies}</Txt>
        <Txt>{t.totals}</Txt>
        <Txt>{t.records}</Txt>
      </View>
    </Frame>
  );
}
