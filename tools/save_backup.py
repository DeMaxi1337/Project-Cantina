#!/usr/bin/env python3
"""
Manual save backup/export/import helper for Shufflepuck Cantina (data.dat) via adb.
Requires a debuggable build (run-as) or rooted device.
"""

import argparse
import subprocess
import sys
from pathlib import Path

PKG = "com.aghartastudio.googleplay.shufflepuck"
REMOTE_SAVE = "files/data.dat"


def export_save(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        ["adb", "exec-out", "run-as", PKG, "cat", REMOTE_SAVE],
        capture_output=True,
    )
    if res.returncode != 0 or not res.stdout:
        print(f"Failed to export {REMOTE_SAVE}: {res.stderr.decode(errors='ignore').strip()}", file=sys.stderr)
        sys.exit(1)
    out_path.write_bytes(res.stdout)
    print(f"Exported {len(res.stdout)} bytes -> {out_path}")


def import_save(in_path: Path) -> None:
    data = in_path.read_bytes()
    if not data:
        print("Refusing to import empty save file.", file=sys.stderr)
        sys.exit(1)
    # Backup existing save on device first
    subprocess.run(
        ["adb", "shell", "run-as", PKG, "cp", REMOTE_SAVE, f"{REMOTE_SAVE}.bak"],
        capture_output=True,
    )
    res = subprocess.run(
        ["adb", "shell", "run-as", PKG, "sh", "-c", f"cat > {REMOTE_SAVE}"],
        input=data,
        capture_output=True,
    )
    if res.returncode != 0:
        print(f"Failed to import: {res.stderr.decode(errors='ignore').strip()}", file=sys.stderr)
        sys.exit(1)
    print(f"Imported {len(data)} bytes -> {PKG}/{REMOTE_SAVE} (previous backed up to .bak)")


def main() -> None:
    p = argparse.ArgumentParser(description="Export/import Shufflepuck Cantina data.dat via adb.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pe = sub.add_parser("export")
    pe.add_argument("--out", required=True, type=Path)
    pi = sub.add_parser("import")
    pi.add_argument("--in", dest="inp", required=True, type=Path)
    args = p.parse_args()
    if args.cmd == "export":
        export_save(args.out)
    else:
        import_save(args.inp)


if __name__ == "__main__":
    main()
