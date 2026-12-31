import { codeOf, whole } from './code';

it('takes the code in any form', () => {
  for (const typed of ['ABCD-2345', 'abcd2345', 'abcd 2345', ' ABCD – 2345 ', 'Your code: ABCD-2345', 'Твой код для приложения: ABCD-2345.', 'ABCD-23456']) {
    expect(codeOf(typed)).toBe('ABCD-2345');
  }
  expect(whole('ABCD-2345')).toBe(true);
});

it('puts the dash in with the fifth sign, so that it can be deleted', () => {
  expect(['a', 'abcd', 'abcd2', 'ABCD-', 'ABCD-23'].map(codeOf)).toEqual(['A', 'ABCD', 'ABCD-2', 'ABCD', 'ABCD-23']);
  expect(whole('ABCD-23')).toBe(false);
});
