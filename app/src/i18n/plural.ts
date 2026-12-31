/** 1 вопрос, 2 вопроса, 5 вопросов: the form of a Russian noun after `n`. */
export function ruForm(n: number, one: string, few: string, many: string): string {
  const last = Math.abs(n) % 10;
  const teen = Math.abs(n) % 100;
  if (last === 1 && teen !== 11) return one;
  return last >= 2 && last <= 4 && (teen < 12 || teen > 14) ? few : many;
}

/** 1 question, 2 questions. */
export const enForm = (n: number, one: string, many: string): string => (Math.abs(n) === 1 ? one : many);
