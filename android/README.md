# GRANDE Alpha for Android

The same engine as on the desktop, inside an Android app (Android 8 or later, arm64 phones and the x86_64 emulator).

- `page/` is the screen: one HTML file without network access.
- `src/main/kotlin/` is the shell: `MainActivity` shows the page, `EngineService` keeps a session running, `Engine` starts Python,
  `Shell` is what Python may ask of Android, `Vault` encrypts the sign-in.
- `../scripts` is the engine. The build packs it without its desktop parts; `../scripts/interfaces/phone.py` answers the page.

## Build

Needed: JDK 17 to 24 (Gradle 8.14.3 does not start with a later one), Python 3.13 as `python3.13`, the Android SDK (platform 36,
build tools, NDK 28.2.13676358), and for the first step curl, unzip, Rust with the targets `aarch64-linux-android` and
`x86_64-linux-android`, and `pip install maturin==1.17.1`.
So far it was built on Linux only; on Windows, use the Windows Subsystem for Linux.

    export ANDROID_HOME=/path/to/sdk ANDROID_NDK_HOME=/path/to/sdk/ndk/28.2.13676358
    ./prepare.sh                # once, and after a change of pydantic: some minutes
    ./gradlew assembleDebug     # build/outputs/apk/debug/grande-alpha-debug.apk

`prepare.sh` compiles pydantic-core, which PyPI does not offer for Android, from its checked source, and collects licence texts.
All other packages come from PyPI. The build checks the hashes in `requirements.txt` for arm64-v8a only: the x86_64 copies of the two
compiled packages, pydantic-core and rpds-py, are taken by version without a check. An app file contains both kinds; an arm64 phone
uses the checked one. The app's version is the one in `../scripts/_version.py`.
Gradle also runs `page/build.py`, which makes `page/dist/index.html`.

## Install for real money

Anyone with the unlocked phone and a USB cable can read the data of a debug build, the sign-in included, so give real money only to a
release build. Make your own signing key once, outside this folder:

    keytool -genkeypair -keystore ~/grande-release.jks -alias grande -keyalg RSA -keysize 4096 -validity 10000

Name it in `~/.gradle/gradle.properties`, or in environment variables with the prefix `ORG_GRADLE_PROJECT_`; without these four
properties the file stays unsigned:

    grandeKeystore=/path/to/grande-release.jks
    grandeKeystorePassword=...
    grandeKeyAlias=grande
    grandeKeyPassword=...

    ./gradlew assembleRelease
    adb install -r build/outputs/apk/release/grande-alpha-release.apk

An update ends the app. A live session goes on by itself afterwards, unless the update changes the trading rule: then it calls
you, and nothing manages your holdings until you approve again. Signing in to Robinhood
[needs a PC](../docs/USER_GUIDE.md#on-an-android-phone).

Keep the key: Android accepts an update only with the same one. An app signed with another key, such as a debug build, must be
uninstalled first, which deletes its sign-in, setup and records. Do that only while GRANDE holds nothing: a new installation does not
know what the old one bought and cannot trade that account until it is sold.

## Try it with play money

    adb install -r build/outputs/apk/debug/grande-alpha-debug.apk

Open **Practice** and press **Start**: made-up prices, play money. The row **Strategy** names the rule; tap it to choose another one.
**Limits** has a strategy of its own for real money. Rule files and the comparison with past prices are on the PC.

The browser demo, `page/dist/demo/index.html`, lists the same rules. Its page **Strategy** shows moments that the real rules
worked out when it was built. Everywhere else a stand-in moves the numbers; only the Python checks exercise what a rule calculates.
