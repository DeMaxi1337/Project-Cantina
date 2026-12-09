# Android 16 Compatibility Fixes (Stage 1)

Root causes preventing original `Shufflepuck Cantina v1.10` (`armeabi-v7a`, 2013) from installing and running on Android 14–16, and the exact minimal patches applied by `tools/patch_original_apk.py`:

1. **`DT_TEXTREL` in `lib/armeabi-v7a/libnative_subclass.so`**
   - The library contained a single `R_ARM_RELATIVE` text relocation at `0x6004` inside the NDK r8 `crtbegin_so.o` `__on_dlclose` stub (`0x5ff8..0x6008`), which Android 6+ (`targetSdk >= 23`) rejects at `dlopen`.
   - **Fix:** Rewrote `0x5ff8..0x6008` to 100% PIC (`ldr r0, [pc, #4]; add r0, pc, r0; b __cxa_finalize@plt; .word 0x000ac15c`), changed the `0x6004` `.rel.dyn` entry to `R_ARM_NONE`, and removed `DT_TEXTREL` from `.dynamic`.

2. **Low `targetSdkVersion` (`16`) in `AndroidManifest.xml`**
   - Android 14–16 blocks installation of APKs with `targetSdkVersion < 24`.
   - **Fix:** Patched `targetSdkVersion` to `27` (passes Android 16 install check while preserving `org.apache.http.legacy` on the bootclasspath required by the bundled Chartboost SDK).

3. **Implicit `bindService()` in `classes.dex`**
   - Android 5+ throws `IllegalArgumentException: Service Intent must be explicit` for:
     - `com.aghartastudio.googleplay.shufflepuck.gameservices.a.j()` (`com.google.android.gms.games.service.START`)
     - `com.aghartastudio.googleplay.shufflepuck.billing2.BillingService.onStartCommand()` (`com.android.vending.billing.MarketBillingService.BIND`)
   - **Fix:** Patched `gameservices.a.j()` to `return-void` and `BillingService.onStartCommand()` to `return START_NOT_STICKY (2)` while preserving DEX section layout, then recomputed SHA-1 and Adler32.

4. **APK Alignment & Signature**
   - Original APK used v1 JAR signing only.
   - **Fix:** Aligned with `zipalign -p 4` and signed with APK Signature Scheme v1/v2/v3 via `apksigner`.

5. **True Edge-to-Edge Widescreen & Minimize / RAM Keep-Alive (`--widescreen`)**
   - **`libnative_subclass.so` (`0xe514`):** Raised the 16:9 (`1.775f`) letterbox quad threshold in the engine to `4.0f`, eliminating black sidebars on 20:9 / 21:9 displays.
   - **`WidescreenComponentFactory` (`classes2.dex`):** Hooks `AppComponentFactory` + `ActivityLifecycleCallbacks` to enable `LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS` / `SHORT_EDGES`, `setDecorFitsSystemWindows(false)`, `IMMERSIVE_STICKY`, and automatic atomic `data.dat` ↔ `data.dat.bak` backup/recovery on pause/stop/start.
   - **`KeepAliveService` (`classes2.dex`):** Lightweight foreground service (`oom_adj=50`, `FGS`, `cached=false`) started while the game session is active so Android 16 / HyperOS does not evict the minimized game from RAM.
   - **`AndroidManifest.xml`:** Added `screenSize | smallestScreenSize | density` (`0x1c00`) to `android:configChanges`, enabled `android:largeHeap="true"`, and registered `.KeepAliveService`.
