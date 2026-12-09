#!/usr/bin/env python3
"""
Minimal compatibility patcher for Shufflepuck Cantina (v1.10, armeabi-v7a) on Android 14-16.

Applies 4 surgical binary fixes without modifying game assets, UI, or gameplay:
  1. libnative_subclass.so: replaces the single NDK r8 __on_dlclose TEXTREL at 0x5ff8..0x6008
     with 100% PIC instructions, sets the 0x6004 relocation to R_ARM_NONE, and removes DT_TEXTREL.
  2. AndroidManifest.xml: bumps targetSdkVersion 16 -> 27 (passes Android 14-16 >=24 check
     while keeping org.apache.http.legacy on the bootclasspath for Chartboost).
  3. classes.dex: skips two legacy implicit bindService() calls forbidden on Android 5+
     (Google Play Games gameservices.a.j and BillingService.onStartCommand) and updates SHA-1/Adler32.
  4. Repackages with zipalign -p 4 and signs with APK Signature Scheme v1/v2/v3.
"""

import argparse
import hashlib
import os
import struct
import subprocess
import tempfile
import zipfile
import zlib
from pathlib import Path


def patch_so_remove_textrel(data: bytearray) -> bytearray:
    assert data[:4] == b"\x7fELF" and data[4] == 1 and data[5] == 1, "Expected ELF32 LE"

    orig_stub = struct.pack("<IIII", 0xE28F0004, 0xE5900000, 0xEAFFFE79, 0x000B2160)
    assert bytes(data[0x5FF8:0x6008]) == orig_stub, (
        f"Unexpected bytes at 0x5ff8: {data[0x5FF8:0x6008].hex()}"
    )
    # PIC replacement: ldr r0, [pc, #4]; add r0, pc, r0; b __cxa_finalize@plt; .word 0x000ac15c
    data[0x5FF8:0x6008] = struct.pack("<IIII", 0xE59F0004, 0xE08F0000, 0xEAFFFE79, 0x000AC15C)

    e_shoff = struct.unpack_from("<I", data, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 46)
    shstr_off = struct.unpack_from("<I", data, e_shoff + e_shstrndx * e_shentsize + 16)[0]

    rel_dyn = None
    dynamic = None
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh_name, _, _, _, sh_offset, sh_size = struct.unpack_from("<IIIIII", data, off)
        end = data.index(0, shstr_off + sh_name)
        name = data[shstr_off + sh_name:end].decode("ascii", errors="ignore")
        if name == ".rel.dyn":
            rel_dyn = (sh_offset, sh_size)
        elif name == ".dynamic":
            dynamic = (sh_offset, sh_size)

    assert rel_dyn and dynamic, "Missing .rel.dyn or .dynamic"

    rel_off, rel_size = rel_dyn
    patched_rel = 0
    for pos in range(rel_off, rel_off + rel_size, 8):
        r_offset, _ = struct.unpack_from("<II", data, pos)
        if r_offset == 0x6004:
            struct.pack_into("<II", data, pos, 0, 0)  # R_ARM_NONE
            patched_rel += 1
    assert patched_rel == 1, f"Expected 1 reloc at 0x6004, found {patched_rel}"

    dyn_off, dyn_size = dynamic
    entries = []
    removed_textrel = 0
    for pos in range(dyn_off, dyn_off + dyn_size, 8):
        d_tag, d_val = struct.unpack_from("<II", data, pos)
        if d_tag == 0x16:  # DT_TEXTREL
            removed_textrel += 1
            continue
        if d_tag == 0x1E:  # DT_FLAGS
            d_val &= ~0x4  # DF_TEXTREL
        entries.append((d_tag, d_val))
        if d_tag == 0:
            break
    assert removed_textrel == 1, f"Expected 1 DT_TEXTREL, found {removed_textrel}"
    while len(entries) * 8 < dyn_size:
        entries.append((0, 0))
    for idx, (d_tag, d_val) in enumerate(entries):
        struct.pack_into("<II", data, dyn_off + idx * 8, d_tag, d_val)

    return data


def patch_axml(axml: bytearray, new_target_sdk: int, debuggable: bool = False) -> bytearray:
    pos = 8
    target_attr_idx = None
    debug_attr_idx = None
    patched_sdk = False
    while pos + 8 <= len(axml):
        ctype, chdr, csize = struct.unpack_from("<HHI", axml, pos)
        if ctype == 0x0180:
            count = (csize - chdr) // 4
            for i in range(count):
                rid = struct.unpack_from("<I", axml, pos + chdr + i * 4)[0]
                if rid == 0x01010270:  # android:targetSdkVersion
                    target_attr_idx = i
                elif rid == 0x0101000F:  # android:debuggable
                    debug_attr_idx = i
        elif ctype == 0x0102:
            attr_count = struct.unpack_from("<H", axml, pos + 28)[0]
            attr_start = pos + 36
            for a in range(attr_count):
                aoff = attr_start + a * 20
                _, name_idx, _, _, _, val_type, val_data = struct.unpack_from("<IIIHBBi", axml, aoff)
                if target_attr_idx is not None and name_idx == target_attr_idx and val_type == 0x10:
                    struct.pack_into("<i", axml, aoff + 16, new_target_sdk)
                    print(f"[manifest] targetSdkVersion: {val_data} -> {new_target_sdk}")
                    patched_sdk = True
                elif debuggable and debug_attr_idx is not None and name_idx == debug_attr_idx and val_type == 0x12:
                    struct.pack_into("<i", axml, aoff + 16, -1)
                    print("[manifest] android:debuggable -> true")
        pos += csize
    if not patched_sdk:
        raise RuntimeError("Could not find targetSdkVersion in AXML")
    return axml


def patch_axml_target_sdk(axml: bytearray, new_target_sdk: int) -> bytearray:
    return patch_axml(axml, new_target_sdk, debuggable=False)


def patch_dex_legacy_services(dex: bytearray) -> bytearray:
    # 1. gameservices.a.j()V -> return-void + nops
    code_off = 0x60740
    insns_size = struct.unpack_from("<I", dex, code_off + 12)[0]
    struct.pack_into("<H", dex, code_off + 16, 0x000E)
    for i in range(1, insns_size):
        struct.pack_into("<H", dex, code_off + 16 + i * 2, 0x0000)

    # 2. BillingService.onStartCommand() -> return START_NOT_STICKY (2) + nops
    b_off = 0x5D788
    b_size = struct.unpack_from("<I", dex, b_off + 12)[0]
    struct.pack_into("<HH", dex, b_off + 16, 0x2012, 0x000F)
    for i in range(2, b_size):
        struct.pack_into("<H", dex, b_off + 16 + i * 2, 0x0000)

    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    adler = zlib.adler32(dex[12:]) & 0xFFFFFFFF
    struct.pack_into("<I", dex, 8, adler)
    print(f"[dex] Patched legacy implicit bindService calls (adler32=0x{adler:08x})")
    return dex


def main():
    parser = argparse.ArgumentParser(description="Patch Shufflepuck Cantina v1.10 APK for Android 14-16.")
    parser.add_argument("--input", required=True, type=Path, help="Path to original APK")
    parser.add_argument("--output", required=True, type=Path, help="Path to output signed APK")
    parser.add_argument("--keystore", required=True, type=Path, help="Path to JKS/PKCS12 keystore")
    parser.add_argument("--ks-pass", default="pass:android", help="Keystore password (apksigner format)")
    parser.add_argument("--key-pass", default="pass:android", help="Key password (apksigner format)")
    parser.add_argument("--build-tools", type=Path, default=Path(os.environ.get("ANDROID_BUILD_TOOLS", r"C:\Android\Sdk\build-tools\34.0.0")))
    parser.add_argument("--debuggable", action="store_true", help="Enable android:debuggable=true for adb run-as save backup")
    args = parser.parse_args()

    zipalign = args.build_tools / ("zipalign.exe" if os.name == "nt" else "zipalign")
    apksigner = args.build_tools / ("apksigner.bat" if os.name == "nt" else "apksigner")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        unaligned = tmp_dir / "unaligned.apk"
        aligned = tmp_dir / "aligned.apk"

        with zipfile.ZipFile(args.input, "r") as zin, zipfile.ZipFile(unaligned, "w") as zout:
            for item in zin.infolist():
                if item.filename.startswith("META-INF/"):
                    continue
                raw = bytearray(zin.read(item.filename))
                if item.filename == "lib/armeabi-v7a/libnative_subclass.so":
                    raw = patch_so_remove_textrel(raw)
                    print("[elf] Removed TEXTREL at 0x6004 (PIC __on_dlclose)")
                elif item.filename == "AndroidManifest.xml":
                    raw = patch_axml(raw, 27, debuggable=args.debuggable)
                elif item.filename == "classes.dex":
                    raw = patch_dex_legacy_services(raw)

                zi = zipfile.ZipInfo(item.filename)
                zi.date_time = item.date_time
                if item.filename.endswith((".jet", ".so", ".arsc")) or item.compress_type == zipfile.ZIP_STORED:
                    zi.compress_type = zipfile.ZIP_STORED
                else:
                    zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, raw)

        subprocess.run([str(zipalign), "-f", "-p", "4", str(unaligned), str(aligned)], check=True)
        subprocess.run([
            str(apksigner), "sign",
            "--ks", str(args.keystore),
            "--ks-pass", args.ks_pass,
            "--key-pass", args.key_pass,
            "--v1-signing-enabled", "true",
            "--v2-signing-enabled", "true",
            "--v3-signing-enabled", "true",
            "--out", str(args.output),
            str(aligned),
        ], check=True)

    print(f"SUCCESS: {args.output}")


if __name__ == "__main__":
    main()
