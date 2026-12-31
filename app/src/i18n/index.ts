/**
 * Every text of the app, in Russian and in English. The Russian ones give the shape and the English ones must have the
 * same, which the compiler checks. Russian speaks to the learner as "ты" and never in a form that has a gender; English
 * never uses a long dash.
 */
import type { Ui } from '@/api/types';
import { useApp } from '@/state/app';

import { common as enCommon } from './en/common';
import { mine as enMine } from './en/mine';
import { practice as enPractice } from './en/practice';
import { start as enStart } from './en/start';
import { tabs as enTabs } from './en/tabs';
import { common } from './ru/common';
import { mine } from './ru/mine';
import { practice } from './ru/practice';
import { start } from './ru/start';
import { tabs } from './ru/tabs';

const ru = { common, start, practice, tabs, mine };
export type Texts = typeof ru;

const all: Record<Ui, Texts> = { ru, en: { common: enCommon, start: enStart, practice: enPractice, tabs: enTabs, mine: enMine } };

export const textsOf = (ui: Ui): Texts => all[ui];

/** The texts in the language the app speaks now. */
export function useT(): Texts {
  return all[useApp((s) => s.ui)];
}
