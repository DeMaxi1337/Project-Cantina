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


def patch_so_widescreen(data: bytearray) -> bytearray:
    """Raise the 1.775 (16:9) letterbox-bar threshold at 0xe514 to 4.0 so ultra-wide screens render full width."""
    off = 0xE514
    orig = struct.pack("<I", 0x3FE33333)  # 1.775f
    assert bytes(data[off:off + 4]) == orig, f"Unexpected float at 0x{off:x}: {data[off:off + 4].hex()}"
    data[off:off + 4] = struct.pack("<I", 0x40800000)  # 4.0f
    return data


def _axml_append_utf16_strings(sp_chunk: bytearray, new_strings: list[str]) -> tuple[bytearray, int]:
    """Append UTF-16LE strings to an AXML StringPool chunk without shifting existing indices."""
    ctype, chdr, csize, scount, stcount, flags, str_start, style_start = struct.unpack_from("<HHIIIIII", sp_chunk, 0)
    assert ctype == 0x0001 and (flags & 0x100) == 0 and style_start == 0, "Expected UTF-16LE StringPool without styles"

    old_offsets = list(struct.unpack_from(f"<{scount}I", sp_chunk, chdr))
    old_str_data = bytearray(sp_chunk[str_start:csize])
    # Strip trailing 4-byte alignment padding if needed; we'll re-pad at the end
    new_offsets = list(old_offsets)
    for s in new_strings:
        new_offsets.append(len(old_str_data))
        u16 = s.encode("utf-16le")
        old_str_data.extend(struct.pack("<H", len(s)))
        old_str_data.extend(u16)
        old_str_data.extend(b"\x00\x00")
    while len(old_str_data) % 4 != 0:
        old_str_data.append(0)

    new_scount = scount + len(new_strings)
    new_str_start = chdr + new_scount * 4
    new_csize = new_str_start + len(old_str_data)
    out = bytearray(new_csize)
    struct.pack_into("<HHIIIIII", out, 0, ctype, chdr, new_csize, new_scount, stcount, flags, new_str_start, 0)
    struct.pack_into(f"<{new_scount}I", out, chdr, *new_offsets)
    out[new_str_start:] = old_str_data
    return out, scount


def _axml_add_app_component_factory_and_service(axml: bytearray, factory_class: str, service_class: str) -> bytearray:
    """Insert android:appComponentFactory into <application> and add <service android:name=service_class />."""
    chunks = []
    pos = 8
    while pos + 8 <= len(axml):
        ctype, chdr, csize = struct.unpack_from("<HHI", axml, pos)
        chunks.append((ctype, bytearray(axml[pos:pos + csize])))
        pos += csize

    sp_idx = next(i for i, (t, _) in enumerate(chunks) if t == 0x0001)
    rm_idx = next(i for i, (t, _) in enumerate(chunks) if t == 0x0180)

    sp_chunk, base_str_idx = _axml_append_utf16_strings(
        chunks[sp_idx][1], ["appComponentFactory", factory_class, service_class]
    )
    chunks[sp_idx] = (0x0001, sp_chunk)
    attr_name_idx = base_str_idx
    attr_val_idx = base_str_idx + 1
    svc_val_idx = base_str_idx + 2

    # Extend RES_XML_RESOURCE_MAP_TYPE so resIds[attr_name_idx] = 0x0101057a (android:appComponentFactory)
    rm_type, rm_hdr, rm_size = struct.unpack_from("<HHI", chunks[rm_idx][1], 0)
    old_rcount = (rm_size - rm_hdr) // 4
    res_ids = list(struct.unpack_from(f"<{old_rcount}I", chunks[rm_idx][1], rm_hdr))
    while len(res_ids) <= attr_name_idx:
        res_ids.append(0)
    res_ids[attr_name_idx] = 0x0101057A
    new_rm_size = rm_hdr + len(res_ids) * 4
    new_rm = bytearray(new_rm_size)
    struct.pack_into("<HHI", new_rm, 0, rm_type, rm_hdr, new_rm_size)
    struct.pack_into(f"<{len(res_ids)}I", new_rm, rm_hdr, *res_ids)
    chunks[rm_idx] = (0x0180, new_rm)

    # Find <application> (contains android:allowBackup 0x01010280) and append android:appComponentFactory
    allow_backup_idx = res_ids.index(0x01010280) if 0x01010280 in res_ids else -1
    name_attr_idx = res_ids.index(0x01010003) if 0x01010003 in res_ids else -1
    app_chunk_idx = None
    android_ns_idx = None
    for i, (t, buf) in enumerate(chunks):
        if t == 0x0102:
            attr_count = struct.unpack_from("<H", buf, 28)[0]
            for a in range(attr_count):
                ns, nidx, _, _, _, _, _ = struct.unpack_from("<IIIHBBi", buf, 36 + a * 20)
                if nidx == allow_backup_idx:
                    android_ns_idx = ns
                    new_attr = struct.pack("<IIIHBBi", android_ns_idx, attr_name_idx, attr_val_idx, 8, 0, 0x03, attr_val_idx)
                    buf.extend(new_attr)
                    struct.pack_into("<I", buf, 4, len(buf))
                    struct.pack_into("<H", buf, 28, attr_count + 1)
                    chunks[i] = (t, buf)
                    app_chunk_idx = i
                    break
        if app_chunk_idx is not None:
            break
    if app_chunk_idx is None:
        raise RuntimeError("Could not find <application> element in AXML")

    # Clone an existing <service android:name="..." /> START_ELEMENT + END_ELEMENT template
    svc_start_tmpl = None
    svc_end_tmpl = None
    for i in range(app_chunk_idx + 1, len(chunks) - 1):
        t, buf = chunks[i]
        if t == 0x0102:
            attr_count = struct.unpack_from("<H", buf, 28)[0]
            if attr_count == 1:
                _, nidx, _, _, _, _, _ = struct.unpack_from("<IIIHBBi", buf, 36)
                nt, nbuf = chunks[i + 1]
                if nidx == name_attr_idx and nt == 0x0103:
                    # Check if this element is <service> (tag name == "service" in StringPool)
                    elem_name_idx = struct.unpack_from("<I", buf, 20)[0]
                    # Read UTF-16LE string at elem_name_idx
                    sp = chunks[sp_idx][1]
                    str_start = struct.unpack_from("<I", sp, 20)[0]
                    off = struct.unpack_from("<I", sp, 28 + elem_name_idx * 4)[0]
                    slen = struct.unpack_from("<H", sp, str_start + off)[0]
                    tag = sp[str_start + off + 2:str_start + off + 2 + slen * 2].decode("utf-16le", errors="ignore")
                    if tag == "service":
                        svc_start_tmpl = bytearray(buf)
                        svc_end_tmpl = bytearray(nbuf)
                        break

    if svc_start_tmpl is not None and svc_end_tmpl is not None:
        # Update android:name attribute value to svc_val_idx
        struct.pack_into("<i", svc_start_tmpl, 36 + 8, svc_val_idx)
        struct.pack_into("<i", svc_start_tmpl, 36 + 16, svc_val_idx)
        chunks.insert(app_chunk_idx + 1, (0x0102, svc_start_tmpl))
        chunks.insert(app_chunk_idx + 2, (0x0103, svc_end_tmpl))
        print(f"[manifest] Added <service android:name=\"{service_class}\" />")

    total_size = 8 + sum(len(b) for _, b in chunks)
    out = bytearray(struct.pack("<HHI", 0x0003, 8, total_size))
    for _, b in chunks:
        out.extend(b)
    return out


def patch_axml(
    axml: bytearray,
    new_target_sdk: int,
    debuggable: bool = False,
    widescreen: bool = False,
) -> bytearray:
    if widescreen:
        axml = _axml_add_app_component_factory_and_service(
            axml,
            "com.aghartastudio.googleplay.shufflepuck.WidescreenComponentFactory",
            "com.aghartastudio.googleplay.shufflepuck.KeepAliveService",
        )

    pos = 8
    target_attr_idx = None
    min_attr_idx = None
    debug_attr_idx = None
    large_heap_attr_idx = None
    cfg_attr_idx = None
    patched_sdk = False
    while pos + 8 <= len(axml):
        ctype, chdr, csize = struct.unpack_from("<HHI", axml, pos)
        if ctype == 0x0180:
            count = (csize - chdr) // 4
            for i in range(count):
                rid = struct.unpack_from("<I", axml, pos + chdr + i * 4)[0]
                if rid == 0x01010270:  # android:targetSdkVersion
                    target_attr_idx = i
                elif rid == 0x0101020C:  # android:minSdkVersion
                    min_attr_idx = i
                elif rid == 0x0101000F:  # android:debuggable
                    debug_attr_idx = i
                elif rid == 0x010102BA:  # android:largeHeap
                    large_heap_attr_idx = i
                elif rid == 0x0101001F:  # android:configChanges
                    cfg_attr_idx = i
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
                elif widescreen and min_attr_idx is not None and name_idx == min_attr_idx and val_type == 0x10:
                    struct.pack_into("<i", axml, aoff + 16, 21)
                    print(f"[manifest] minSdkVersion: {val_data} -> 21")
                elif debuggable and debug_attr_idx is not None and name_idx == debug_attr_idx and val_type == 0x12:
                    struct.pack_into("<i", axml, aoff + 16, -1)
                    print("[manifest] android:debuggable -> true")
                elif widescreen and large_heap_attr_idx is not None and name_idx == large_heap_attr_idx and val_type == 0x12:
                    struct.pack_into("<i", axml, aoff + 16, -1)
                    print("[manifest] android:largeHeap -> true")
                elif cfg_attr_idx is not None and name_idx == cfg_attr_idx and val_type == 0x11:
                    # Add screenSize (0x400) | smallestScreenSize (0x800) | density (0x1000) to prevent Activity restart
                    new_cfg = val_data | 0x1C00
                    if new_cfg != val_data:
                        struct.pack_into("<i", axml, aoff + 16, new_cfg)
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


def compile_widescreen_dex(tmp_dir: Path, build_tools: Path) -> bytes:
    android_dir = Path(__file__).resolve().parent / "android"
    java_srcs = [str(p) for p in sorted(android_dir.glob("*.java"))]
    android_jar = build_tools.parent.parent / "platforms" / "android-34" / "android.jar"
    if not android_jar.exists():
        raise FileNotFoundError(f"Missing android.jar at {android_jar}")
    cls_dir = tmp_dir / "ws_classes"
    dex_dir = tmp_dir / "ws_dex"
    cls_dir.mkdir(parents=True, exist_ok=True)
    dex_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "javac", "--release", "8", "-cp", str(android_jar), "-d", str(cls_dir), *java_srcs
    ], check=True)
    class_files = [str(p) for p in cls_dir.rglob("*.class")]
    d8 = build_tools / ("d8.bat" if os.name == "nt" else "d8")
    subprocess.run([
        str(d8), "--min-api", "28", "--output", str(dex_dir), *class_files
    ], check=True)
    return (dex_dir / "classes.dex").read_bytes()


def main():
    parser = argparse.ArgumentParser(description="Patch Shufflepuck Cantina v1.10 APK for Android 14-16.")
    parser.add_argument("--input", required=True, type=Path, help="Path to original APK")
    parser.add_argument("--output", required=True, type=Path, help="Path to output signed APK")
    parser.add_argument("--keystore", required=True, type=Path, help="Path to JKS/PKCS12 keystore")
    parser.add_argument("--ks-pass", default="pass:android", help="Keystore password (apksigner format)")
    parser.add_argument("--key-pass", default="pass:android", help="Key password (apksigner format)")
    parser.add_argument("--build-tools", type=Path, default=Path(os.environ.get("ANDROID_BUILD_TOOLS", r"C:\Android\Sdk\build-tools\34.0.0")))
    parser.add_argument("--debuggable", action="store_true", help="Enable android:debuggable=true for adb run-as save backup")
    parser.add_argument("--widescreen", action="store_true", help="Enable edge-to-edge widescreen & cutout support (classes2.dex)")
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
                    if args.widescreen:
                        raw = patch_so_widescreen(raw)
                        print("[elf] Raised letterbox aspect cap 1.775 -> 4.0 at 0xe514")
                elif item.filename == "AndroidManifest.xml":
                    raw = patch_axml(raw, 27, debuggable=args.debuggable, widescreen=args.widescreen)
                elif item.filename == "classes.dex":
                    raw = patch_dex_legacy_services(raw)

                zi = zipfile.ZipInfo(item.filename)
                zi.date_time = item.date_time
                if item.filename.endswith((".jet", ".so", ".arsc")) or item.compress_type == zipfile.ZIP_STORED:
                    zi.compress_type = zipfile.ZIP_STORED
                else:
                    zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, raw)

            if args.widescreen:
                classes2 = compile_widescreen_dex(tmp_dir, args.build_tools)
                zout.writestr("classes2.dex", classes2, compress_type=zipfile.ZIP_DEFLATED)
                print(f"[widescreen] Added classes2.dex ({len(classes2)} bytes)")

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
