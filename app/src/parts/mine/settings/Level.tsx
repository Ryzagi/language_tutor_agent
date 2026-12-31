import { router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { api, Trouble } from '@/api';
import { useT } from '@/i18n';
import { useAct } from '@/state/act';
import { lostSession, useLearner } from '@/state/app';
import { useSay } from '@/state/load';
import { gap } from '@/theme';
import { Button, Pick, say, Txt } from '@/ui';

import { Frame } from './Frame';

export function Level() {
  const { common, mine } = useT();
  const t = mine.level;
  const { me } = useLearner();
  const act = useAct();
  const why = useSay();
  const [wanted, setWanted] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  /** From what day the test is open again, once he has asked for it too early. */
  const [notYet, setNotYet] = useState<string | null>(null);
  const others = me.levels.filter((l) => l.label !== me.level);

  const ask = ({ label, act: tap }: { label: string; act: string }) =>
    Alert.alert(
      t.ask(label),
      t.askBody(label),
      [
        { text: common.cancel, style: 'cancel' },
        {
          text: t.go,
          onPress: () => {
            setWanted(label);
            void act(tap).finally(() => setWanted(null));
          },
        },
      ],
      { cancelable: true },
    );
  const again = async () => {
    setTesting(true);
    try {
      await api.test();
      router.navigate('/settings/test');
    } catch (e) {
      if (e instanceof Trouble && e.code === 'old' && e.text) setNotYet(e.text);
      else if (!lostSession(e)) say(why(e));
    }
    setTesting(false);
  };
  return (
    <Frame
      title={t.title(me.level)}
      body={others.length ? t.body : t.none}
      footer={notYet ? <Txt tone="grey">{notYet}</Txt> : <Button label={t.test} look="quiet" busy={testing} disabled={wanted !== null} onPress={() => void again()} />}
    >
      <View style={{ gap: gap.s }}>
        {others.map((l) => (
          <Pick key={l.act} label={l.label} on={wanted === l.label} disabled={wanted !== null && wanted !== l.label} onPress={() => wanted === null && ask(l)} />
        ))}
      </View>
    </Frame>
  );
}
