import { Stack } from 'expo-router';

import { color } from '@/theme';

/** The screen the group opens with. The router takes the first of the alphabet otherwise. */
export const unstable_settings = { anchor: 'language' };

export default function StartLayout() {
  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: color.paper } }}>
      <Stack.Screen name="language" />
      <Stack.Screen name="interests" />
      <Stack.Screen name="level" />
      <Stack.Screen name="test" options={{ gestureEnabled: false }} />
    </Stack>
  );
}
