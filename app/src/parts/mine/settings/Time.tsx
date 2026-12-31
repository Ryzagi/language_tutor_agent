import { View } from 'react-native';

import { useT } from '@/i18n';
import { when } from '@/i18n/when';
import { TimePick } from '@/parts/TimePick';
import { useLearner } from '@/state/app';
import { useNow } from '@/state/clock';
import { gap } from '@/theme';
import { Button, Txt } from '@/ui';
import { phoneZone } from '@/zone';

import { useSave } from '../useSave';
import { Frame } from './Frame';

/** What a clock in that zone shows now; null when this phone does not know the zone. */
function clockIn(zone: string, now: number): string | null {
  try {
    return new Intl.DateTimeFormat('en-GB', { timeZone: zone, hour: '2-digit', minute: '2-digit' }).format(now);
  } catch {
    return null;
  }
}

export function Time() {
  const { common, mine } = useT();
  const t = mine.time;
  const { me, today } = useLearner();
  const { wanted, save } = useSave();
  const chosen = wanted.time ?? me.time;
  const now = useNow();
  const next = when(today.next_at, now);
  const zone = phoneZone();
  const [phone, server] = [zone ? clockIn(zone, now) : null, clockIn(me.zone, now)];
  return (
    <Frame title={t.title} body={me.paused ? mine.profile.pausedBody : next.clock === me.time ? t.next(common.at(next)) : t.then(common.at(next), me.time)}>
      {zone && phone && server && phone !== server && (
        <View style={{ gap: gap.m }}>
          <Txt>{t.zone(phone, server)}</Txt>
          <Button label={t.useZone} look="quiet" busy={wanted.zone !== undefined} onPress={() => void save({ zone })} />
        </View>
      )}
      <TimePick value={chosen} onPick={(time) => time !== chosen && void save({ time })} />
    </Frame>
  );
}
