/**
 * One recording: loaded whole before it plays, since they are short and a mobile network may stop half way. A phone that
 * cannot play it, or a network that never brings it, ends in "failed", and the screen then offers to read instead.
 */
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus, type AudioPlayer } from 'expo-audio';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

const PATIENCE = 9000;

export type Sound = {
  state: 'loading' | 'ready' | 'playing' | 'failed';
  /** From 0 to 1. */
  at: number;
  seconds: number;
  toggle: () => void;
};

/** Other music gets quieter meanwhile. `always`: heard in silent mode too. */
const prepare = (always: boolean) => setAudioModeAsync({ playsInSilentMode: always, interruptionMode: 'duckOthers' }).catch(() => undefined);

let last: AudioPlayer | null = null;
/** One voice at a time: what was started before falls silent. */
function start(player: AudioPlayer): void {
  try {
    if (last !== player) last?.pause();
  } catch {
    // It went away together with its screen.
  }
  last = player;
  player.play();
}

/**
 * `auto` starts it as soon as it is there: "always" for an exercise to listen to, "aloud" for one that only goes with a
 * text and so keeps quiet when the phone is silent. What he starts himself is always heard.
 */
export function useSound(url: string | null, auto: 'always' | 'aloud' | false = false): Sound {
  const player = useAudioPlayer(url ? { uri: url } : null, { downloadFirst: true, updateInterval: 90 });
  const now = useAudioPlayerStatus(player);
  const [lateFor, setLateFor] = useState<string | null>(null);
  const started = useRef<string | null>(null);

  useEffect(() => {
    if (!url || now.isLoaded) return;
    const t = setTimeout(() => setLateFor(url), PATIENCE);
    return () => clearTimeout(t);
  }, [url, now.isLoaded]);
  useEffect(() => {
    if (!auto || !url || !now.isLoaded || started.current === url) return;
    started.current = url;
    void prepare(auto === 'always').then(() => start(player));
  }, [auto, url, now.isLoaded, player]);

  // An iPhone lets his own music come back once a recording has ended or was paused, but not when its player goes away
  // while it plays. Before the library lets go of the player, which it does in an effect of its own.
  useLayoutEffect(
    () => () => {
      try {
        player.pause();
      } catch {
        // Gone already.
      }
    },
    [player],
  );

  const toggle = useCallback(() => {
    if (player.playing) return player.pause();
    void prepare(true).then(async () => {
      if (player.duration > 0 && player.currentTime >= player.duration - 0.05) await player.seekTo(0);
      start(player);
    });
  }, [player]);

  const late = url !== null && lateFor === url;
  const over = now.didJustFinish || (now.duration > 0 && !now.playing && now.currentTime >= now.duration - 0.05);
  return {
    state: now.error || (late && !now.isLoaded) ? 'failed' : now.playing ? 'playing' : now.isLoaded ? 'ready' : 'loading',
    at: over || !now.duration ? 0 : Math.min(1, now.currentTime / now.duration),
    seconds: now.duration || 0,
    toggle,
  };
}
