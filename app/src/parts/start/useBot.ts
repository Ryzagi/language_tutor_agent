import { Linking } from 'react-native';

import { useT } from '@/i18n';
import { say } from '@/ui';

/** Opens the bot in Telegram, or says how to reach it by hand. */
export function useBot(): (address: string) => void {
  const { botFailed } = useT().start;
  return (address) => void Linking.openURL(address).catch(() => say(botFailed));
}
