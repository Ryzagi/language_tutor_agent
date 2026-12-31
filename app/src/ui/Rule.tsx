import { View } from 'react-native';

import type { RuleCard } from '@/api/types';
import { color, gap, round } from '@/theme';

import { Txt } from './Txt';

/** A text whose words in *asterisks* carry the form: they stand on the yellow of a filled gap. */
export function Marked({ text }: { text: string }) {
  return (
    <Txt style={{ fontWeight: '600' }}>
      {text.split('*').map((part, i) => (
        <Txt key={i} style={i % 2 ? { fontWeight: '700', backgroundColor: color.sun } : { fontWeight: '600' }}>
          {part}
        </Txt>
      ))}
    </Txt>
  );
}

type Words = { examples: string; trap: string };

/** A theme's rule: what it says, its forms one a line, examples, and the mistake to look out for. */
export function Rule({ card, words, title = true }: { card: RuleCard; words: Words; title?: boolean }) {
  return (
    <View style={{ gap: gap.l }}>
      {title && (
        <Txt as="title" accessibilityRole="header">
          {card.title}
        </Txt>
      )}
      <Txt>{card.summary}</Txt>
      {card.forms.length > 0 && (
        <View style={{ backgroundColor: color.mist, borderRadius: round.button, paddingHorizontal: gap.l, paddingVertical: gap.m, gap: 6 }}>
          {card.inline ? (
            <Txt style={{ fontWeight: '700' }}>{card.forms.join(' · ')}</Txt>
          ) : (
            card.forms.map((form, i) => <Form key={i} text={form} />)
          )}
        </View>
      )}
      {card.examples.length > 0 && (
        <View style={{ gap: gap.s }}>
          <Txt as="label" tone="grey">
            {words.examples}
          </Txt>
          {card.examples.map((e, i) => (
            <Marked key={i} text={e} />
          ))}
        </View>
      )}
      {card.trap && (
        <View style={{ backgroundColor: color.missPale, borderRadius: round.button, paddingHorizontal: gap.l, paddingVertical: gap.m, gap: 4 }}>
          <Txt as="label" tone="miss">
            {words.trap}
          </Txt>
          <Txt>{card.trap}</Txt>
        </View>
      )}
    </View>
  );
}

/** "I/you/we/they — have": who on the left, the form on the right. A form of another shape takes the whole line. */
function Form({ text }: { text: string }) {
  const at = text.indexOf(' — ');
  if (at < 0) return <Txt style={{ fontWeight: '700' }}>{text}</Txt>;
  return (
    <View style={{ flexDirection: 'row', gap: gap.m, alignItems: 'baseline' }}>
      <Txt tone="grey" style={{ flex: 1 }}>
        {text.slice(0, at)}
      </Txt>
      <Txt style={{ flex: 1.2, fontWeight: '700' }}>{text.slice(at + 3)}</Txt>
    </View>
  );
}
