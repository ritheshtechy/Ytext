# YText for Android

The YText page (`ytext/static/`) packed as an Android app with [Capacitor](https://capacitorjs.com).

**How it works**
- **Transcripts are taken on the phone** (`ytext/static/yt.js`), over the user's own connection. YouTube sees a
  normal viewer, so the blocks that cloud servers get don't apply and no proxy is needed.
- **Share to YText:** in the YouTube app tap *Share → YText*; YouTube links can also be opened with YText.
- **AI mode and translation** go to your YText server (see "Put YText online" in the main README). The Claude key
  stays on the server and is never inside the app. Users enter the server address, and the access code if
  you set one, under **Settings**. You can also build the address in (below).
- **PDFs** are saved in the phone's **Download/YText** folder (Open and Share buttons appear). Android 10+ needs
  no permission; Android 8–9 ask once for storage permission.
- Reading, notes and the library work offline.

## Build
Needs Node.js 24+, JDK 21 and the Android SDK (Android Studio installs it; set `ANDROID_HOME`).

```bash
cd app
npm ci
npm run apk          # -> android/app/build/outputs/apk/debug/app-debug.apk
```

Build your server address in, so users don't have to type it:
```bash
YTEXT_SERVER=https://your-ytext.onrender.com npm run apk
```

Install on a phone connected by USB (with USB debugging on): `adb install -r android/app/build/outputs/apk/debug/app-debug.apk`,
or copy the APK to the phone and open it (allow "Install unknown apps" for your file manager).

## Release for Google Play
1. Create an upload key once (keep it and its passwords safe; you need them for every update):
   `keytool -genkeypair -keystore ytext-upload.keystore -alias ytext -keyalg RSA -keysize 2048 -validity 10000`
2. Create `app/android/keystore.properties` (it is ignored by git):
   ```
   storeFile=/full/path/to/ytext-upload.keystore
   storePassword=…
   keyAlias=ytext
   keyPassword=…
   ```
3. `YTEXT_SERVER=https://your-ytext.onrender.com npm run release` builds
   `android/app/build/outputs/bundle/release/app-release.aab`, the file you upload in the Google Play Console
   (one-time $25 developer registration). Raise `versionCode` / `versionName` in `android/app/build.gradle` for
   each update.

## Tests
`npm test` runs the on-phone transcript fetcher against a fake YouTube (also part of `python -m pytest tests`).
