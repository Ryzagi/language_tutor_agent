import { enForm } from '../plural';
import type { Texts } from '..';

export const tabs: Texts['tabs'] = {
  bar: { today: 'Today', plan: 'Plan', words: 'Words', profile: 'Profile' },
  stale: { text: 'Could not refresh, this is from the last time.', again: 'Refresh' },
  learning: 'Learning now',
  openRule: 'Open the rule',

  today: {
    left: (n) => `${n}\u00a0${enForm(n, 'question', 'questions')} left`,
    all: (n) => `${n} ${enForm(n, 'question', 'questions')} for\u00a0today`,
    extras: (n) => `${n} ${enForm(n, 'question', 'questions')} on\u00a0your mistake`,
    extrasNote: 'The day already counts. This helps you fix what went wrong.',
    done: "That's it for\u00a0today",
    next: (at) => `Your next questions are ${at}.`,
    right: (n, of) => `Right answers: ${n} of ${of}.`,
    settings: 'First questions\u00a0done',
    settingsNote: 'Now choose how many you want a day, and when.',
    paused: 'Paused right now',
    pausedNote: 'No questions or reminders come, and your streak waits for you.',
    start: 'Start',
    goOn: 'Continue',
    more: 'One more question',
    choose: 'Choose',
    resume: 'Resume',
    hard: 'Too hard',
    easy: 'Too easy',
    wordsDue: 'Words to review',
  },

  streak: {
    row: (n) => `${n} ${enForm(n, 'day', 'days')} in\u00a0a\u00a0row`,
    record: 'Record',
    freezes: 'Freezes in reserve',
    how: 'Your streak grows when you answer all the questions of the day. If you miss a day, a freeze keeps the streak going by itself. You get a new one for every 7 days in a row and can hold two at most.',
  },

  plan: {
    learned: (n, of) => `${n} of ${of} ${enForm(of, 'topic', 'topics')} learned`,
    known: (n) => `And ${n} more confirmed by a check`,
    colours: 'Black topics are yours, yellow ones you are learning now. Tap any to open it.',
    gaps: 'First we fill the gaps',
    gapsNote: 'Topics from lower levels that need some work.',
    paused: 'Paused',
    pausedNote: 'We will come back to this later.',
    next: 'Next',
    rest: (n) => `Other topics of this level: ${n}`,
    restOpen: 'Other topics of this level',
    state: {
      passed: 'Learned',
      known: 'Confirmed by a check',
      active: 'Learning now',
      paused: 'Paused, back later',
      next: 'One of the next',
      ahead: 'Still ahead',
      gap: 'A gap from a lower level',
    },
    cells: 'A right answer adds a cell, a mistake takes one away. The topic is learned once all are full and you have answered on at least five days.',
    knowNote: 'The check is five questions: get them all right and the topic counts as learned.',
    know: 'I know this',
    starting: 'Getting your questions ready',
  },

  stats: {
    title: 'Your answers',
    right: (n, of) => `${n} right out of ${of}`,
    none: 'No answers yet. The numbers appear after your first question.',
    mistakes: 'Mistakes in the last two weeks',
    noMistakes: 'No repeated mistakes in the last two weeks.',
    times: (n) => `${n} ${enForm(n, 'time', 'times')}`,
  },
};
