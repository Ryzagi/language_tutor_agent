import { useT } from '@/i18n';
import { Txt } from '@/ui';

/** The words Riot Games asks for of whoever uses its names. They stay in English in both languages. */
export const RIOT =
  "Langcher isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.";

/**
 * Whose the names of the games are. It stands under the games, and so only where the server offers them by name; `short`
 * is without the words of Riot Games, for the start, where the whole of it would be the longest text on the screen.
 */
export function GamesNotice({ short = false }: { short?: boolean }) {
  const { games } = useT().common;
  return (
    <Txt as="small" tone="grey">
      {short ? games.body : `${games.body} ${RIOT}`}
    </Txt>
  );
}
