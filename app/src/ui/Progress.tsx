import { View } from 'react-native';

import { gap } from '@/theme';

import { IconButton } from './Button';
import { Cells } from './Cells';

type Props = { onClose: () => void; closeLabel: string; label?: string; of?: number; full?: number; right?: React.ReactNode };

/** The top line while he answers: the way out, and how many questions there are and are behind him. */
export function Progress({ onClose, closeLabel, label, of = 0, full = 0, right }: Props) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: gap.s, minHeight: 48 }}>
      <IconButton name="close" label={closeLabel} onPress={onClose} />
      <View style={{ flex: 1 }}>{of > 0 && <Cells of={of} full={full} at={full} height={12} label={label} />}</View>
      <View style={{ minWidth: 8 }}>{right}</View>
    </View>
  );
}
