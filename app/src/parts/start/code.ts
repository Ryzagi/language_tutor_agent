/** The code of the bot as he types it, or pastes it with anything around it: "ABCD-2345". */
export function codeOf(typed: string): string {
  const text = typed.toUpperCase();
  const all = (/(?<![A-Z0-9])[A-Z0-9]{4}[-–—][A-Z0-9]{4}(?![A-Z0-9])/.exec(text)?.[0] ?? text).replace(/[^A-Z0-9]/g, '').slice(0, 8);
  // The dash waits for the fifth sign: one that came with the fourth could not be deleted.
  return all.length > 4 ? `${all.slice(0, 4)}-${all.slice(4)}` : all;
}

export const whole = (code: string): boolean => code.length === 9;
