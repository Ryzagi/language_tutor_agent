import { router } from 'expo-router';
import { useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { api } from '@/api';
import { useT } from '@/i18n';
import { when } from '@/i18n/when';
import { load, lostSession, take, useLearner } from '@/state/app';
import { useNow } from '@/state/clock';
import { useSay } from '@/state/load';
import { color, gap, round } from '@/theme';
import { Button, Cells, Rich, say, Txt } from '@/ui';

import { dayOf } from './day';

/** The one thing that matters on the first screen: what his day asks of him now. */
export function DayTile() {
  const { me, today } = useLearner();
  const { common, tabs } = useT();
  const t = tabs.today;
  const { total, done } = today;
  const now = useNow();
  // `navigate`, here and below: a second tap finds the screen open and does not open another over it.
  const practise = () => router.navigate('/practice');
  const cells = total > 0 && <Cells on="ink" of={total} full={done} height={14} label={common.outOf(done, total)} />;

  switch (dayOf(me.paused, today)) {
    case 'paused':
      return <Paused />;
    case 'fresh':
      return (
        <Tile title={t.all(total)} note={today.line && <Rich text={today.line} tone="onInk" strong="paper" />} action={<Button look="light" label={t.start} onPress={practise} />}>
          {cells}
        </Tile>
      );
    case 'begun':
      return (
        <Tile title={t.left(total - done)} action={<Button look="light" label={t.goOn} onPress={practise} />}>
          {cells}
        </Tile>
      );
    case 'settings':
      return (
        <Tile title={t.settings} note={t.settingsNote} action={<Button look="light" label={t.choose} onPress={() => router.navigate('/ready')} />}>
          {cells}
        </Tile>
      );
    case 'extras':
      return (
        <Tile title={t.extras(today.extras)} note={t.extrasNote} action={<Button look="light" label={t.start} onPress={practise} />}>
          <Cells on="ink" of={today.extras} full={0} height={14} label={common.questions(today.extras)} />
        </Tile>
      );
    case 'done':
      return (
        <Tile
          title={t.done}
          note={[t.next(common.at(when(today.next_at, now))), today.answered > 0 && t.right(today.right, today.answered)].filter(Boolean).join(' ')}
          action={today.more && <Button look="light" label={t.more} onPress={() => router.navigate('/practice?more=1')} />}
        >
          {cells}
        </Tile>
      );
  }
}

function Paused() {
  const t = useT().tabs.today;
  const why = useSay();
  const [busy, setBusy] = useState(false);
  const resume = async () => {
    setBusy(true);
    try {
      const { me, today, toast } = await api.settings({ paused: false });
      take({ me, today });
      say(toast);
      // His own line and the offers come back with the day.
      void load();
    } catch (e) {
      if (!lostSession(e)) say(why(e));
    } finally {
      setBusy(false);
    }
  };
  return <Tile title={t.paused} note={t.pausedNote} action={<Button look="light" label={t.resume} busy={busy} onPress={resume} />} />;
}

function Tile({ title, note, children, action }: { title: string; note?: ReactNode; children?: ReactNode; action: ReactNode }) {
  return (
    <View style={styles.tile}>
      <View style={{ gap: 10 }}>
        <Txt as="huge" maxFontSizeMultiplier={1.2} accessibilityRole="header" style={{ color: color.paper }}>
          {title}
        </Txt>
        {typeof note === 'string' ? <Txt tone="onInk">{note}</Txt> : note}
      </View>
      {children}
      {action}
    </View>
  );
}

const styles = StyleSheet.create({
  // Wider than the text around it, so that its own text stands near the same line.
  tile: { marginHorizontal: -8, borderRadius: round.tile, backgroundColor: color.ink, padding: gap.xl, paddingTop: 22, gap: gap.xl - 4 },
});
