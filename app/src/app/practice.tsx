import { router, useLocalSearchParams } from 'expo-router';
import { ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useT } from '@/i18n';
import { DayDone } from '@/parts/practice/DayDone';
import { Exercise } from '@/parts/practice/Exercise';
import { Fetch } from '@/parts/practice/Recording';
import { progress } from '@/parts/practice/steps';
import { Choices, Told } from '@/parts/practice/Told';
import { usePractice, type Stage } from '@/parts/practice/usePractice';
import { useLearner } from '@/state/app';
import { color, gap } from '@/theme';
import { Button, Fade, Progress, Rule, Txt, Wait } from '@/ui';
import { useReady } from '@/ui/useReady';

/** `?more=1` asks for one more question outside the day's set. `?then=` is the short test that waits for the open one. */
export default function Practice() {
  const { more, then } = useLocalSearchParams<{ more?: string; then?: string }>();
  const p = usePractice(more === '1', then ?? null);
  const { today } = useLearner();
  const t = useT();
  const edge = useSafeAreaInsets();
  const { stage } = p;
  const leave = () => router.back();
  if (stage.at === 'done') return <DayDone note={stage.note} busy={p.busy} onMore={p.more} onLeave={leave} />;

  const cells = stage.at === 'question' ? progress(stage.question, stage.answered, today) : { of: 0, full: 0 };
  const run = stage.at === 'question' && stage.question.run;
  return (
    <View style={[styles.all, { paddingTop: edge.top }]}>
      <View style={styles.top}>
        <Progress onClose={leave} closeLabel={t.practice.leave} label={run ? t.practice.run(run.n, run.of) : t.practice.progress} {...cells} />
      </View>
      <Body p={p} stage={stage} bottom={Math.max(edge.bottom, gap.l)} />
      {p.nextSound && <Fetch key={p.nextSound} url={p.nextSound} />}
    </View>
  );
}

function Body({ p, stage, bottom }: { p: ReturnType<typeof usePractice>; stage: Exclude<Stage, { at: 'done' }>; bottom: number }) {
  const t = useT();
  const ready = useReady(stage.at);
  if (stage.at === 'loading' || stage.at === 'failed') {
    return (
      <View style={styles.wait}>
        <Wait load={{ busy: stage.at === 'loading' || p.busy, error: stage.at === 'failed' ? stage.why : null, again: p.retry }} />
      </View>
    );
  }
  if (stage.at === 'question') {
    const { question } = stage;
    return (
      <Exercise
        key={question.serial}
        question={question}
        answered={stage.answered}
        sent={p.sent}
        busy={p.busy}
        onAnswer={(body) => void p.answer(question, body)}
        onCannotListen={() => p.readInstead(question)}
        onForward={p.forward}
        onLater={p.later}
      />
    );
  }
  const card = stage.at === 'news' ? stage.cards[0] : null;
  return (
    <>
      <ScrollView key={card?.text} contentContainerStyle={[styles.page, card && { justifyContent: 'center' }]} showsVerticalScrollIndicator={false}>
        {card && <Told card={card} />}
        {stage.at === 'theme' && stage.question.card && (
          <View style={{ gap: gap.xs }}>
            <Txt as="label" tone="grey">
              {t.practice.newTheme}
            </Txt>
            <Rule card={stage.question.card} words={t.common.rule} />
          </View>
        )}
      </ScrollView>
      <View style={{ paddingHorizontal: gap.side, paddingTop: gap.xs, paddingBottom: bottom }}>
        <Fade ground={color.paper} />
        {stage.at === 'theme' && <Button label={t.practice.toQuestion} onPress={() => ready() && p.begin(stage.question)} />}
        {card && <Choices key={card.text} card={card} busy={p.busy} onAct={p.act} onNext={p.read} />}
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  all: { flex: 1, backgroundColor: color.paper },
  top: { paddingHorizontal: gap.side - 10, paddingVertical: gap.xs },
  wait: { flex: 1, paddingHorizontal: gap.side },
  page: { flexGrow: 1, paddingHorizontal: gap.side, paddingTop: gap.l, paddingBottom: gap.xl },
});
