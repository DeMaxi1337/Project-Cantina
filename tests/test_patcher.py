import hashlib
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import patch_original_apk as patcher


class PatcherTests(unittest.TestCase):
    def test_patch_dex_recomputes_sha1_and_adler32(self):
        dex = bytearray(0x61000)
        dex[0:8] = b"dex\n035\x00"
        # Minimal code_item headers at expected offsets
        struct.pack_into("<I", dex, 0x60740 + 12, 54)
        struct.pack_into("<I", dex, 0x5D788 + 12, 6)

        patched = patcher.patch_dex_legacy_services(dex)

        # gameservices.a.j() -> return-void (0x000e) + nops
        self.assertEqual(struct.unpack_from("<H", patched, 0x60740 + 16)[0], 0x000E)
        self.assertEqual(struct.unpack_from("<H", patched, 0x60740 + 18)[0], 0x0000)
        # BillingService.onStartCommand() -> const/4 v0, 2; return v0
        self.assertEqual(struct.unpack_from("<HH", patched, 0x5D788 + 16), (0x2012, 0x000F))
        # Valid SHA-1 and Adler32
        self.assertEqual(patched[12:32], hashlib.sha1(patched[32:]).digest())
        self.assertEqual(
            struct.unpack_from("<I", patched, 8)[0],
            zlib.adler32(patched[12:]) & 0xFFFFFFFF,
        )

    def test_patch_axml_target_sdk_and_debuggable(self):
        # Minimal synthetic AXML with targetSdkVersion (0x01010270) and debuggable (0x0101000f)
        res_map = struct.pack("<HHIII", 0x0180, 8, 16, 0x01010270, 0x0101000F)
        attr_sdk = struct.pack("<IIIHBBi", 0, 0, 0, 8, 0, 0x10, 16)
        attr_dbg = struct.pack("<IIIHBBi", 0, 1, 0, 8, 0, 0x12, 0)
        start_elem = bytearray(36)
        struct.pack_into("<HHI", start_elem, 0, 0x0102, 16, 36 + len(attr_sdk) + len(attr_dbg))
        struct.pack_into("<H", start_elem, 28, 2)
        axml = bytearray(struct.pack("<HHI", 0x0003, 8, 8 + len(res_map) + len(start_elem) + len(attr_sdk) + len(attr_dbg)))
        axml += res_map + start_elem + attr_sdk + attr_dbg

        patched = patcher.patch_axml(axml, 27, debuggable=True)
        new_sdk = struct.unpack_from("<i", patched, len(patched) - 24)[0]
        new_dbg = struct.unpack_from("<i", patched, len(patched) - 4)[0]
        self.assertEqual(new_sdk, 27)
        self.assertEqual(new_dbg, -1)

    def test_patch_so_widescreen_raises_letterbox_threshold(self):
        so = bytearray(0xE520)
        struct.pack_into("<I", so, 0xE514, 0x3FE33333)  # 1.775f
        patched = patcher.patch_so_widescreen(so)
        val = struct.unpack_from("<f", patched, 0xE514)[0]
        self.assertEqual(val, 4.0)


if __name__ == "__main__":
    unittest.main()
