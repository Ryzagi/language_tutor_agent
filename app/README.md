# The phone app

One app for iPhone and Android, written in TypeScript with React Native and Expo. It teaches with the same questions,
the same rules and the same progress as the bot: the server decides everything, over the interface in `src/coach/api`,
and the app only shows it. What the two say to each other is written down once, in `src/api/types.ts`.

    src/app       the screens; the path of a file is its address
    src/ui        the pieces the screens are built from
    src/state     who is signed in, and the last look at his day
    src/api       the shapes, and the requests by name
    src/i18n      every text, in Russian and in English
    src/theme.ts  colours, distances, sizes of text

## Working on it

Node 24, Xcode for iPhone, the Android SDK with Java 17 for Android. In a folder that a cloud drive keeps in step, such
as Documents under iCloud, keep the working copy elsewhere: the libraries are a hundred thousand small files.

    npm install
    npx expo run:ios            # builds the app and opens it in a simulator
    npx expo run:android
    npm run types && npm run lint && npm test

A development build looks for the server on the machine that runs the bundler, on port 8787. It is started in the
repository's folder, not in this one, with a local database: "The phone app's interface" in the main README has the
commands. For a phone in the same Wi-Fi add `--host 0.0.0.0` to the one that starts `coach.api.dev`.

## A version for the stores

A release takes the server's address when it is built, and the address stays out of this repository. With `APP_RELEASE=1`
the build is refused without one. `APP_BUILD` goes up by one with every upload, for both stores refuse a number they
have seen; `version` in `app.config.ts` is what people see, and what `COACH_APP_MIN_VERSION` of the server is compared
with.

    export APP_RELEASE=1 APP_BUILD=2 EXPO_PUBLIC_API_URL=https://app.example.com
    npx expo prebuild --clean     # writes ios/ and android/ anew from app.config.ts

Run both lines before every build, also when only the address is another: Gradle does not notice that, and would pack
the old one.

For Google Play, a bundle signed with the upload key. That key is made once and kept with the passwords, outside any
repository; Google signs what people get with a key of its own.

    keytool -genkeypair -v -keystore upload.keystore -alias upload -keyalg RSA -keysize 2048 -validity 10000
    cd android && ./gradlew :app:bundleRelease \
      -Pandroid.injected.signing.store.file=/path/to/upload.keystore \
      -Pandroid.injected.signing.store.password="$STORE_PASSWORD" \
      -Pandroid.injected.signing.key.alias=upload \
      -Pandroid.injected.signing.key.password="$STORE_PASSWORD"
    # app/build/outputs/bundle/release/app-release.aab

For the App Store, from the same terminal, with Xcode closed: one that is open already does not learn the address, and
the build is refused.

    cd ios && pod install && open Langcher.xcworkspace

There the team under "Signing & Capabilities", then Product, Archive, Distribute App.

What the stores ask for besides:

- **The privacy policy** and **the page for deleting an account** (Google) are one address, `/privacy` on the server.
  It exists once the server has `COACH_CONTACT`.
- **A way in for the reviewer.** The app needs no account, but the server must take new learners at that time:
  `COACH_APP_LIMIT` above the number of learners the app has (`deploy/server-setup.md`, section 10).
- **The forms on data** ask what `privacyManifests` in `app.config.ts` says: a random id, what is tapped and answered,
  both tied to the learner, neither used for tracking.
- **No name of a game** in the app's name, texts, keywords or pictures there: not League of Legends, Overwatch or Marvel
  Rivals, nor any of their heroes. They belong to others, and Riot Games forbids it in so many words. "Online games" is
  what they are called, and pictures of the screens are taken with a server that runs with `--hide-names`. In the app
  itself `src/parts/GamesNotice.tsx` says whose the names are, wherever the games can be chosen.
- **The app's number in the App Store** is known only once it is there. It goes into `src/app/trouble.tsx`, whose button
  then leads an iPhone with too old a version to the update, as it does on Android.

The font is Onest, under the SIL Open Font License (`assets/fonts/OFL.txt`).
