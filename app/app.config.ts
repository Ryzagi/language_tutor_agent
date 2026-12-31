import type { ExpoConfig } from 'expo/config';

const INK = '#17181d';
const SUN = '#ffcf38';

// Where the server is. Left out for work on this machine, where the app finds the dev server by itself
// (src/api/client.ts). A build for a store must name it: the address is not kept in this repository, which is public.
// Xcode tells which kind of build it makes, so a release is refused there too when it was opened without the address.
const server = process.env.EXPO_PUBLIC_API_URL;
if (process.env.APP_RELEASE === '1' ? !server?.startsWith('https://') : process.env.CONFIGURATION === 'Release' && !server) {
  throw new Error('EXPO_PUBLIC_API_URL must be the https address of the server for a release build');
}

// Rights that libraries ask for and the app has no use for: the microphone, files, fingerprints and numbers on the icon,
// for which every maker of launchers has a right of its own.
const unused = [
  ...['RECORD_AUDIO', 'SYSTEM_ALERT_WINDOW', 'READ_EXTERNAL_STORAGE', 'WRITE_EXTERNAL_STORAGE', 'USE_BIOMETRIC', 'USE_FINGERPRINT', 'READ_APP_BADGE'].map((right) => `android.permission.${right}`),
  'com.sec.android.provider.badge.permission.READ',
  'com.sec.android.provider.badge.permission.WRITE',
  'com.htc.launcher.permission.READ_SETTINGS',
  'com.htc.launcher.permission.UPDATE_SHORTCUT',
  'com.sonyericsson.home.permission.BROADCAST_BADGE',
  'com.sonymobile.home.permission.PROVIDER_INSERT_BADGE',
  'com.anddoes.launcher.permission.UPDATE_COUNT',
  'com.majeur.launcher.permission.UPDATE_BADGE',
  'com.huawei.android.launcher.permission.CHANGE_BADGE',
  'com.huawei.android.launcher.permission.READ_SETTINGS',
  'com.huawei.android.launcher.permission.WRITE_SETTINGS',
  'com.oppo.launcher.permission.READ_SETTINGS',
  'com.oppo.launcher.permission.WRITE_SETTINGS',
  'me.everything.badger.permission.BADGE_COUNT_READ',
  'me.everything.badger.permission.BADGE_COUNT_WRITE',
];

/** Goes up by one with each upload: both stores refuse a number they have seen. */
const build = process.env.APP_BUILD ?? '1';

/** What the server keeps of him, as Apple wants it told in the app. Both stores ask for the same in their forms. */
const collected = ['UserID', 'ProductInteraction', 'OtherUsageData'].map((what) => ({
  NSPrivacyCollectedDataType: `NSPrivacyCollectedDataType${what}`,
  NSPrivacyCollectedDataTypeLinked: true,
  NSPrivacyCollectedDataTypeTracking: false,
  NSPrivacyCollectedDataTypePurposes: ['AppFunctionality', 'Analytics'].map((why) => `NSPrivacyCollectedDataTypePurpose${why}`),
}));

const font = (weight: number, name: string) => ({ path: `./assets/fonts/Onest-${name}.ttf`, weight });

const config: ExpoConfig = {
  name: 'Langcher',
  slug: 'langcher',
  scheme: 'langcher',
  version: '0.1.0',
  orientation: 'portrait',
  userInterfaceStyle: 'light',
  icon: './assets/icon.png',
  ios: {
    // Not taken in any store yet. It can be changed until the first upload and never after it.
    bundleIdentifier: 'com.langcher.app',
    buildNumber: build,
    supportsTablet: false,
    privacyManifests: { NSPrivacyTracking: false, NSPrivacyCollectedDataTypes: collected },
    infoPlist: { ITSAppUsesNonExemptEncryption: false, CFBundleAllowMixedLocalizations: true },
  },
  android: {
    package: 'com.langcher.app',
    versionCode: Number(build),
    adaptiveIcon: {
      backgroundColor: INK,
      foregroundImage: './assets/icon-front.png',
      monochromeImage: './assets/icon-mono.png',
    },
    permissions: ['android.permission.POST_NOTIFICATIONS'],
    blockedPermissions: unused,
  },
  plugins: [
    // Without its page that lists every screen by the name of its file.
    ['expo-router', { sitemap: false }],
    [
      'expo-font',
      {
        ios: { fonts: ['Medium', 'SemiBold', 'Bold', 'ExtraBold'].map((name) => `./assets/fonts/Onest-${name}.ttf`) },
        android: {
          fonts: [
            {
              fontFamily: 'Onest',
              fontDefinitions: [font(500, 'Medium'), font(600, 'SemiBold'), font(700, 'Bold'), font(800, 'ExtraBold')],
            },
          ],
        },
      },
    ],
    ['expo-splash-screen', { backgroundColor: SUN, image: './assets/splash.png', imageWidth: 120 }],
    // It only plays: no microphone, and nothing goes on playing once the app is left.
    ['expo-audio', { microphonePermission: false, recordAudioAndroid: false, enableBackgroundPlayback: false }],
    // Reminders are made on the phone itself, so no right to receive pushes is asked for.
    ['expo-notifications', { enableRemoteNotifications: false, icon: './assets/bell.png', color: INK }],
    ['expo-secure-store', { faceIDPermission: false }],
    ['expo-localization', { supportedLocales: ['ru', 'en'] }],
  ],
  experiments: { typedRoutes: true, reactCompiler: true },
};

export default config;
