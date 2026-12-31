import * as Notifications from 'expo-notifications';
import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { Alert, AppState, Linking } from 'react-native';

import { useT } from '@/i18n';
import { remindersOn, turnOff, turnOn } from '@/reminders';
import { useLearner } from '@/state/app';

/** Whether this phone will remind him, looked up anew whenever he comes back: its own settings may have been changed. */
export function useReminders() {
  const { common, mine } = useT();
  const t = mine.profile;
  const { me, today } = useLearner();
  const [on, setOn] = useState(remindersOn);
  const busy = useRef(false);

  const look = useCallback(async () => {
    const wanted = remindersOn();
    const leave = wanted && (await Notifications.getPermissionsAsync().catch(() => null));
    // A tap made meanwhile knows better.
    if (!busy.current) setOn(wanted && (!leave || leave.granted));
  }, []);
  useFocusEffect(
    useCallback(() => {
      void look();
      const back = AppState.addEventListener('change', (now) => now === 'active' && void look());
      return () => back.remove();
    }, [look]),
  );

  const turn = async (to: boolean) => {
    if (busy.current) return;
    busy.current = true;
    setOn(to);
    try {
      if (!to) await turnOff();
      else if (!(await turnOn(me, today, common.reminder))) {
        const buttons = [
          { text: common.later, style: 'cancel' as const },
          { text: t.openSettings, onPress: () => void Linking.openSettings() },
        ];
        Alert.alert(t.refused, t.refusedBody, buttons, { cancelable: true });
      }
    } finally {
      busy.current = false;
      setOn(remindersOn());
    }
  };
  return { on, turn };
}
