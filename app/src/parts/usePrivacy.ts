import { Linking } from 'react-native';

import { address } from '@/api/client';
import { useT } from '@/i18n';
import { useApp } from '@/state/app';
import { say } from '@/ui';

/** Opens the page on what is kept of him and how he has it deleted. The server gives it to everyone: both stores ask for its address. */
export function usePrivacy(): () => void {
  const { privacyFailed } = useT().common;
  const ui = useApp((s) => s.ui);
  return () => void Linking.openURL(`${address}/privacy?ui=${ui}`).catch(() => say(privacyFailed));
}
