import { useAudioPlayer } from 'expo-audio';
import { useEffect, useEffectEvent } from 'react';

import { useT } from '@/i18n';
import { useSound } from '@/sound/useSound';
import { Player } from '@/ui';

type Props = {
  url: string;
  size: 'big' | 'small';
  /** Starts by itself: an exercise to listen to always, any other only when the phone is not silent. */
  auto: 'always' | 'aloud' | false;
  /** It will not play here. */
  onFail?: () => void;
};

/** One recording. Give it its address as its key: the player underneath would play the old one for a new address. */
export function Recording({ url, size, auto, onFail }: Props) {
  const t = useT().practice;
  const sound = useSound(url, auto);
  const failed = sound.state === 'failed';
  const tell = useEffectEvent(() => onFail?.());
  useEffect(() => {
    if (failed) tell();
  }, [failed]);
  return <Player sound={sound} seed={url} size={size} label={t.listen} failed={t.noSound} />;
}

/** Fetches the recording of the question that comes next while he reads this answer. */
export function Fetch({ url }: { url: string }) {
  useAudioPlayer({ uri: url }, { downloadFirst: true });
  return null;
}
