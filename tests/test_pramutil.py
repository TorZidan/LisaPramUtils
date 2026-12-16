#!/usr/bin/env python3
"""Tests of the Lisa PRAM Utilities.

* Build tests: the disk image has the bootloader in blocks 0-1 and the
  program in blocks 2.., with the checksums and tags that bootloader_hd checks.
* Program tests: PRAMUTIL.BIN runs in a small 68000 interpreter
  (m68k_mini.py) with a model of the Lisa's RAM, PRAM and keyboard. The tests
  type keys, and read the text on the emulated screen back with the font.

usage: python3 tests/test_pramutil.py [-v]
"""

from __future__ import annotations

import itertools
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = TESTS_DIR.parent
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(TESTS_DIR))

from m68k_mini import CPU, LisaModel

import build

LOAD_ADDRESS = 0x800
RAM_SIZE = 0x100000
SCREEN = RAM_SIZE - 0x8000
TEXT_ROWS, TEXT_COLS = 36, 90

# Lisa key codes (key down; the key up code is the same without bit 7)
KEY_DOWN = {"1": 0xF4, "2": 0xF1, "3": 0xF2, "4": 0xF3, "5": 0xE4, "keypad 1": 0xCD, "space": 0xDC,
            "y": 0xE7, "n": 0xEF}

# The PRAM of a LisaEm running LOS 3.1 (docs: Pram_LOS3.1.png): #10#2 Serial Cable, #11 Profile,
# #1 2 Port Card, #1#2 Profile
LOS31_PRAM = bytes.fromhex(
    "0004 9A17 26C5 8424 1004 92F8 20AE F823 0EF8 2202 F823 FFFF FFFF FFFF FFFF FFFF"
    "FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF FFFF 0000 B985")
DRIVER_2_PORT_CARD, DRIVER_PROFILE = 34, 35


def decode_entries(pram: bytes) -> list[tuple[int, int, int, int]]:
    """(slot, chan, dev, driver id) of each device entry, decoded as CRAK_PM does (independent of the program)."""
    entries, offset = [], 10
    while offset <= 57 and pram[offset] >> 4 != 15:
        b0, b1 = pram[offset], pram[offset + 1]
        driver = b1 & 1
        pos = offset + 2
        for _ in range(1 + (b0 & 1)):
            driver = (driver << 8) | pram[pos]
            pos += 1
        pos += 2 * ((b1 >> 1) & 3)
        chan, dev = (b0 >> 1) & 7, b1 >> 3
        entries.append(((b0 >> 4) + 1, 0 if chan == 7 else chan + 1, 0 if dev == 31 else dev + 1, driver))
        offset = pos
    return entries


def with_checksum(pram: bytes) -> bytearray:
    pram = bytearray(pram)
    acc = 0
    for (word,) in struct.iter_unpack(">H", bytes(pram[0:62])):
        acc = (acc + word) & 0xFFFF
        acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
    pram[62:64] = struct.pack(">H", (-acc) & 0xFFFF)
    return pram

_PROGRAM: bytes | None = None


def program_binary() -> bytes:
    """Assemble once per test run."""
    global _PROGRAM
    if _PROGRAM is None:
        subprocess.run([sys.executable, str(PROJECT_DIR / "tools" / "make_font.py")], check=True,
                       capture_output=True)
        assembler = Path(os.environ.get("LISA_ASSEMBLER", build.DEFAULT_ASSEMBLER))
        _PROGRAM = build.extract_code(build.assemble(assembler))
    return _PROGRAM


def load_font() -> dict[tuple[int, ...], str]:
    glyphs = {}
    code = 0x20
    for line in (PROJECT_DIR / "src" / "FONT.TEXT").read_text().splitlines():
        match = re.match(r"\s+\.BYTE\s+([$0-9A-F,]+)", line)
        if match:
            glyph = tuple(int(item[1:], 16) for item in match.group(1).split(","))
            glyphs.setdefault(glyph, chr(code))
            code += 1
    return glyphs


FONT = load_font()


def valid_pram(contents: bytes = b"") -> bytearray:
    """A PRAM image with version 4 and a right checksum."""
    pram = bytearray(64)
    pram[0:2] = b"\x00\x04"
    pram[2:2 + len(contents)] = contents
    acc = 0
    for (word,) in struct.iter_unpack(">H", bytes(pram[0:62])):
        acc = (acc + word) & 0xFFFF
        acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
    # Find the last word w with rol16(acc + w) == 0: acc + w == 0 (mod 2^16)
    pram[62:64] = struct.pack(">H", (-acc) & 0xFFFF)
    return pram


def pram_checksum_is_valid(pram: bytes) -> bool:
    acc = 0
    for (word,) in struct.iter_unpack(">H", bytes(pram)):
        acc = (acc + word) & 0xFFFF
        acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
    return acc == 0


class Lisa:
    """An emulated Lisa running PRAMUTIL.BIN."""

    def __init__(self, pram: bytes) -> None:
        self.model = LisaModel(RAM_SIZE)
        program = program_binary()
        self.model.ram[LOAD_ADDRESS:LOAD_ADDRESS + len(program)] = program
        self.model.ram[0x2A8:0x2AC] = struct.pack(">I", RAM_SIZE)  # boot ROM: end of RAM
        self.model.ram[0x1B3] = 2  # boot ROM: boot device
        self.model.pram[:] = pram
        # Junk in the screen memory, to check that the program clears it.
        self.model.ram[SCREEN:SCREEN + 0x8000] = bytes([0x55]) * 0x8000
        self.cpu = CPU(self.model, pc=LOAD_ADDRESS, sp=SCREEN - 0x100)
        self.cpu.run_until_key_wait()

    def type_key(self, key: str, noise: bool = True) -> None:
        down = KEY_DOWN[key]
        if noise:
            # mouse move, a COPS clock report, then the key down and up
            self.model.cops_queue.extend([0x00, 0x05, 0xFB, 0x80, 0xE5, 1, 2, 3, 4, 5])
        self.model.cops_queue.extend([down, down & 0x7F])
        self.cpu.run_until_key_wait()

    def screen_text(self) -> list[str]:
        rows = []
        ram = self.model.ram
        for row in range(TEXT_ROWS):
            chars = []
            for col in range(TEXT_COLS):
                cell = SCREEN + row * 900 + col
                glyph = tuple(ram[cell + 90 * (1 + k)] for k in range(9))
                chars.append(FONT.get(glyph, "#"))
            rows.append("".join(chars).rstrip())
        return rows

    def screen(self) -> str:
        return "\n".join(self.screen_text())


class TestImage(unittest.TestCase):
    def setUp(self) -> None:
        self.program = program_binary()
        self.bootloader = build.BOOTLOADER_FILE.read_bytes()
        self.tags, self.data = build.make_blocks(self.program, self.bootloader, build.BLOCKS_5MB_PROFILE)

    def test_bootloader_blocks(self) -> None:
        self.assertEqual(self.tags[0][4:6], b"\xaa\xaa", "the boot ROM needs $AA $AA in tag bytes 4-5")
        self.assertEqual(self.tags[0] + self.data[0] + self.tags[1] + self.data[1][:len(self.bootloader) - 552],
                         self.bootloader)

    def test_program_blocks(self) -> None:
        count = -(-len(self.program) // 512)
        loaded = b""
        for index in range(2, 2 + count):
            tag, data = self.tags[index], self.data[index]
            self.assertEqual(build.block_checksum(data), tag[0:2])
            is_last = index == 1 + count
            self.assertEqual(tag[2:] == build.TAG_FOR_LAST_BLOCK, is_last)
            loaded += data
        self.assertEqual(loaded[:len(self.program)], self.program)
        self.assertEqual(self.tags[2 + count], bytes(20))
        self.assertEqual(len(self.tags), build.BLOCKS_5MB_PROFILE)

    def test_block_checksum_complements(self) -> None:
        # bootloader_hd adds the stored checksum to the rol16 sum and expects 0
        data = self.data[2]
        acc = 0
        for (word,) in struct.iter_unpack(">H", data):
            acc = (acc + word) & 0xFFFF
            acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
        self.assertEqual((acc + struct.unpack(">H", self.tags[2][0:2])[0]) & 0xFFFF, 0)

    def test_raw_image_layout(self) -> None:
        image = build.make_raw_image(self.tags, self.data)
        self.assertEqual(len(image), 5_175_296)
        # drive block N is record N: LisaEm's deinterleave5() (profile.c) and
        # interleave5() (lib_raw_profile_image.c) cancel out
        for block in range(40):
            offset = block * 532
            self.assertEqual(image[offset:offset + 20], self.tags[block])
            self.assertEqual(image[offset + 20:offset + 532], self.data[block])

    def test_lisaem_block_mapping_is_identity(self) -> None:
        deinterleave5 = (0, 13, 10, 7, 4, 1, 14, 11, 8, 5, 2, 15, 12, 9, 6, 3,
                         16, 29, 26, 23, 20, 17, 30, 27, 24, 21, 18, 31, 28, 25, 22, 19)
        interleave5_delta = (0, 4, 8, 12, 0, 4, 8, -4, 0, 4, -8, -4, 0, -12, -8, -4)
        for block in range(256):
            mapped = deinterleave5[block & 31] + block - (block & 31)
            self.assertEqual(mapped + interleave5_delta[mapped & 15], block)

    def test_floppy_dc42_image(self) -> None:
        bootloader = build.FLOPPY_BOOTLOADER_FILE.read_bytes()
        image = build.make_floppy_dc42_image(self.program, bootloader)
        self.assertEqual(len(image), 84 + 800 * 512 + 800 * 12)
        self.assertEqual(image[1:1 + image[0]], b"-not a Macintosh disk-")
        data_size, tag_size, data_sum, tag_sum = struct.unpack(">IIII", image[64:80])
        self.assertEqual((data_size, tag_size), (800 * 512, 800 * 12))
        self.assertEqual(image[80:84], b"\x00\x02\x01\x00", "400K GCR disk, single-sided, DC42 magic")
        data, tags = image[84:84 + data_size], image[84 + data_size:]
        self.assertEqual(data_sum, build._dc42_checksum(data))
        self.assertEqual(tag_sum, build._dc42_checksum(tags[12:]))
        # sector 0: the bootloader; the boot ROM needs $AA $AA in tag bytes 4-5
        self.assertEqual(data[:len(bootloader)], bootloader)
        self.assertEqual(tags[4:6], b"\xaa\xaa")
        # sectors 1..: the program, as loaded to $800
        sectors = -(-len(self.program) // 512)
        loaded = data[512:512 + 512 * sectors]
        self.assertEqual(loaded[:len(self.program)], self.program)
        for sector in range(1, sectors):
            self.assertEqual(tags[12 * sector:12 * sector + 12], b"PRAM UTILS  ")
        last = tags[12 * sectors:12 * sectors + 12]
        self.assertEqual(last[:10], b"Last out!\x00")
        acc = 0
        for (word,) in struct.iter_unpack(">H", loaded):
            acc = (acc + word) & 0xFFFF
            acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
        self.assertEqual(struct.unpack(">H", last[10:12])[0], acc)
        self.assertEqual(tags[12 * (sectors + 1):], bytes(12 * (800 - sectors - 1)))
        self.assertEqual(data[512 * (sectors + 1):], bytes(512 * (800 - sectors - 1)))

    def test_floppy_bootloader_is_the_400k_one(self) -> None:
        # dc42_build_bootable_disk.py of stepleton/bootloader checks these bytes for sony_400k media
        bootloader = build.FLOPPY_BOOTLOADER_FILE.read_bytes()
        self.assertEqual(len(bootloader), 288)
        for signature in (b"\x4f\x07", b"\x7f\xff\x00\x00", b"\x0f\x1f\x2f\x3f\xff"):
            self.assertIn(signature, bootloader)
        self.assertIn(b"Last out!\x00", bootloader)


class TestProgram(unittest.TestCase):
    def test_main_screen_valid_pram(self) -> None:
        pram = valid_pram(bytes(range(0x10, 0x10 + 40)))
        lisa = Lisa(pram)
        text = lisa.screen()
        self.assertIn("Lisa PRAM Utilities, version 1.0", text)
        rows = lisa.screen_text()
        self.assertEqual(rows[0], "", "the top row stays empty")
        self.assertEqual(rows[1], " Lisa PRAM Utilities, version 1.0")
        self.assertEqual(rows[2], " Source code and documentation: https://github.com/TorZidan/LisaPramUtils")
        self.assertEqual(rows[3], " " + "=" * len(rows[2].strip()))
        self.assertTrue(rows[4].startswith(" Parameter memory (PRAM)"))
        for line in range(4):
            expected = f"   {line * 16:02X}:  " + " ".join(f"{b:02X}" for b in pram[line * 16:line * 16 + 16])
            self.assertEqual(rows[5 + line], expected)
        self.assertIn(f"Version: $0004    Checksum word: ${pram[62]:02X}{pram[63]:02X}    Checksum test: OK", text)
        self.assertNotIn("VALID", text)
        self.assertIn("Checksum test: OK\n Version 4 means that the PRAM was likely last written by", text)
        self.assertIn("1. PRAM Test", text)
        self.assertIn("Type 1, 2, 3, 4 or 5.", text)
        self.assertNotIn("#", text, "unknown glyphs: the screen was not fully cleared")
        self.assertEqual(lisa.model.pram_write_log, [], "showing the PRAM must not write it")

    def test_main_screen_invalid_pram(self) -> None:
        lisa = Lisa(bytes(64))
        text = lisa.screen()
        self.assertIn("Checksum test: OK", text)  # all zeros pass the checksum ...
        self.assertIn("Version: $0000", text)  # ... but not the version test
        self.assertNotIn("VALID", text)
        bad = valid_pram(b"\x01\x02")
        bad[20] ^= 0x40
        text = Lisa(bad).screen()
        self.assertIn("Checksum test: BAD", text)
        self.assertNotIn("VALID", text)

    def test_likely_writer_from_version(self) -> None:
        text = Lisa(valid_pram(b"\x9a\x17")).screen()
        self.assertIn(" Version 4 means that the PRAM was likely last written by LOS 3.0 or LOS 3.1.", text)
        los2 = valid_pram(b"\x9b\x07\x26\xc1\x84\x24\x10\x00\x03")
        los2[0:2] = b"\x00\x02"
        text = Lisa(los2).screen()
        self.assertIn(" Version 2 means that the PRAM was likely last written by LOS 1.0, LOS 2.0 or\n"
                      " MacWorks XL 3.0.\n\n 1. PRAM Test", text)
        text = Lisa(bytes(64)).screen()
        self.assertIn(" This version is not known: the PRAM was not written by LOS 1.0-3.1 or MacWorks XL 3.0,\n"
                      " or it lost its contents.\n\n 1. PRAM Test", text)

    def test_pram_test_passes_and_restores(self) -> None:
        pram = valid_pram(bytes(range(0xA0, 0xA0 + 50)))
        lisa = Lisa(pram)
        lisa.type_key("1")
        text = lisa.screen()
        self.assertRegex(text, r"Saving the 64 PRAM bytes in RAM \.+ done")
        self.assertRegex(text, r"Writing \$00 to all PRAM bytes and reading back \.+ OK")
        self.assertRegex(text, r"Writing \$FF to all PRAM bytes and reading back \.+ OK")
        self.assertRegex(text, r"Writing a different value to each byte \.+ OK")
        self.assertRegex(text, r"Writing the inverse of those values \.+ OK")
        self.assertRegex(text, r"Restoring the saved PRAM bytes and reading back \. OK")
        self.assertNotIn("RAM chip", text)
        self.assertIn("Result: PASSED. The PRAM contents are unchanged.", text)
        self.assertIn("Press any key to return to the menu.", text)
        self.assertEqual(lisa.model.pram, pram)
        log = lisa.model.pram_write_log
        self.assertEqual(log[0:64], [(i, 0x00) for i in range(64)])
        self.assertEqual(log[64:128], [(i, 0xFF) for i in range(64)])
        self.assertEqual([i for i, _ in log[128:256]], list(range(64)) * 2)
        values = [value for _, value in log[128:192]]
        self.assertEqual(len(set(values)), 64)
        self.assertEqual([value for _, value in log[192:256]], [value ^ 0xFF for value in values])
        self.assertEqual(log[256:320], [(i, pram[i]) for i in range(64)])
        self.assertEqual(len(log), 320)
        # back to the menu, which shows the same PRAM again
        lisa.type_key("space")
        text = lisa.screen()
        self.assertIn("Checksum test: OK\n Version 4 means", text)
        self.assertNotIn("PRAM Test\n---------", text)
        self.assertEqual(lisa.model.pram, pram)

    def test_pram_test_with_keypad_key(self) -> None:
        lisa = Lisa(valid_pram())
        lisa.type_key("keypad 1", noise=False)
        self.assertIn("Result: PASSED", lisa.screen())

    def test_pram_test_detects_4_bit_cells(self) -> None:
        pram = bytearray(64)  # 4-bit cells: a zeroed, invalid PRAM is a likely start
        lisa = Lisa(pram)
        lisa.model.pram_cell_filter = lambda index, value: value & 0x0F  # high nibbles are missing
        lisa.type_key("1")
        text = lisa.screen()
        self.assertRegex(text, r"\$00 to all PRAM bytes and reading back \.+ OK")
        self.assertIn("FAILED\n       64 byte(s) wrong, the first at offset $00: read $0F, expected $FF", text)
        self.assertIn("Result: FAILED.", text)
        self.assertNotIn("could not be restored", text)  # the old contents fit in 4 bits
        self.assertIn("RAM chip U2B, bits 4-7: bad data bit(s) 4 5 6 7\n", text)
        self.assertNotIn("bits 0-3", text)

    def test_pram_test_detects_a_stuck_bit_and_bad_restore(self) -> None:
        pram = valid_pram(b"\xff" * 20)
        lisa = Lisa(pram)
        lisa.model.pram_cell_filter = lambda index, value: value & 0xFE if index == 0x15 else value
        lisa.type_key("1")
        text = lisa.screen()
        self.assertIn("FAILED\n       1 byte(s) wrong, the first at offset $15: read $FE, expected $FF", text)
        self.assertIn("WARNING: the PRAM could not be restored to its old contents!", text)
        self.assertIn("Result: FAILED.", text)
        self.assertIn("RAM chip U1B, bits 0-3: bad data bit(s) 0\n", text)
        self.assertNotIn("bits 4-7", text)

    def test_pram_test_detects_address_faults(self) -> None:
        """An address bit without effect (stuck 0 or 1), in one RAM chip or both."""
        names = ("RAM chip U1B, bits 0-3: ", "RAM chip U2B, bits 4-7: ")
        for bit in range(6):
            for stuck_at in (0, 1):
                for chips in ((0,), (1,), (0, 1)):
                    with self.subTest(bit=bit, stuck_at=stuck_at, chips=chips):
                        lisa = Lisa(valid_pram(bytes(range(50))))

                        def cell(chip: int, index: int) -> int:
                            if chip not in chips:
                                return index
                            return index | 1 << bit if stuck_at else index & ~(1 << bit)

                        lisa.model.sram_chip_cell = cell
                        lisa.type_key("1")
                        text = lisa.screen()
                        # the old test steps cannot see this fault
                        self.assertRegex(text, r"\$00 to all PRAM bytes and reading back \.+ OK")
                        self.assertRegex(text, r"\$FF to all PRAM bytes and reading back \.+ OK")
                        self.assertIn("Result: FAILED.", text)
                        for chip, name in enumerate(names):
                            if chip in chips:
                                self.assertIn(f"{name}no effect of address bit(s) {bit}\n", text)
                            else:
                                self.assertNotIn(name, text)
                        self.assertEqual("Both RAM chips fail" in text, len(chips) == 2)

    def test_pram_test_detects_shorted_lines(self) -> None:
        """Two data lines, or two address lines, that are shorted together."""
        for first, second in itertools.combinations(range(8), 2):
            for level in (0, 1):
                with self.subTest(data=(first, second), level=level):
                    pair = 1 << first | 1 << second

                    def short(index: int, value: int) -> int:
                        if value & pair in (0, pair):
                            return value
                        return value | pair if level else value & ~pair

                    lisa = Lisa(valid_pram())
                    lisa.model.pram_cell_filter = short
                    lisa.type_key("1")
                    text = lisa.screen()
                    self.assertIn("Result: FAILED.", text)
                    self.assertRegex(text, rf"shorted lines or bad chip, wrong bit\(s\).* {first}\b")
                    self.assertRegex(text, rf"shorted lines or bad chip, wrong bit\(s\).* {second}\b")
        for first, second in itertools.combinations(range(6), 2):
            with self.subTest(address=(first, second)):
                pair = 1 << first | 1 << second
                lisa = Lisa(valid_pram())
                lisa.model.sram_chip_cell = (
                    lambda chip, index: index if index & pair == pair else index & ~pair)
                lisa.type_key("1")
                text = lisa.screen()
                self.assertIn("Result: FAILED.", text)
                self.assertIn("RAM chip U1B, bits 0-3: ", text)
                self.assertIn("RAM chip U2B, bits 4-7: ", text)

    def test_pram_test_longest_report_fits_on_the_screen(self) -> None:
        lisa = Lisa(valid_pram(b"\x5a" * 50))
        lisa.model.pram_cell_filter = lambda index, value: value ^ 0xFF
        lisa.type_key("1")
        rows = lisa.screen_text()
        self.assertEqual(sum("byte(s) wrong" in row for row in rows), 5)
        self.assertIn("   RAM chip U1B, bits 0-3: bad data bit(s) 0 1 2 3", rows)
        self.assertIn("   RAM chip U2B, bits 4-7: bad data bit(s) 4 5 6 7", rows)
        self.assertTrue(any("could not be restored" in row for row in rows))
        self.assertTrue(any("Both RAM chips fail" in row for row in rows))
        self.assertIn(" PRAM Test", rows)
        self.assertIn(" Press any key to return to the menu.", rows)
        self.assertNotIn("#", "".join(rows[14:]))

    def test_pram_test_longest_diagnosis_fits_on_one_line(self) -> None:
        lisa = Lisa(valid_pram())
        # uniform values are kept, mixed ones are inverted
        lisa.model.pram_cell_filter = lambda index, value: value if value in (0, 0xFF) else value ^ 0xFF
        lisa.type_key("1")
        rows = lisa.screen_text()
        self.assertIn("   RAM chip U1B, bits 0-3: shorted lines or bad chip, wrong bit(s) 0 1 2 3", rows)
        self.assertIn("   RAM chip U2B, bits 4-7: shorted lines or bad chip, wrong bit(s) 4 5 6 7", rows)

    def ram_test_lisa(self) -> tuple[Lisa, bytes]:
        """A Lisa with junk in the static RAM, also where the PRAM is not."""
        lisa = Lisa(valid_pram(bytes(range(0xA0, 0xA0 + 50))))
        for offset in range(0x100, 0x400):
            lisa.model.sram[offset] = offset * 7 & 0xFF
        return lisa, bytes(lisa.model.sram)

    def test_full_ram_test_passes_and_restores(self) -> None:
        lisa, before = self.ram_test_lisa()
        lisa.type_key("2")
        text = lisa.screen()
        self.assertIn(" Full 1 KB static RAM test (it includes the PRAM)\n "
                      "------------------------------------------------\n", text)
        for step in ("Telling the floppy controller to wait", r"Writing \$00 to all bytes and reading back",
                     r"Writing \$FF to all bytes and reading back", "Writing varying values",
                     "Writing the inverse of those values", "Restoring the saved bytes and reading back",
                     "Restarting the floppy controller"):
            self.assertRegex(text, rf"   {step} \.+ OK\n")
        self.assertIn("Result: PASSED. The PRAM contents are unchanged.", text)
        self.assertNotIn("RAM chip", text)
        # the PRAM and the other bytes that the controller does not clear are as before
        self.assertEqual(bytes(lisa.model.sram[0xC0:]), before[0xC0:])
        self.assertEqual(lisa.model.fdc_restarts, 1)
        self.assertEqual(lisa.model.fdc_state, "idle")
        # back in the menu, the PRAM Test is again about the 64 PRAM bytes only
        lisa.type_key("space")
        self.assertIn("5. Shutdown", lisa.screen())
        lisa.model.pram_write_log.clear()
        lisa.type_key("1")
        self.assertIn("Result: PASSED", lisa.screen())
        self.assertEqual(len(lisa.model.pram_write_log), 320)

    def test_full_ram_test_detects_address_faults(self) -> None:
        names = ("RAM chip U1B, bits 0-3: ", "RAM chip U2B, bits 4-7: ")
        for bit in range(10):
            for stuck_at in (0, 1):
                for chips in ((0,), (1,), (0, 1)):
                    with self.subTest(bit=bit, stuck_at=stuck_at, chips=chips):
                        lisa = Lisa(valid_pram())

                        def cell(chip: int, offset: int) -> int:
                            # only while the controller waits: it needs good RAM to run
                            if chip not in chips or lisa.model.fdc_state != "wait":
                                return offset
                            return offset | 1 << bit if stuck_at else offset & ~(1 << bit)

                        lisa.model.sram_chip_cell = cell
                        lisa.model.sram[0] = 0
                        lisa.type_key("2")
                        text = lisa.screen()
                        self.assertIn("Result: FAILED.", text)
                        for chip, name in enumerate(names):
                            if chip in chips:
                                self.assertIn(f"{name}no effect of address bit(s) {bit}\n", text)
                            else:
                                self.assertNotIn(name, text)

    def test_full_ram_test_detects_a_bad_cell_outside_the_pram(self) -> None:
        for offset in (0x001, 0x0BF, 0x100, 0x3FF):
            with self.subTest(offset=offset):
                lisa, _ = self.ram_test_lisa()
                lisa.model.sram_cell_filter = lambda index, value: value & 0xDF if index == offset else value
                lisa.type_key("1")
                self.assertIn("Result: PASSED", lisa.screen())
                lisa.type_key("space")
                lisa.type_key("2")
                text = lisa.screen()
                self.assertIn(f"1 byte(s) wrong, the first at offset ${offset:04X}: read $DF, expected $FF", text)
                self.assertIn("RAM chip U2B, bits 4-7: bad data bit(s) 5\n", text)
                self.assertNotIn("U1B", text)

    def test_full_ram_test_without_an_answer_tests_nothing(self) -> None:
        lisa, before = self.ram_test_lisa()
        lisa.model.fdc_takes_commands = False
        lisa.type_key("2")
        text = lisa.screen()
        self.assertIn("NO ANSWER\n   The floppy controller did not take the command: nothing was tested.", text)
        self.assertNotIn("Result", text)
        self.assertEqual(lisa.model.sram[0], 0)
        self.assertEqual(lisa.model.pram_write_log, [])
        self.assertEqual(bytes(lisa.model.sram[0xC0:]), before[0xC0:])

    def test_full_ram_test_when_the_controller_does_not_restart(self) -> None:
        """Also with the side effects of LisaEm's floppy controller."""
        lisa, before = self.ram_test_lisa()
        lisa.model.fdc_wakes_up = False
        lisa.model.like_lisaem = True
        lisa.type_key("2")
        text = lisa.screen()
        self.assertRegex(text, r"Restarting the floppy controller \.+ NO ANSWER\n   Result: PASSED")
        self.assertIn("Result: PASSED. The PRAM contents are unchanged.", text)
        self.assertEqual(lisa.model.sram[0x18], 0xA8)
        self.assertEqual(bytes(lisa.model.sram[0xC0:]), before[0xC0:])

    def test_full_ram_test_longest_report_fits_on_the_screen(self) -> None:
        lisa = Lisa(valid_pram())
        # the cells work until the controller waits, then nothing is stored right
        lisa.model.sram_cell_filter = (
            lambda index, value: value if index in (0, 0x18) or lisa.model.fdc_state != "wait" else value ^ 0xFF)
        lisa.model.fdc_wakes_up = False
        lisa.type_key("2")
        rows = lisa.screen_text()
        self.assertEqual(sum("byte(s) wrong" in row for row in rows), 5)
        self.assertIn(" Full 1 KB static RAM test (it includes the PRAM)", rows)
        self.assertTrue(any("could not be restored" in row for row in rows))
        self.assertTrue(any("Both RAM chips fail" in row for row in rows))
        self.assertIn(" Press any key to return to the menu.", rows)
        self.assertNotIn("#", "".join(rows))

    def test_left_margin_on_every_screen(self) -> None:
        lisa = Lisa(valid_pram())
        screens = [lisa.screen_text()]
        lisa.type_key("1")
        screens.append(lisa.screen_text())
        lisa.type_key("space")
        lisa.type_key("3")
        screens.append(lisa.screen_text())
        lisa.type_key("space")
        lisa.type_key("2")
        screens.append(lisa.screen_text())
        for rows in screens:
            self.assertEqual(rows[0], "")
            for row in rows:
                self.assertTrue(row == "" or row.startswith(" "), repr(row))

    def test_choice_3_checksum_already_ok(self) -> None:
        pram = valid_pram(b"\x12\x34")
        lisa = Lisa(pram)
        self.assertIn(" 3. Fix checksum (not necessary, checksum is OK)\n 4. LOS 3.x utils", lisa.screen())
        lisa.type_key("3")
        text = lisa.screen()
        self.assertIn(f"The checksum word ${pram[62]:02X}{pram[63]:02X} is already right: nothing to do.", text)
        self.assertEqual(lisa.model.pram_write_log, [])
        self.assertFalse(lisa.cpu.powered_off)

    def test_choice_3_checksum_fixes_the_checksum(self) -> None:
        good = valid_pram(bytes(range(0x30, 0x60)))
        bad = bytearray(good)
        bad[62:64] = b"\x12\x34"
        lisa = Lisa(bad)
        text = lisa.screen()
        self.assertIn("Checksum test: BAD", text)
        self.assertIn(" 3. Fix checksum\n 4. LOS 3.x utils", text)
        lisa.type_key("3")
        text = lisa.screen()
        self.assertIn(f"Old checksum word: $1234, new checksum word: ${good[62]:02X}{good[63]:02X}", text)
        self.assertIn("Written to PRAM bytes 62-63; the checksum test is now OK.", text)
        self.assertNotIn("version is not 4", text)
        self.assertEqual(lisa.model.pram, good)
        self.assertEqual(lisa.model.pram_write_log, [(62, good[62]), (63, good[63])])
        self.assertTrue(pram_checksum_is_valid(lisa.model.pram))
        lisa.type_key("space")  # back to the menu: now valid
        text = lisa.screen()
        self.assertIn("Checksum test: OK\n Version 4 means", text)
        self.assertIn("3. Fix checksum (not necessary, checksum is OK)", text)

    def test_choice_3_checksum_notes_a_wrong_version(self) -> None:
        pram = bytearray(64)
        pram[0:2] = b"\x00\x02"
        pram[5] = 0x77
        lisa = Lisa(pram)
        lisa.type_key("3")
        text = lisa.screen()
        self.assertIn("the checksum test is now OK.", text)
        self.assertIn("Note: the version is not 4, so LOS 3.x still treats the PRAM as invalid.", text)
        self.assertTrue(pram_checksum_is_valid(lisa.model.pram))
        self.assertEqual(lisa.model.pram[0:62], pram[0:62])

    def test_main_menu(self) -> None:
        for pram in (LOS31_PRAM, with_checksum(b"\x00\x02" + bytes(62))):
            text = Lisa(pram).screen()
            self.assertIn(" 1. PRAM Test\n 2. Full 1 KB static RAM test (it includes the PRAM)\n"
                          " 3. Fix checksum (not necessary, checksum is OK)\n"
                          " 4. LOS 3.x utils\n 5. Shutdown\n\n"
                          " Type 1, 2, 3, 4 or 5.\n", text)

    def test_los3_utils_menu(self) -> None:
        lisa = Lisa(LOS31_PRAM)
        lisa.type_key("4")
        rows = lisa.screen_text()
        self.assertEqual(rows[0:11], [
            "", " LOS 3.x utils", " -------------", "",
            " 1. Write good default values for LOS 3.x",
            " 2. Decode LOS 3.x Preferences from PRAM",
            " 3. Assign all parallel ports in LOS 3.x to ProFile",
            " 4. Back to the main menu", "", " Type 1, 2, 3 or 4.", ""])
        self.assertNotIn("invalid", lisa.screen())
        lisa.type_key("2")
        lisa.type_key("space")  # back to the LOS 3.x utils menu
        self.assertIn(" 4. Back to the main menu", lisa.screen())
        lisa.type_key("4")  # back to the main menu
        self.assertIn(" 5. Shutdown", lisa.screen())
        self.assertEqual(lisa.model.pram_write_log, [])

    def test_los3_utils_with_a_version_2_pram(self) -> None:
        pram = with_checksum(b"\x00\x02\x9b\x07\x26\xc1\x84\x24\x10\x00\x03" + bytes(53))
        lisa = Lisa(pram)
        lisa.type_key("4")
        self.assertIn(" The PRAM is invalid for LOS 3.x: the checksum is OK and the version is $0002.\n"
                      " (LOS 3.x needs a right checksum and version 4.) Use option 1 below to write\n"
                      " good default values for LOS 3.x.\n\n 1. Write good default values", lisa.screen())
        lisa.type_key("2")  # decoding works, with a warning
        text = lisa.screen()
        self.assertIn("WARNING: the PRAM version is not 4: this is not a LOS 3.x PRAM, so these", text)
        self.assertIn("Startup from:        2 = #11 built-in parallel port", text)
        lisa.type_key("space")
        lisa.type_key("3")  # assigning refuses
        self.assertIn("The PRAM version is not 4, so this is not a LOS 3.x PRAM: nothing changed.", lisa.screen())
        self.assertEqual(lisa.model.pram_write_log, [])

    def test_los3_utils_note_for_a_bad_checksum(self) -> None:
        bad = bytearray(LOS31_PRAM)
        bad[63] ^= 1
        lisa = Lisa(bad)
        lisa.type_key("4")
        self.assertIn("The PRAM is invalid for LOS 3.x: the checksum is BAD and the version is $0004.",
                      lisa.screen())

    def test_write_good_defaults(self) -> None:
        old = with_checksum(b"\x00\x02\x9b\x07\x26\xc1\x84\x24\x10\x00\x03" + bytes(53))
        lisa = Lisa(old)
        lisa.type_key("4")
        lisa.type_key("1")
        text = lisa.screen()
        self.assertIn("Device list:         #11 Profile", text)
        self.assertIn("Type Y to write them", text)
        self.assertEqual(lisa.model.pram_write_log, [], "nothing is written before the answer")
        lisa.type_key("y")
        self.assertIn("Written and verified.", lisa.screen())
        new = bytes(lisa.model.pram)
        expected = bytearray(64)
        expected[0:2] = b"\x00\x04"
        expected[2:4] = b"\x9b\x08"  # the old time stamp plus 1
        expected[4:9] = bytes([0x26, 0x43, 0x84, 0x24, 0x10])  # DEFAULTPM of LOS 3.x, starting up from #11
        expected[9] = 1
        expected[10:13] = bytes([0xAE, 0xF8, DRIVER_PROFILE])
        expected[13:60] = b"\xff" * 47
        self.assertEqual(new, bytes(with_checksum(expected)))
        self.assertEqual(decode_entries(new), [(11, 0, 0, DRIVER_PROFILE)])
        # back to the submenu: the note is gone; decoding shows the defaults
        lisa.type_key("space")
        self.assertNotIn("invalid", lisa.screen())
        lisa.type_key("2")
        text = lisa.screen()
        for line in ("Startup from:        2 = #11 built-in parallel port", "Memory test:         short",
                     "Contrast:            6 (0..15)", "Dimmed contrast:     4 (0..15)",
                     "Screen dims after:   2 minutes (code 2)", "Beep volume:         3 (0..7)",
                     "Mouse:               connected, scaling off", "Double-click delay:  4 (2..5)",
                     "starts after 400 ms, then every 100 ms", "#11       Profile           built-in parallel port"):
            self.assertIn(line, text)

    def test_write_good_defaults_cancel(self) -> None:
        lisa = Lisa(bytes(64))
        lisa.type_key("4")
        lisa.type_key("1")
        lisa.type_key("n")
        self.assertIn("Cancelled. Nothing changed.", lisa.screen())
        self.assertEqual(lisa.model.pram_write_log, [])

    def test_los3_decodes_los31_preferences(self) -> None:
        lisa = Lisa(LOS31_PRAM)
        lisa.type_key("4")
        lisa.type_key("2")
        rows = lisa.screen_text()
        self.assertEqual(rows[0], "")
        expected = [
            " LOS 3.x Preferences in the PRAM",
            " -------------------------------",
            "   Startup from:        2 = #11 built-in parallel port",
            "   Memory test:         short",
            "   Contrast:            6 (0..15)",
            "   Dimmed contrast:     12 (0..15)",
            "   Screen dims after:   2 minutes (code 2)",
            "   Beep volume:         5 (0..7)",
            "   Mouse:               connected, scaling off",
            "   Double-click delay:  4 (2..5)",
            "   Key repeat:          starts after 400 ms, then every 100 ms",
            "   MemLoss:             $0000",
            "   Time stamp:          $9A17",
            "",
            " Device list (4 entries):",
            "   #10#2     Serial Cable      serial port B",
            "   #11       Profile           built-in parallel port",
            "   #1        2 Port Card       expansion slot 1",
            "   #1#2      Profile           expansion slot 1, port 2",
            "",
            " Press any key to return to the LOS 3.x utils menu.",
        ]
        self.assertEqual(rows[1:1 + len(expected)], expected)
        self.assertEqual(lisa.model.pram_write_log, [])
        lisa.type_key("space")
        self.assertIn("4. Back to the main menu", lisa.screen())

    def test_los3_decodes_other_values(self) -> None:
        pram = bytearray(LOS31_PRAM)
        pram[4] = 0x0F  # BootVol 0, NormCont 15
        pram[6] = 0x62  # mouse not connected, extended memory test, scaling on, double click 2
        pram[7] = 0x9F  # FadeDelay 9 (LOS takes it as 2 minutes), BeginRepeat 15
        pram[9] = 0
        pram[10:60] = b"\xff" * 50
        lisa = Lisa(with_checksum(pram))
        lisa.type_key("4")
        lisa.type_key("2")
        text = lisa.screen()
        self.assertIn("Startup from:        0 = #12 internal disk (Lisa 2/10)", text)
        self.assertIn("Memory test:         extended", text)
        self.assertIn("Contrast:            15 (0..15)", text)
        self.assertIn("Screen dims after:   2 minutes (code 9)", text)
        self.assertIn("Mouse:               not connected, scaling on", text)
        self.assertIn("starts after 1500 ms", text)
        self.assertIn("Device list (0 entries):\n   (none)", text)

    def test_los3_assign_assigns_all_parallel_ports(self) -> None:
        lisa = Lisa(LOS31_PRAM)
        lisa.type_key("4")
        lisa.type_key("3")
        text = lisa.screen()
        for change in ("add      #1#1: Profile", "add      #2: 2 Port Card", "add      #2#1: Profile",
                       "add      #2#2: Profile", "add      #3: 2 Port Card", "add      #3#1: Profile",
                       "add      #3#2: Profile"):
            self.assertIn(change, text)
        self.assertNotIn("#11:", text)  # #11 already has the Profile driver
        self.assertIn("Type Y to write it", text)
        self.assertEqual(lisa.model.pram_write_log, [], "nothing is written before the answer")
        lisa.type_key("y")
        text = lisa.screen()
        self.assertIn("Written and verified.", text)
        new = bytes(lisa.model.pram)
        self.assertTrue(pram_checksum_is_valid(new))
        self.assertEqual(new[0:2], LOS31_PRAM[0:2])
        self.assertEqual(new[2:4], b"\x9a\x18", "the time stamp goes up by one")
        self.assertEqual(new[4:9], LOS31_PRAM[4:9], "the Preferences stay as they were")
        self.assertEqual(new[60:62], LOS31_PRAM[60:62])
        self.assertEqual(new[9], 11)
        self.assertEqual(decode_entries(new), [
            (10, 2, 0, 32), (11, 0, 0, DRIVER_PROFILE), (1, 0, 0, DRIVER_2_PORT_CARD), (1, 2, 0, DRIVER_PROFILE),
            (1, 1, 0, DRIVER_PROFILE),
            (2, 0, 0, DRIVER_2_PORT_CARD), (2, 1, 0, DRIVER_PROFILE), (2, 2, 0, DRIVER_PROFILE),
            (3, 0, 0, DRIVER_2_PORT_CARD), (3, 1, 0, DRIVER_PROFILE), (3, 2, 0, DRIVER_PROFILE)])
        self.assertEqual(new[10 + 12 + 21:60], b"\xff" * (50 - 33))
        written = {index for index, _ in lisa.model.pram_write_log}
        self.assertEqual(written, {2, 3} | set(range(9, 64)), "bytes 0-1 and 4-8 are never written")
        # back to the menu, then choice 3 again: nothing to do
        lisa.type_key("space")
        lisa.type_key("3")
        self.assertIn("Nothing to do: every parallel port already has the Profile driver.", lisa.screen())

    def test_los3_assign_matches_lisafilesystemtool(self) -> None:
        tool_dir = Path.home() / "github" / "LisaFileSystemTool"
        if not (tool_dir / "LisaFileSystemTool.py").is_file():
            self.skipTest("LisaFileSystemTool not found")
        sys.path.insert(0, str(tool_dir))
        try:
            import LisaFileSystemTool as tool
        finally:
            sys.path.remove(str(tool_dir))
        lisa = Lisa(LOS31_PRAM)
        lisa.type_key("4")
        lisa.type_key("3")
        lisa.type_key("y")
        entries = tool.decode_pram_device_entries(bytes(lisa.model.pram))
        expected = tool.decode_pram_device_entries(LOS31_PRAM)
        for required in tool.boot_target_to_pram_entries("all-parallel")[1]:
            where = (required["slot"], required["chan"], required["dev"])
            if not any((e["slot"], e["chan"], e["dev"]) == where for e in expected):
                expected.append(dict(required))
        self.assertEqual(entries, expected)

    def test_los3_assign_replaces_a_printer_and_skips_another_card(self) -> None:
        pram = bytearray(LOS31_PRAM)
        pram[9] = 2
        # #11 Parallel Cable (a printer), #2 Priam Card
        pram[10:60] = bytes([0xAE, 0xF8, 33, 0x1E, 0xF8, 37]) + b"\xff" * 44
        lisa = Lisa(with_checksum(pram))
        lisa.type_key("4")
        lisa.type_key("3")
        text = lisa.screen()
        self.assertIn("replace  #11: Parallel Cable -> Profile", text)
        self.assertIn("skip     expansion slot 2: it has the Priam Card driver, not a 2 Port Card", text)
        self.assertNotIn("#2#1", text)
        lisa.type_key("y")
        self.assertEqual(decode_entries(bytes(lisa.model.pram)), [
            (11, 0, 0, DRIVER_PROFILE), (2, 0, 0, 37),
            (1, 0, 0, DRIVER_2_PORT_CARD), (1, 1, 0, DRIVER_PROFILE), (1, 2, 0, DRIVER_PROFILE),
            (3, 0, 0, DRIVER_2_PORT_CARD), (3, 1, 0, DRIVER_PROFILE), (3, 2, 0, DRIVER_PROFILE)])
        self.assertTrue(pram_checksum_is_valid(lisa.model.pram))

    def test_los3_assign_cancel_and_bad_checksum(self) -> None:
        lisa = Lisa(LOS31_PRAM)
        lisa.type_key("4")
        lisa.type_key("3")
        lisa.type_key("n")
        self.assertIn("Cancelled. Nothing changed.", lisa.screen())
        self.assertEqual(lisa.model.pram_write_log, [])
        bad = bytearray(LOS31_PRAM)
        bad[63] ^= 1
        lisa = Lisa(bad)
        lisa.type_key("4")
        lisa.type_key("3")
        self.assertIn("The PRAM checksum is wrong: fix it first (choice 3). Nothing changed.", lisa.screen())
        self.assertEqual(lisa.model.pram_write_log, [])

    def test_choice_5_shuts_down(self) -> None:
        pram = valid_pram(b"\x55\xaa")
        lisa = Lisa(pram)
        self.assertIn("5. Shutdown", lisa.screen())
        lisa.type_key("5")
        self.assertTrue(lisa.cpu.powered_off)
        self.assertEqual(lisa.model.cops_commands, [0x21])
        self.assertIn("Switching the Lisa off ...", lisa.screen())
        self.assertEqual(lisa.model.pram, pram)

    def test_power_button_shuts_down(self) -> None:
        lisa = Lisa(valid_pram())
        lisa.model.cops_queue.extend([0x00, 0x01, 0x02, 0x80, 0xFB])  # mouse move, then the power button
        lisa.cpu.run_until_key_wait()
        self.assertTrue(lisa.cpu.powered_off)
        self.assertEqual(lisa.model.cops_commands, [0x21])

    def test_other_keys_are_ignored(self) -> None:
        lisa = Lisa(valid_pram())
        before = lisa.screen()
        lisa.type_key("space")
        self.assertEqual(lisa.screen(), before)


if __name__ == "__main__":
    unittest.main()
