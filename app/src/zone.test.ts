import { getCalendars } from 'expo-localization';

import { phoneZone } from './zone';

const set = (timeZone: string | null) => jest.mocked(getCalendars).mockReturnValue([{ timeZone }] as unknown as ReturnType<typeof getCalendars>);

it('names the zone of a phone, one set to a shift by hand too', () => {
  const names = ['Europe/Moscow', 'GMT+03:00', 'GMT-11:00', 'GMT+0530', 'UTC+00:00', 'UTC', null].map((zone) => {
    set(zone);
    return phoneZone();
  });
  expect(names).toEqual(['Europe/Moscow', 'Etc/GMT-3', 'Etc/GMT+11', null, 'Etc/GMT', 'UTC', null]);
});
