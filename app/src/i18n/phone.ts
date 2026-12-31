import { getLocales } from 'expo-localization';

import type { Ui } from '@/api/types';

const RUSSIAN_READ = ['ru', 'be', 'uk', 'kk', 'ky', 'uz', 'tg', 'hy', 'az', 'ka', 'tt', 'ba'];

/** What a phone in this language most likely wants: Russian where Russian is widely read, English elsewhere. */
export const phoneUi = (): Ui => (RUSSIAN_READ.includes(getLocales()[0]?.languageCode ?? 'ru') ? 'ru' : 'en');
