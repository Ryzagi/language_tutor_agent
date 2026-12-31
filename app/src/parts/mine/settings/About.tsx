import { View } from 'react-native';

import { version } from '@/api/client';
import { useT } from '@/i18n';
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
  return (
    <Frame title="Langcher" body={t.version(version)}>
      {me.guest && <Part title={t.guest} body={t.guestBody} />}
      <Part title={t.practice} body={t.practiceBody} />
      <View>
        <Part title={t.records} body={t.recordsBody} />
        <Row label={common.privacy} onPress={privacy} />
      </View>
      <Part title={t.font} body={t.fontBody} />
    </Frame>
  );
}

const Part = ({ title, body }: { title: string; body: string }) => (
  <View style={{ gap: gap.xs }}>
    <Txt as="heading" accessibilityRole="header">
      {title}
    </Txt>
    <Txt>{body}</Txt>
  </View>
);
