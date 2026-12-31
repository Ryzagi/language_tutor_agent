import { Tabs } from 'expo-router/js-tabs';

import { TabBar } from '@/parts/tabs/TabBar';

/** The screen the group opens with. The router takes the first of the alphabet otherwise. */
export const unstable_settings = { anchor: 'today' };

export default function TabsLayout() {
  return (
    <Tabs backBehavior="initialRoute" screenOptions={{ headerShown: false }} tabBar={(props) => <TabBar {...props} />}>
      <Tabs.Screen name="today" />
      <Tabs.Screen name="plan" />
      <Tabs.Screen name="words" />
      <Tabs.Screen name="profile" />
    </Tabs>
  );
}
