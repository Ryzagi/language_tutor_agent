import { ActivityIndicator, View } from 'react-native';

import { useT } from '@/i18n';
import type { Loaded } from '@/state/load';
import { color, gap } from '@/theme';

import { Button } from './Button';
import { Txt } from './Txt';

/** What a screen shows before it has anything: that it is loading, or why it could not and a way to try again. */
export function Wait({ load, on = 'paper' }: { load: Pick<Loaded<unknown>, 'error' | 'busy' | 'again'>; on?: 'paper' | 'sun' }) {
  const t = useT().common;
  return (
    <View style={{ flex: 1, justifyContent: 'center', gap: gap.xl, paddingVertical: gap.xxl }}>
      {load.error && !load.busy ? (
        <>
          <Txt center as="heading">
            {load.error}
          </Txt>
          <Button label={t.retry} look={on === 'sun' ? 'main' : 'quiet'} onPress={load.again} />
        </>
      ) : (
        <ActivityIndicator size="large" color={color.ink} />
      )}
    </View>
  );
}
