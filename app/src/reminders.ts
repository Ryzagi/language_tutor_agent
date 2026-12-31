/**
 * Reminders made on this phone, without a server to push them: for each of the next days one at the learner's time and
 * one more while its questions wait, renewed whenever his day is known anew. After a week without the app they stop.
 */
import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

import type { Me, Today } from '@/api/types';

const KEY = 'reminders';
const CHANNEL = 'daily';
const DAYS = 7;
const MINUTE = 60_000;
/** In minutes, as every clock time below. */
const HOUR = 60;
const DAY = 24 * HOUR;
/** The second reminder of a day comes this long before its end, and never sooner after its first. */
const APART = 4 * HOUR;

/** What a clock shows, "09:30", in minutes since midnight; and one that has run over it. */
const minutes = (shown: string) => Number(shown.slice(0, 2)) * HOUR + Number(shown.slice(3, 5));
const clock = (m: number) => (m + DAY) % DAY;

export type ReminderTexts = { channel: string; title: string; body: string };

Notifications.setNotificationHandler({
  // He is in the app: nothing to remind him of.
  handleNotification: async () => ({ shouldShowBanner: false, shouldShowList: false, shouldPlaySound: false, shouldSetBadge: false }),
});

/** What he chose on this phone. A phone that will not say is like one on which he was never asked. */
export function remindersOn(): boolean {
  try {
    return SecureStore.getItem(KEY) === 'on';
  } catch {
    return false;
  }
}

/** Asks the phone's leave. False when he has refused it, now or before: only the phone's own settings change that. */
export async function turnOn(me: Me, today: Today, texts: ReminderTexts): Promise<boolean> {
  try {
    if (Platform.OS === 'android') await channel(texts);
    let leave = await Notifications.getPermissionsAsync();
    if (!leave.granted && leave.canAskAgain) leave = await Notifications.requestPermissionsAsync({ ios: { allowAlert: true, allowSound: true, allowBadge: false } });
    SecureStore.setItem(KEY, leave.granted ? 'on' : 'off');
    if (leave.granted) await renew(me, today, texts);
    return leave.granted;
  } catch {
    return false;
  }
}

export async function turnOff(): Promise<void> {
  stop();
  try {
    SecureStore.setItem(KEY, 'off');
  } catch {
    // Those that are set go all the same.
  }
  await Notifications.cancelAllScheduledNotificationsAsync().catch(() => undefined);
}

export async function clearReminders(): Promise<void> {
  stop();
  if (remindersOn()) await Notifications.cancelAllScheduledNotificationsAsync().catch(() => undefined);
  await SecureStore.deleteItemAsync(KEY).catch(() => undefined);
}

/**
 * When a day that ends at `end`, with the clock at `shown`, is spoken of once more: four hours before, or at nine in the
 * evening when that would be at night. So does the bot.
 */
function late(end: number, shown: number): number {
  const early = clock(shown - APART);
  return end - (early < 8 * HOUR || early >= 22 * HOUR ? clock(shown - 21 * HOUR) : APART) * MINUTE;
}

/**
 * When to remind him: as each of his next days begins, and once more while its questions wait. They wait until he opens
 * the app, and then all is set anew. Only one who has the bot may answer there without this phone knowing of it, so he is
 * reminded once more in the present day alone.
 */
export function times(me: Pick<Me, 'guest' | 'time' | 'paused'>, today: Pick<Today, 'finished' | 'next_at'>, now = Date.now()): Date[] {
  if (me.paused) return [];
  const next = Date.parse(today.next_at);
  const begins = minutes(today.next_at.slice(11));
  // When he has just changed his time, the next day still begins at the old one, and lasts twelve hours at least.
  const day = clock(minutes(me.time) - begins);
  const second = next + (day < DAY / 2 ? day + DAY : day) * MINUTE;
  const starts = [next, ...Array.from({ length: DAYS }, (_, i) => second + i * DAY * MINUTE)];
  const still = late(next, begins);
  const all = !today.finished && still > now + HOUR * MINUTE && next - now < DAY * MINUTE ? [still] : [];
  for (let i = 0; i < DAYS; i++) {
    const [start, end] = [starts[i]!, starts[i + 1]!];
    const again = late(end, minutes(me.time));
    all.push(start);
    if (me.guest && again >= start + APART * MINUTE) all.push(again);
  }
  return all.filter((t) => t > now).map((t) => new Date(t));
}

/** What the reminders were last set for, and how many times they were: an older setting that is still at work gives way. */
let last = '';
let run = 0;
const stop = () => {
  last = '';
  run++;
};

/** Set the reminders anew. Cheap to call often: nothing is done while the times and the words are the same. */
export async function renew(me: Me, today: Today, texts: ReminderTexts): Promise<void> {
  if (!remindersOn()) return;
  const at = times(me, today);
  const sign = JSON.stringify([at, texts]);
  if (sign === last) return;
  last = sign;
  const mine = ++run;
  try {
    await Notifications.cancelAllScheduledNotificationsAsync();
    if (Platform.OS === 'android') await channel(texts);
    for (const date of at) {
      if (mine !== run) return;
      await Notifications.scheduleNotificationAsync({
        content: { title: texts.title, body: texts.body, sound: true },
        trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date, channelId: CHANNEL },
      });
    }
  } catch (e) {
    // Half of them may be missing: the next time they are asked for they are all set again.
    if (mine === run) last = '';
    throw e;
  }
}

const channel = (texts: ReminderTexts) => Notifications.setNotificationChannelAsync(CHANNEL, { name: texts.channel, importance: Notifications.AndroidImportance.DEFAULT });
