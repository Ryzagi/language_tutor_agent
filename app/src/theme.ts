/**
 * The look: yellow, ink and white. The yellow block is the gap in a sentence and the foot of the L in the logo; it is
 * used for that, for the day's questions and for the ground of the first screens, and for nothing else. Green and red
 * say right and wrong only, and always beside words or a sign that say the same.
 */
export const color = {
  sun: '#ffcf38',
  ink: '#17181d',
  paper: '#ffffff',
  mist: '#eef0f3',
  line: '#dce0e6',
  /** Secondary text on white and on mist. */
  grey: '#616772',
  /** Secondary text on yellow and on ink. */
  onSun: 'rgba(23,24,29,0.72)',
  onInk: '#cfd3da',
  right: '#0f7352',
  rightPale: '#dff3e9',
  miss: '#a92c37',
  missPale: '#fbe8e6',
} as const;

/** Distances, from the smallest. A screen's sides are `side`. */
export const gap = { xs: 4, s: 8, m: 12, l: 16, xl: 24, xxl: 36, side: 22 } as const;

export const round = { cell: 5, block: 9, button: 19, tile: 34 } as const;

const font = 'Onest';

export const type = {
  huge: { fontFamily: font, fontWeight: '800', fontSize: 38, lineHeight: 44, letterSpacing: -1.3 },
  title: { fontFamily: font, fontWeight: '800', fontSize: 28, lineHeight: 33, letterSpacing: -0.8 },
  heading: { fontFamily: font, fontWeight: '700', fontSize: 19, lineHeight: 24, letterSpacing: -0.3 },
  body: { fontFamily: font, fontWeight: '500', fontSize: 17, lineHeight: 24.5 },
  label: { fontFamily: font, fontWeight: '600', fontSize: 16, lineHeight: 21 },
  small: { fontFamily: font, fontWeight: '500', fontSize: 14.5, lineHeight: 20 },
} as const;

export type Type = keyof typeof type;
export type Color = keyof typeof color;

/** How far the phone's own text size may stretch ours before a screen would break. */
export const maxScale = 1.35;
