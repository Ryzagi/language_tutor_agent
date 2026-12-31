import { useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useT } from '@/i18n';
import { GamesNotice } from '@/parts/GamesNotice';
import { useLearner } from '@/state/app';
import { gap } from '@/theme';
import { Button, Pick, Txt } from '@/ui';

import { useSave } from '../useSave';
import { back, Frame } from './Frame';

export function Interests() {
  const t = useT().mine.interests;
  const { me } = useLearner();
  const { save, busy } = useSave();
  const [picked, setPicked] = useState(me.interests);
  const same = picked.length === me.interests.length && picked.every((id) => me.interests.includes(id));
  const offered = me.interests_offered;
  const games = offered.filter((i) => i.game);

  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);

  const done = async () => {
    // He may have gone back himself while it was being saved.
    if ((same || (await save({ interests: picked }))) && here.current) back();
  };
  const list = (those: typeof offered) => (
    <View style={styles.flow}>
      {those.map(({ id, label }) => {
        const on = picked.includes(id);
        return <Pick key={id} many wide={false} label={label} on={on} disabled={busy} onPress={() => setPicked(on ? picked.filter((p) => p !== id) : [...picked, id])} />;
      })}
    </View>
  );
  return (
    <Frame
      title={t.title}
      footer={
        <>
          {!picked.length && <Txt center>{t.one}</Txt>}
          <Button label={t.save} busy={busy} disabled={!picked.length} onPress={() => void done()} />
        </>
      }
    >
      {list(offered.filter((i) => !i.game))}
      {games.length > 0 && (
        <View style={{ gap: gap.m }}>
          <Txt as="heading" accessibilityRole="header">
            {t.games}
          </Txt>
          {list(games)}
          <GamesNotice />
        </View>
      )}
    </Frame>
  );
}

const styles = StyleSheet.create({ flow: { flexDirection: 'row', flexWrap: 'wrap', gap: gap.s } });
