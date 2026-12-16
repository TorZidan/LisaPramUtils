#!/usr/bin/env python3
"""Make the program screenshots in docs/, by running PRAMUTIL.BIN in the test emulator.

The program runs in the small 68000 interpreter of the tests (tests/m68k_mini.py),
with a model of the Lisa's RAM, PRAM and keyboard; the tool types keys and saves
the emulated 720 x 364 screen as a PNG (with the rows doubled, since Lisa pixels
are about twice as tall as wide). It assembles the program first.

usage: tools/screenshot.py                 make all the screenshots in docs/ (see SCREENSHOTS)
       tools/screenshot.py [--pram NAME] OUTPUT.png [KEY ...]
                                           one screenshot: start with the PRAM NAME
                                           (default: sample), type the KEYs, save it
       KEY is one of: 1 2 3 4 5 "keypad 1" space y n
       NAME is one of: sample, los31, los2

The PNGs show what the program draws; they are not screenshots of LisaEm or of
a real Lisa.
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = PROJECT_DIR / "docs"
sys.path.insert(0, str(PROJECT_DIR / "tests"))

from test_pramutil import KEY_DOWN, LOS31_PRAM, SCREEN, Lisa, valid_pram, with_checksum

WIDTH, HEIGHT = 720, 364

# The sample PRAMs the screenshots start with:
PRAMS = {
    # A valid LOS 3.x PRAM like the snapshot of LOS_Compilation_Base.image after change-boot-id
    # (#10#2 Serial Cable, #11 Profile)
    "sample": bytes(valid_pram(bytes.fromhex("0b1e" "00000000" "00")
                               + bytes([2, 0x92, 0xF8, 0x20, 0xAE, 0xF8, 0x23]))),
    # The PRAM of a LisaEm running LOS 3.1 (docs/Pram_LOS3.1.png)
    "los31": LOS31_PRAM,
    # A version-2 PRAM, as written by LOS 2.0 (docs/Pram_LOS2.0.png): invalid for LOS 3.x
    "los2": bytes(with_checksum(b"\x00\x02\x9b\x07\x26\xc1\x84\x24\x10\x00\x03" + bytes(53))),
}

# All the screenshots in docs/ that this tool makes: (file name, PRAM, keys typed)
SCREENSHOTS = [
    ("main_screen.png", "sample", []),                        # the main menu
    ("pram_test.png", "sample", ["1"]),                       # 1. PRAM Test
    ("ram_test.png", "sample", ["2"]),                        # 2. Full 1 KB static RAM test
    ("los3_utils_menu.png", "los2", ["4"]),                   # 4. LOS 3.x utils, with the invalid-PRAM note
    ("los3_defaults.png", "los2", ["4", "1", "y"]),           # LOS 3.x utils, 1. Write good default values
    ("los3_preferences.png", "los31", ["4", "2"]),            # LOS 3.x utils, 2. Decode LOS 3.x Preferences
    ("assign_parallel_ports.png", "los31", ["4", "3", "y"]),  # LOS 3.x utils, 3. Assign all parallel ports
]


def write_png(path: Path, ram: bytes) -> None:
    """Save the Lisa screen (the last 32 KB of RAM) as a 1-bit grey-scale PNG."""
    rows = []
    for y in range(HEIGHT):
        line = ram[SCREEN + y * 90:SCREEN + (y + 1) * 90]
        # 1 bits are black: invert for a grey-scale PNG with 1 bit per pixel
        packed = bytes(0xFF ^ byte for byte in line)
        rows.append(b"\x00" + packed)
        rows.append(b"\x00" + packed)
    raw = b"".join(rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", WIDTH, 2 * HEIGHT, 1, 0, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9))
                     + chunk(b"IEND", b""))


def screenshot(output: Path, pram_name: str, keys: list[str]) -> Lisa:
    """Run the program with the PRAM pram_name, type the keys, save the screen to output."""
    lisa = Lisa(PRAMS[pram_name])
    for key in keys:
        lisa.type_key(key)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_png(output, lisa.model.ram)
    return lisa


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the program screenshots in docs/.")
    parser.add_argument("output", nargs="?", type=Path, help="one PNG to make (default: all of docs/)")
    parser.add_argument("keys", nargs="*", metavar="KEY", help=f"keys to type first: {', '.join(KEY_DOWN)}")
    parser.add_argument("--pram", choices=sorted(PRAMS), default="sample", help="the PRAM to start with")
    args = parser.parse_args()
    unknown = [key for key in args.keys if key not in KEY_DOWN]
    if unknown:
        parser.error(f"unknown key(s): {', '.join(unknown)}; use: {', '.join(KEY_DOWN)}")

    if args.output is None:
        for name, pram_name, keys in SCREENSHOTS:
            screenshot(DOCS_DIR / name, pram_name, keys)
            print(f"Wrote docs/{name}  (PRAM: {pram_name}, keys: {' '.join(keys) or 'none'})")
        return
    lisa = screenshot(args.output, args.pram, args.keys)
    print(lisa.screen())
    print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
