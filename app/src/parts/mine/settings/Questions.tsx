import { useT } from '@/i18n';
import { when } from '@/i18n/when';
import { PacePick, type Pace } from '@/parts/PacePick';
import { useLearner } from '@/state/app';
import { useNow } from '@/state/clock';

import { useSave } from '../useSave';
import { Frame } from './Frame';

export function Questions() {
  const { common, mine } = useT();
  const t = mine.questions;
  const { me, today } = useLearner();
  const now = useNow();
  const { wanted, save } = useSave();
  const chosen = wanted.questions ?? me.questions_next ?? me.questions;
  const at = common.at(when(today.next_at, now));
  // Before his first answer of the day only the server knows whether the day's questions have been opened.
  const body = me.questions_next !== null ? t.set(common.questions(me.questions), me.questions_next, at) : today.done > 0 ? t.next(at) : t.maybe(at);
  return (
    <Frame title={t.title} body={body}>
      <PacePick value={chosen as Pace} onPick={(questions) => questions !== chosen && void save({ questions })} />
    </Frame>
  );
}
