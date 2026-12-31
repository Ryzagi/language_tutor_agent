import { fireEvent, render, screen } from '@testing-library/react-native';

import { Answers, Rich, Rule, Sentence } from '.';

it('reads a sentence aloud with its gap, and then with the word in it', async () => {
  await render(<Sentence text="Where ___ you from?" lang="en" />);
  expect(screen.getByLabelText('Where пропуск you from?')).toBeOnTheScreen();
  await screen.rerender(<Sentence text="Where ___ you from?" filled="are" lang="en" />);
  expect(screen.getByLabelText('Where are you from?')).toBeOnTheScreen();
  expect(screen.getByText('are')).toBeOnTheScreen();
});

it('takes one answer only', async () => {
  const pick = jest.fn();
  const options = ['a', 'is a', 'is'].map((text) => ({ text, reading: null }));
  await render(<Answers options={options} picked={null} onPick={pick} />);
  await fireEvent.press(screen.getByText('is a'));
  expect(pick).toHaveBeenCalledWith(1);
  await screen.rerender(<Answers options={options} picked={1} onPick={pick} />);
  await fireEvent.press(screen.getByText('is'));
  expect(pick).toHaveBeenCalledTimes(1);
});

it('opens a folded quote', async () => {
  await render(<Rich text="Что не получилось <blockquote expandable>Первое.</blockquote>" />);
  const quote = screen.getByRole('button');
  expect(quote).toBeCollapsed();
  await fireEvent.press(quote);
  expect(screen.getByRole('button')).toBeExpanded();
});

it('sets the forms of a rule apart', async () => {
  const card = { theme: 't', title: 'To be', summary: 'Быть.', forms: ['I — am', 'he/she/it — is'], inline: false, examples: ['We *are* here.'], trap: null };
  await render(<Rule card={card} words={{ examples: 'Примеры', trap: 'Ловушка' }} />);
  for (const text of ['To be', 'I', 'he/she/it', 'is', 'Примеры']) expect(screen.getByText(text)).toBeOnTheScreen();
  expect(screen.queryByText('Ловушка')).toBeNull();
});
