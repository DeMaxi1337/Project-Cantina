# Project Cantina

Compatibility patcher and incremental modernization project for **Shufflepuck Cantina (v1.10)** on modern Android (Android 14–16).

## Preview
![Shufflepuck Cantina Lobby Widescreen](docs/images/preview-1.jpg)
![Shufflepuck Cantina Gameplay Widescreen](docs/images/preview-2.jpg)

> **Note:** This repository does **not** include copyrighted game assets (`Data.jet`, original APK, or `.so` binaries). Supply your own legally obtained original APK.

## Structure
- `tools/patch_original_apk.py` — Stage 1 compatibility patcher for the original `armeabi-v7a` APK on Android 14–16.
- `docs/ANDROID16_FIXES.md` — Technical breakdown of the 4 binary/manifest fixes.

## Stage 1: Running Original APK on Android 16

```powershell
py -3 tools/patch_original_apk.py `
  --input original/com.aghartastudio.googleplay.shufflepuck.apk `
  --output output/ShufflePuck-Original-A16-signed.apk `
  --keystore build/debug.keystore
```

Install on a connected device:
```powershell
adb install -r output/ShufflePuck-Original-A16-signed.apk
```

## Roadmap
- **Stage 1 (Done):** Run original `armeabi-v7a` APK cleanly on Android 16 with zero changes to gameplay, UI, or assets.
- **Stage 2 (Next):** Incrementally rewrite isolated modules in Rust, verified 1-to-1 against the original game.

## Disclaimer

Project Cantina is an unofficial, non-commercial fan remake. It is not affiliated with, endorsed by, or sponsored by Agharta Studio. The original game **Shufflepuck Cantina** and its assets are the property of their respective copyright holders. We do not distribute original game code or assets.
