import type { RuleCard } from '@/api/types';
import { useT } from '@/i18n';
import { useLoad } from '@/state/load';
import { Rule, Sheet, Wait } from '@/ui';

/** The rule of a theme, looked up in passing. */
export function RuleSheet({ open, ask, onClose }: { open: boolean; ask: () => Promise<RuleCard>; onClose: () => void }) {
  return (
    <Sheet open={open} onClose={onClose}>
      <Inside ask={ask} />
    </Sheet>
  );
}

function Inside({ ask }: { ask: () => Promise<RuleCard> }) {
  const { rule } = useT().common;
  const card = useLoad(ask);
  return card.value ? <Rule card={card.value} words={rule} /> : <Wait load={card} />;
}
