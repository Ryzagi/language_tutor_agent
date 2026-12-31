import { View } from 'react-native';

import type { Ui } from '@/api/types';
import { useT } from '@/i18n';
import { load, useLearner } from '@/state/app';
import { gap } from '@/theme';
import { Pick } from '@/ui';

import { useSave } from '../useSave';
import { Frame } from './Frame';

const languages: Ui[] = ['ru', 'en'];

/** The language of the explanations, or (`ui`) of the app itself. */
export function Language({ of }: { of: 'explain' | 'ui' }) {
  const t = useT().mine;
  const { me } = useLearner();
  const { wanted, save } = useSave();
  const chosen = wanted[of] ?? me[of];
  const pick = async (l: Ui) => {
    // The first screen holds titles of themes in the language the app spoke before.
    if (chosen !== l && (await save({ [of]: l })) && of === 'ui') void load();
  };
  return (
    <Frame title={of === 'ui' ? t.app.title : t.explain.title} body={of === 'ui' ? t.app.body : undefined}>
      <View accessibilityRole="radiogroup" style={{ gap: gap.s }}>
        {languages.map((l) => (
          <Pick key={l} label={t.languages[l]} on={chosen === l} onPress={() => void pick(l)} />
        ))}
      </View>
    </Frame>
  );
}
