import { router, useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Pressable, RefreshControl, StyleSheet, View } from 'react-native';

import type { Card } from '@/api/types';
import { useT } from '@/i18n';
import { DayTile } from '@/parts/tabs/DayTile';
import { dayOf } from '@/parts/tabs/day';
import { Stale } from '@/parts/tabs/Stale';
import { Streak } from '@/parts/tabs/Streak';
import { ThemeProgress } from '@/parts/tabs/ThemeRow';
import { ThemeSheet, type Looked } from '@/parts/tabs/ThemeSheet';
import { useAct } from '@/state/act';
import { freshen, load, read, useApp, useLearner, useNews } from '@/state/app';
import { color, gap, round } from '@/theme';
import { Link, News, Screen, Txt } from '@/ui';

export default function TodayTab() {
  const { home, me, today } = useLearner();
  const t = useT().tabs;
  const act = useAct();
  const stale = useApp((s) => s.trouble !== null);
  const [asking, setAsking] = useState(false);
  const [theme, setTheme] = useState<Looked | null>(null);

  // What is shown may be old, and his next day may begin while he looks at this one.
  useFocusEffect(
    useCallback(() => {
      void freshen();
      const left = Date.parse(today.next_at) - Date.now();
      const dawn = left > 0 ? setTimeout(() => void freshen(), left + 1000) : undefined;
      return () => clearTimeout(dawn);
    }, [today.next_at]),
  );

  const refresh = () => {
    setAsking(true);
    void load().finally(() => setAsking(false));
  };
  const news = useNews();
  const plain = news.filter((c) => c.buttons.length === 0);
  useRead(plain);
  // An offer waits for his answer; plain news can be read later.
  const cards = [...news.filter((c) => c.buttons.length > 0), ...plain];

  return (
    <Screen tabs ground="sun" refreshControl={<RefreshControl refreshing={asking} onRefresh={refresh} tintColor={color.ink} colors={[color.ink]} />}>
      <View style={styles.top}>
        <Txt as="title" accessibilityRole="header" style={styles.name}>
          Langcher
        </Txt>
        <Streak today={today} />
      </View>
      {stale && <Stale on="sun" busy={asking} onAgain={refresh} />}
      <DayTile />
      {dayOf(me.paused, today) === 'done' && <TooHard hard={today.hard} easy={today.easy} onAct={act} />}
      <View style={styles.rest}>
        {cards.map((card) => (
          <View key={card.text} style={styles.wide}>
            <News card={card} ground="paper" onAct={act} />
          </View>
        ))}
        {home.learning.length > 0 && (
          <View>
            <Txt as="heading" accessibilityRole="header" style={{ marginBottom: gap.xs }}>
              {t.learning}
            </Txt>
            {home.learning.map((one) => (
              <ThemeProgress key={one.id} on="sun" theme={one} onPress={() => setTheme({ ...one, state: 'active', steps: one })} />
            ))}
          </View>
        )}
        {home.words_due > 0 && (
          <Pressable accessibilityRole="button" accessibilityLabel={`${t.today.wordsDue}, ${home.words_due}`} onPress={() => router.navigate('/review')} style={({ pressed }) => [styles.words, pressed && { opacity: 0.8 }]}>
            <Txt as="heading" style={{ flex: 1 }}>
              {t.today.wordsDue}
            </Txt>
            <Txt as="heading">{home.words_due}</Txt>
          </Pressable>
        )}
      </View>
      <ThemeSheet theme={theme} onClose={() => setTheme(null)} />
    </Screen>
  );
}

/** The least time news stands on the screen before it counts as read, in milliseconds. */
const LOOK = 1500;

/** News with nothing to answer is read once it has stood here for a moment, and goes when he does. */
function useRead(plain: Card[]) {
  const since = useRef(new Map<Card, number>());
  useFocusEffect(
    useCallback(() => {
      for (const card of plain) if (!since.current.has(card)) since.current.set(card, Date.now());
    }, [plain]),
  );
  useFocusEffect(
    useCallback(() => {
      const stood = since.current;
      return () => {
        read([...stood].filter(([, from]) => Date.now() - from >= LOOK).map(([card]) => card));
        stood.clear();
      };
    }, []),
  );
}

/** What he thinks of his level, once the day's questions are behind him. */
function TooHard({ hard, easy, onAct }: { hard: string | null; easy: string | null; onAct: (act: string) => Promise<unknown> }) {
  const t = useT().tabs.today;
  const [busy, setBusy] = useState(false);
  const press = (act: string) => {
    setBusy(true);
    void onAct(act).finally(() => setBusy(false));
  };
  if (!hard && !easy) return null;
  return (
    <View style={styles.links}>
      {hard && <Link tone="onSun" label={t.hard} disabled={busy} onPress={() => press(hard)} />}
      {easy && <Link tone="onSun" label={t.easy} disabled={busy} onPress={() => press(easy)} />}
    </View>
  );
}

const styles = StyleSheet.create({
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 44, marginVertical: gap.s },
  name: { fontSize: 23, lineHeight: 30 },
  links: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', columnGap: gap.xl, marginTop: gap.s },
  rest: { gap: gap.xl, marginTop: gap.xl },
  wide: { marginHorizontal: -8 },
  words: { marginHorizontal: -8, flexDirection: 'row', alignItems: 'center', gap: gap.l, minHeight: 64, borderRadius: round.button, paddingHorizontal: gap.xl, paddingVertical: gap.m, backgroundColor: color.paper },
});
