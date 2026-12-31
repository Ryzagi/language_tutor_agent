import { enForm } from '../plural';
import type { Texts } from '..';

const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

export const common: Texts['common'] = {
  next: 'Next',
  back: 'Back',
  close: 'Close',
  cancel: 'Cancel',
  done: 'Done',
  retry: 'Try again',
  later: 'Not now',
  days: (n) => `${n} ${enForm(n, 'day', 'days')}`,
  questions: (n) => `${n} ${enForm(n, 'question', 'questions')}`,
  words: (n) => `${n} ${enForm(n, 'word', 'words')}`,
  outOf: (n, of) => `${n} of ${of}`,
  blank: 'blank',
  show: 'Show',
  trouble: {
    offline: 'No connection to the server. Check your internet and try again.',
    down: 'The server is not answering right now. Your progress is safe, try again a bit later.',
    fault: 'Something broke on the server. Try again.',
    slow: 'Too many tries in a row. Wait a little.',
    old: 'This has already changed. Open the screen again.',
    broke: 'Something broke. Your progress is safe, try again.',
    phone: 'The phone would not let the app read who is learning here. Try again, and if that does not help, restart your phone.',
  },
  reminder: { channel: 'Daily questions', title: "Today's questions are waiting", body: 'A couple of minutes, and the day counts.' },
  rule: { examples: 'Examples', trap: 'Watch out' },
  at: ({ clock, day, date, month }) => (day === 'today' ? `today at\u00a0${clock}` : day === 'tomorrow' ? `tomorrow at\u00a0${clock}` : `on ${months[month - 1]}\u00a0${date} at\u00a0${clock}`),
  pace: {
    1: 'A new topic about every 3 to 5 weeks',
    3: 'A new topic about every 8 days',
    5: 'A new topic about every 4 to 5 days',
    10: 'A new topic about every 2 to 3 days',
  },
  dayPart: { morning: 'Morning', day: 'Afternoon', evening: 'Evening', night: 'Before bed' },
  otherTime: 'Another time',
  update: { title: 'Time to update the app', body: 'This version no longer works with the server. Update it in the store.', go: 'Update' },
  games: { title: 'About the games', body: "Langcher isn't connected with the makers of these games. The names of the games and their characters belong to their owners." },
  privacy: 'Privacy policy',
  privacyFailed: 'The page did not open in the browser.',
};
