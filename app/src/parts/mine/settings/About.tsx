import type { ReactNode } from 'react';
import { View } from 'react-native';

import { version } from '@/api/client';
import { useT } from '@/i18n';
import { GamesNotice } from '@/parts/GamesNotice';
import { usePrivacy } from '@/parts/usePrivacy';
import { useLearner } from '@/state/app';
import { gap } from '@/theme';
import { Row, Txt } from '@/ui';

import { Frame } from './Frame';

export function About() {
  const { common, mine } = useT();
  const t = mine.about;
  const { me } = useLearner();
  const privacy = usePrivacy();
  const games = me.interests_offered.filter((i) => i.game).map((i) => i.label);
  return (
    <Frame title="Langcher" body={t.version(version)}>
      {me.guest && <Part title={t.guest} body={t.guestBody} />}
      <Part title={t.practice} body={t.practiceBody} />
      <View>
        <Part title={t.records} body={t.recordsBody} />
        <Row label={common.privacy} onPress={privacy} />
      </View>
      {games.length > 0 && (
        <Part title={common.games.title} body={games.join(', ')}>
          <GamesNotice />
        </Part>
      )}
      <Part title={t.font} body={t.fontBody} />
    </Frame>
  );
}

const Part = ({ title, body, children }: { title: string; body?: string; children?: ReactNode }) => (
  <View style={{ gap: gap.xs }}>
    <Txt as="heading" accessibilityRole="header">
      {title}
    </Txt>
    {body !== undefined && <Txt>{body}</Txt>}
    {children}
  </View>
);
