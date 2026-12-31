import { getCalendars } from 'expo-localization';

/**
 * The phone's time zone by the name the server knows it by. A phone set by hand to a shift alone says "GMT+03:00",
 * which is no name; such a shift of whole hours has one ("Etc/GMT-3", with the sign the other way round).
 */
export function phoneZone(): string | null {
  const zone = getCalendars()[0]?.timeZone ?? null;
  const shift = /^(?:GMT|UTC)([+-])(\d{1,2})(?::?(\d{2}))?$/.exec(zone ?? '');
  if (!shift) return zone;
  const [, sign, hours, minutes] = shift;
  if (Number(minutes ?? 0)) return null;
  return Number(hours) ? `Etc/GMT${sign === '+' ? '-' : '+'}${Number(hours)}` : 'Etc/GMT';
}
