import { router } from 'expo-router';
import { ActivityIndicator, FlatList, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useT } from '@/i18n';
import { useWords } from '@/parts/mine/useWords';
import { WordRow } from '@/parts/mine/WordRow';
import { useLearner } from '@/state/app';
import { color, gap } from '@/theme';
import { Button, Link, Screen, Txt, Wait } from '@/ui';

/** The words that came to him out of the explanations: those due for a review first of all, and then every one. */
export default function WordsTab() {
  const t = useT().mine.words;
  const edge = useSafeAreaInsets();
  const { home, me, today } = useLearner();
  const { shown, error, busy, again, more } = useWords(`${home.words_due} ${today.answered}`);

  if (!shown) {
    return (
      <Screen tabs>
        <Title text={t.title} />
        <Wait load={{ error, busy, again }} />
      </Screen>
    );
  }
  if (shown.total === 0) {
    return (
      <Screen tabs>
        <Title text={t.empty} />
        <Txt style={{ marginTop: gap.m }}>{t.emptyBody}</Txt>
      </Screen>
    );
  }
  return (
    <View style={{ flex: 1, backgroundColor: color.paper, paddingTop: edge.top }}>
      <FlatList
        data={shown.words}
        keyExtractor={(w) => String(w.id)}
        renderItem={({ item }) => <WordRow word={item} due={!item.learned && item.due_day <= today.day} lang={me.course} />}
        contentContainerStyle={{ paddingHorizontal: gap.side, paddingBottom: gap.xl }}
        showsVerticalScrollIndicator={false}
        onEndReached={() => !error && more()}
        onEndReachedThreshold={0.6}
        ListHeaderComponent={
          <View style={{ marginBottom: gap.m }}>
            <Title text={shown.due ? t.due(shown.due) : t.title} />
            {shown.due ? (
              <View style={{ marginTop: gap.xl, marginBottom: gap.xxl }}>
                <Button label={t.review} onPress={() => router.navigate('/review')} />
              </View>
            ) : (
              <Txt style={{ marginTop: gap.s, marginBottom: gap.xl }}>{t.noneDue}</Txt>
            )}
            <Txt as="label" tone="grey" accessibilityRole="header">
              {t.total(shown.total)}
            </Txt>
          </View>
        }
        ListFooterComponent={
          shown.page + 1 >= shown.pages ? undefined : error && !busy ? (
            <View style={{ alignItems: 'center', paddingTop: gap.l }}>
              <Txt as="small" tone="grey" center>
                {error}
              </Txt>
              <Link label={t.more} tone="ink" onPress={more} />
            </View>
          ) : (
            <ActivityIndicator color={color.ink} style={{ paddingVertical: gap.xl }} />
          )
        }
      />
    </View>
  );
}

const Title = ({ text }: { text: string }) => (
  <Txt as="huge" accessibilityRole="header" style={{ marginTop: gap.xl }}>
    {text}
  </Txt>
);
