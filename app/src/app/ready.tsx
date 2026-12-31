import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { BackHandler, View } from 'react-native';

import { api, Trouble } from '@/api';
import { useT } from '@/i18n';
import { PacePick, type Pace } from '@/parts/PacePick';
import { TimePick } from '@/parts/TimePick';
import { turnOff, turnOn } from '@/reminders';
import { lostSession, take, useLearner } from '@/state/app';
import { useNow } from '@/state/clock';
import { useSay } from '@/state/load';
import { gap } from '@/theme';
import { Bar, Button, say, Screen, Txt } from '@/ui';
import { useReady } from '@/ui/useReady';
import { phoneZone } from '@/zone';

const clock = (d: Date) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;

/** After his first questions: how many a day, when, and whether the phone should remind him. One question at a time. */
export default function Ready() {
  const t = useT();
  const r = t.practice.ready;
  const why = useSay();
  const { me, today } = useLearner();
  const [step, setStep] = useState<'pace' | 'time' | 'remind'>('pace');
  const [pace, setPace] = useState<Pace | null>(null);
  const [time, setTime] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const now = useNow();
  // The second tap of a double one would choose for him in the next question.
  const ready = useReady(step);
  const home = () => router.dismissTo('/today');

  // Android's own way back does what the arrow at the top does.
  useEffect(() => {
    if (step !== 'time') return;
    const key = BackHandler.addEventListener('hardwareBackPress', () => {
      setStep('pace');
      return true;
    });
    return () => key.remove();
  }, [step]);

  const save = async (at: string) => {
    if (busy || !pace || !ready()) return;
    setTime(at);
    setBusy(true);
    try {
      const first = { questions: pace, time: at, first: true } as const;
      const zone = phoneZone() ?? me.zone;
      const saved = await api.settings({ ...first, zone }).catch((e: unknown) => {
        // A zone the server does not know must not keep him here: it goes on with the one it has.
        if (e instanceof Trouble && e.code === 'bad') return api.settings(first);
        throw e;
      });
      take({ me: saved.me, today: saved.today });
      // The bot reminds those who have it.
      if (saved.me.guest) setStep('remind');
      else home();
    } catch (e) {
      setTime(null);
      if (!lostSession(e)) say(why(e));
    } finally {
      setBusy(false);
    }
  };
  const remind = async (yes: boolean) => {
    if (!ready()) return;
    setBusy(true);
    if (!yes) await turnOff();
    else if (!(await turnOn(me, today, t.common.reminder))) say(r.refused);
    home();
  };

  if (step === 'remind') {
    return (
      <Screen
        ground="sun"
        footer={
          <>
            <Button label={r.remindYes} busy={busy} onPress={() => void remind(true)} />
            <Button label={t.common.later} look="light" disabled={busy} onPress={() => void remind(false)} />
          </>
        }
      >
        <View style={{ flex: 1, justifyContent: 'center', gap: gap.m }}>
          <Txt as="huge" accessibilityRole="header">
            {r.remind(me.time)}
          </Txt>
          <Txt>{r.remindNote}</Txt>
        </View>
      </Screen>
    );
  }
  return (
    <Screen key={step} header={<Bar backLabel={t.common.back} onBack={step === 'time' ? () => setStep('pace') : undefined} />}>
      <View style={{ gap: gap.xl, paddingBottom: gap.l }}>
        <View style={{ gap: gap.s }}>
          <Txt as="title" accessibilityRole="header">
            {step === 'pace' ? r.pace : r.time}
          </Txt>
          <Txt tone="grey">{step === 'pace' ? r.advice : r.timeNote(clock(new Date(now)))}</Txt>
        </View>
        {step === 'pace' ? (
          <PacePick
            value={pace}
            onPick={(n) => {
              setPace(n);
              setStep('time');
            }}
          />
        ) : (
          <TimePick value={time} disabled={busy} onPick={(at) => void save(at)} />
        )}
      </View>
    </Screen>
  );
}
