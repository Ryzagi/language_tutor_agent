import Svg, { Path } from 'react-native-svg';

import { color } from '@/theme';

/** Line icons drawn on a square of 24. */
const lines = {
  close: 'M6 6l12 12M18 6L6 18',
  back: 'M15 5l-7 7 7 7',
  forward: 'M9 5l7 7-7 7',
  down: 'M5 9l7 7 7-7',
  check: 'M5 12.5l4.500 4.500L19 7.500',
  again: 'M20 11a8 8 0 1 0-2.300 6.300M20 5v6h-6',
  eye: 'M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12zM12 9.300a2.700 2.700 0 1 0 0 5.400 2.700 2.700 0 0 0 0-5.400z',
  bell: 'M6 17h12l-1.500-2.500V10a4.500 4.500 0 0 0-9 0v4.500L6 17zM10 20h4',
  flag: 'M6 21V4h11l-2 4 2 4H6',
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  undo: 'M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
} as const;

const solid = {
  play: 'M7 4.300v15.400a1 1 0 0 0 1.540.840l12-7.700a1 1 0 0 0 0-1.680l-12-7.700A1 1 0 0 0 7 4.300z',
  pause: 'M6.500 4h3.500a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H6.500a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM14 4h3.500a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H14a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z',
} as const;

export type IconName = keyof typeof lines | keyof typeof solid;

export function Icon({ name, size = 24, ink = color.ink, weight = 2.4 }: { name: IconName; size?: number; ink?: string; weight?: number }) {
  const line = name in lines;
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none" accessible={false}>
      {line ? (
        <Path d={lines[name as keyof typeof lines]} stroke={ink} strokeWidth={weight} strokeLinecap="round" strokeLinejoin="round" />
      ) : (
        <Path d={solid[name as keyof typeof solid]} fill={ink} />
      )}
    </Svg>
  );
}
