import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState, type ReactNode } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { api } from '@/api';
import type { Plan, ThemeBar, ThemeCell } from '@/api/types';
import { useT } from '@/i18n';
import { LevelBlock } from '@/parts/tabs/LevelBlock';
import { Stale } from '@/parts/tabs/Stale';
import { Stats } from '@/parts/tabs/Stats';
import { ThemeName, ThemeProgress } from '@/parts/tabs/ThemeRow';
import { ThemeSheet, type Looked } from '@/parts/tabs/ThemeSheet';
import { useAct } from '@/state/act';
import { getApp, useApp } from '@/state/app';
import { useLoad } from '@/state/load';
import { color, gap } from '@/theme';
import { Link, Screen, Txt, Wait } from '@/ui';

/** Whose plan it is: after a change of course the last one must not stand for the new one. */
const askPlan = async () => {
  const course = getApp().home?.me?.course;
  return { ...(await api.plan()), course };
};

export default function PlanTab() {
  const course = useApp((s) => s.home?.me?.course);
  const plan = useLoad(askPlan, course);
  const { again } = plan;
  const t = useT().tabs.plan;
  const act = useAct();
  const [theme, setTheme] = useState<Looked | null>(null);
  const [starting, setStarting] = useState(false);

  // The first look is asked for by `useLoad` itself.
  const been = useRef(false);
  useFocusEffect(
    useCallback(() => {
      if (been.current) again();
      been.current = true;
    }, [again]),
  );

  const know = (test: string) => {
    setTheme(null);
    setStarting(true);
    void act(test).finally(() => setStarting(false));
  };

  return (
    <View style={{ flex: 1 }}>
      <Screen tabs>
        {plan.value?.course === course && plan.value ? (
          <>
            {plan.error && <Stale busy={plan.busy} onAgain={again} />}
            <Level plan={plan.value} onOpen={setTheme} />
          </>
        ) : (
          <Wait load={plan} />
        )}
      </Screen>
      {starting && (
        <View accessibilityViewIsModal style={[StyleSheet.absoluteFill, styles.starting]}>
          <ActivityIndicator size="large" color={color.ink} />
          <Txt as="heading">{t.starting}</Txt>
        </View>
      )}
      <ThemeSheet theme={theme} onClose={() => setTheme(null)} onKnow={know} />
    </View>
  );
}

function Level({ plan, onOpen }: { plan: Plan; onOpen: (theme: Looked) => void }) {
  const { tabs } = useT();
  const t = tabs.plan;
  const [all, setAll] = useState(false);
  const known = plan.themes.filter((c) => c.state === 'known').length;
  const next = plan.themes.filter((c) => c.state === 'next');
  const rest = plan.themes.filter((c) => c.state === 'passed' || c.state === 'known' || c.state === 'ahead');

  const cellOf = (id: string) => plan.themes.find((c) => c.id === id);
  const openCell = (cell: ThemeCell) => onOpen({ ...cell, steps: [...plan.active, ...plan.paused].find((b) => b.id === cell.id) });
  // A theme he practises may be one of a lower level, which has no cell here.
  const openBar = (bar: ThemeBar, state: 'active' | 'paused') => onOpen({ ...bar, state, steps: bar, test_out: cellOf(bar.id)?.test_out });

  return (
    <View style={{ gap: gap.xxl, paddingTop: gap.l }}>
      <View style={{ gap: gap.l }}>
        <View>
          <Txt as="huge" accessibilityRole="header" style={styles.level}>
            {plan.level}
          </Txt>
          <Txt as="heading">{t.learned(plan.passed, plan.total)}</Txt>
          {known > 0 && <Txt tone="grey">{t.known(known)}</Txt>}
        </View>
        {plan.themes.length > 0 && (
          <>
            <LevelBlock themes={plan.themes} onOpen={openCell} />
            <Txt as="small" tone="grey">
              {t.colours}
            </Txt>
          </>
        )}
      </View>

      {plan.active.length > 0 && (
        <Part title={tabs.learning}>
          {plan.active.map((bar) => (
            <ThemeProgress key={bar.id} theme={bar} onPress={() => openBar(bar, 'active')} />
          ))}
        </Part>
      )}
      {plan.gaps.length > 0 && (
        <Part title={t.gaps} note={t.gapsNote}>
          {plan.gaps.map((ref) => (
            <ThemeName key={ref.id} title={ref.title} onPress={() => onOpen({ ...ref, state: 'gap' })} />
          ))}
        </Part>
      )}
      {plan.paused.length > 0 && (
        <Part title={t.paused} note={t.pausedNote}>
          {plan.paused.map((bar) => (
            <ThemeProgress key={bar.id} theme={bar} onPress={() => openBar(bar, 'paused')} />
          ))}
        </Part>
      )}
      {next.length > 0 && (
        <Part title={t.next}>
          {next.map((cell) => (
            <ThemeName key={cell.id} title={cell.title} onPress={() => openCell(cell)} />
          ))}
        </Part>
      )}
      {rest.length > 0 &&
        (all ? (
          <Part title={t.restOpen}>
            {rest.map((cell) => (
              <ThemeName key={cell.id} title={cell.title} state={cell.state} onPress={() => openCell(cell)} />
            ))}
          </Part>
        ) : (
          <Link tone="ink" icon="down" label={t.rest(rest.length)} onPress={() => setAll(true)} />
        ))}
      <Stats stats={plan.stats} />
    </View>
  );
}

function Part({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <View>
      <Txt as="heading" accessibilityRole="header">
        {title}
      </Txt>
      {note && (
        <Txt as="small" tone="grey">
          {note}
        </Txt>
      )}
      <View style={{ marginTop: gap.xs }}>{children}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  level: { fontSize: 64, lineHeight: 70, letterSpacing: -1.6 },
  starting: { backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center', gap: gap.l },
});
