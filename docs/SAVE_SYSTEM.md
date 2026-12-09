# Save System Specification (`data.dat`)

## 1. Original Storage Location
From `NativeBackupAgent.onCreate()` in `classes.dex`:
- Path: `getFilesDir()/data.dat` (`/data/data/com.aghartastudio.googleplay.shufflepuck/files/data.dat`)
- Uses app-private internal storage (safe on Android 14–16, no `WRITE_EXTERNAL_STORAGE` required).

## 2. Reliability & Integrity (`crates/cantina-save`)
To prevent progress loss on app minimize, OOM kill, battery drain, or crash:
- **Atomic write:** Write to `data.dat.tmp` → flush → copy current valid `data.dat` to `data.dat.bak` → rename `data.dat.tmp` to `data.dat`.
- **Integrity envelope (`CSAV`):** `magic (4B "CSAV") | version (u16) | flags (u16) | crc32 (u32) | payload_len (u32) | payload`.
- **Fallback on corruption:** If `data.dat` is empty or fails CRC32 verification, `SaveStore::load_with_fallback` automatically recovers from `data.dat.bak` instead of crashing or silently wiping progress.
- **Legacy compatibility:** Unwrapped raw `data.dat` files from the original 2013 APK are read transparently as `SaveSource::LegacyRaw`.

## 3. Save Triggers
- `onPause()` / `onStop()` (minimize / backgrounding)
- Match completion, reward/Credz grant, shop purchase, floor unlock

## 4. Manual Backup / Export / Import
Use `tools/save_backup.py` before testing new patches or migrating between devices/emulators:
```powershell
py -3 tools/save_backup.py export --out backups/data.dat
py -3 tools/save_backup.py import --in backups/data.dat
```
