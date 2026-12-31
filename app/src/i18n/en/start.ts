import type { Texts } from '..';

const of: Record<string, string> = { en: 'English ', es: 'Spanish ', zh: 'Chinese ' };

export const start: Texts['start'] = {
  otherUi: 'Русский',
  welcome: {
    tagline: 'A little\nlanguage\nevery ___',
    gap: 'day',
    finds: "We find gaps you don't know you have",
    what: 'A few short questions a day, with explanations.',
    begin: 'Start',
    haveCode: 'I have a code from the bot',
    down: 'The server is not answering right now. Try again a bit later.',
    busy: 'Too many people are starting right now. Try again a bit later.',
    full: 'New learners start in Telegram for now',
    fullHow: 'Start in the Langcher bot, then get a code from it and carry on here.',
  },
  bot: 'Open the bot',
  botFailed: "Telegram didn't open. Find the bot there and send it /app.",
  code: {
    title: 'Enter the code from the bot',
    field: 'Code from the bot',
    form: 'XXXX-XXXX',
    wrong: "That code didn't work: it has a typo, was already used or has expired. Check it, or get a new one from the bot.",
    how: 'No code yet? Open the bot and it will send you one.',
    howByHand: 'No code yet? Send /app to the Langcher bot in Telegram and it will send you one.',
    enter: 'Sign in',
  },
  steps: 'To your first questions',
  language: {
    title: 'Which language are we learning?',
    names: { en: 'English', es: 'Spanish', zh: 'Chinese', de: 'German', fr: 'French' },
    soon: 'soon',
  },
  interests: { title: 'What should your sentences be about?', note: 'Pick one or more topics.', games: 'Games' },
  level: {
    title: (course) => `What's your ${of[course] ?? ''}level right now?`,
    note: 'It decides where we start.',
    zero: "I'm starting from zero",
    know: 'I know my level',
    unsure: 'Not sure?',
    test: (n) => `A short test of ${n} ${n === 1 ? 'question' : 'questions'} will show your level.`,
    take: 'Take the test',
  },
  test: {
    dontKnow: "I don't know",
    reading: 'Show pinyin',
    again: 'Send the answer again',
    stop: 'Stop the test',
    stopAsk: 'Stop the test?',
    stopSome: 'We will work out your level from the answers you have given.',
    stopNone: "Without any answers the test can't show your level.",
    goOn: 'Go on with the test',
    result: 'The test shows',
  },
};
