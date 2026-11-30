#!/usr/bin/env python3
"""Build the bootable "Lisa PRAM Utilities" disk image: a ProFile or a 400K floppy.

Steps:
  1. Generate src/FONT.TEXT from the lisa_io font (tools/make_font.py).
  2. Assemble src/PRAMUTIL.TEXT with the Lisa Workshop 68000 Assembler of the
     LisaPascalCrossCompiler (assembler/assembler.py) into build/PRAMUTIL.OBJ,
     with the listing build/PRAMUTIL.LST.
  3. Take the code bytes out of the .OBJ file: build/PRAMUTIL.BIN. The program
     must be a single position-independent procedure (no external references).
  4. Write a ProFile disk image: blocks 0 and 1 hold Tom Stepleton's
     "bootloader_hd" bootloader (third_party/bootloader_hd/), blocks 2.. hold
     the program. The boot ROM loads block 0, the bootloader loads the program
     to $800 and jumps to it. The bootloader works from any parallel port:
     the built-in one (Lisa 2/5 external, Lisa 2/10 internal) or a port of a
     2-port parallel card in any expansion slot.
     Or write a 400K Sony floppy disk image: sector 0 holds Tom Stepleton's
     "Stepleton" floppy bootloader (third_party/bootloader/), sectors 1..
     hold the program; it loads the program to $800 too.

Disk image formats (--format):
  image  raw 532-byte blocks (20 tag bytes, then 512 data bytes) in drive
         block order (record N = the block the drive returns for a read of
         block N), like LOS_Compilation_Base.image: the format of ESProfile,
         IDEFile, Cameo/Aphid, and LisaEm for "*.image" files (default)
  dc42   a 400K Sony floppy disk (Lisa 2/5, Lisa 2/10) as a Disk Copy 4.2
         file: 800 sectors of 512 data bytes and 12 tag bytes (the layout
         written by dc42_build_bootable_disk.py of stepleton/bootloader); for
         LisaEm, or for a real floppy written with a disk copy tool

usage: ./build.py [-o OUTPUT] [--format image|dc42]
                  [--blocks 9728] [--assembler .../assembler/assembler.py]
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
SRC_DIR = PROJECT_DIR / "src"
BUILD_DIR = PROJECT_DIR / "build"
BOOTLOADER_FILE = PROJECT_DIR / "third_party" / "bootloader_hd" / "bootloader_hd.bin"
FLOPPY_BOOTLOADER_FILE = PROJECT_DIR / "third_party" / "bootloader" / "Bootloader_sony_400k.bin"
DEFAULT_ASSEMBLER = Path.home() / "github" / "LisaPascalCrossCompiler" / "assembler" / "assembler.py"

PROGRAM_NAME = "PRAMUTIL"
BLOCK_DATA_SIZE = 512
BLOCK_TAG_SIZE = 20
BLOCKS_5MB_PROFILE = 9728  # 0x2600 blocks: 9728 * 532 = 5,175,296 bytes
BOOTLOADER_MAX_SIZE = 2 * (BLOCK_TAG_SIZE + BLOCK_DATA_SIZE)

# The tag (after the 2 checksum bytes) that marks the last program block. It
# must match the string at "BlockOne" in bootloader_hd.x68, and is not shown.
TAG_FOR_LAST_BLOCK = b" bit.ly/3arucNJ  \x00"
# The boot ROM shows these 18 characters while each program block loads. Only
# A-Z, 0-9, blank and -./? exist in the boot ROM font.
LOADING_MESSAGE = "PRAM UTILITIES"
BOOT_ROM_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -./?")

# Lisa Workshop object file block types (see linker/lisaobj.py of the
# LisaPascalCrossCompiler).
OBJ_MODULE_NAME, OBJ_END_BLOCK, OBJ_ENTRY_POINT, OBJ_CODE_BLOCK, OBJ_EOF_MARK = 0x80, 0x81, 0x82, 0x85, 0x00

# A 400K Sony floppy: 800 sectors of 512 data bytes and 12 tag bytes, stored
# in sector order in a DC42 file (disk type $00 = 400K GCR, format $02).
FLOPPY_SECTORS = 800
FLOPPY_TAG_SIZE = 12
# The tag of sector 0: the boot ROM needs $AA $AA in bytes 4-5.
FLOPPY_BOOT_TAG = b"Booo\xaa\xaaoooot!"
# The tag of the last program sector starts with this; the 2 bytes after it
# are the checksum of the loaded program sectors. It is not shown.
FLOPPY_LAST_TAG = b"Last out!\x00"
# The boot ROM shows these 12 characters while each program sector loads.
FLOPPY_LOADING_MESSAGE = "PRAM UTILS"


def block_checksum(data: bytes) -> bytes:
    """bootloader_hd block checksum: the two's complement of acc, where for each
    big-endian word acc := rol16(acc + word)."""
    acc = 0
    for (word,) in struct.iter_unpack(">H", data):
        acc = (acc + word) & 0xFFFF
        acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
    return struct.pack(">H", (0x10000 - acc) & 0xFFFF)


def assemble(assembler: Path) -> Path:
    """Assemble src/PRAMUTIL.TEXT in build/; return the path of the .OBJ file."""
    if not assembler.is_file():
        sys.exit(
            f"Cannot find the Lisa Workshop assembler at {assembler}.\n"
            "Get https://github.com/TorZidan/LisaPascalCrossCompiler and pass "
            "--assembler <path to assembler/assembler.py> (or set LISA_ASSEMBLER)."
        )
    BUILD_DIR.mkdir(exist_ok=True)
    for source in SRC_DIR.glob("*.TEXT"):
        shutil.copy(source, BUILD_DIR / source.name)
    for old_output in (BUILD_DIR / f"{PROGRAM_NAME}.OBJ", BUILD_DIR / f"{PROGRAM_NAME}.LST"):
        old_output.unlink(missing_ok=True)
    command = [sys.executable, str(assembler), "+P", PROGRAM_NAME, f"{PROGRAM_NAME}.LST", PROGRAM_NAME]
    result = subprocess.run(command, check=False, cwd=BUILD_DIR, capture_output=True, text=True)
    object_file = BUILD_DIR / f"{PROGRAM_NAME}.OBJ"
    if result.returncode != 0 or not object_file.is_file():
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        sys.exit("Assembly failed.")
    summary = [line.strip() for line in result.stdout.splitlines() if "Errors" in line or "Warnings" in line]
    print(f"Assembled {object_file.relative_to(PROJECT_DIR)}: {', '.join(summary)}")
    return object_file


def extract_code(object_file: Path) -> bytes:
    """The code of the single procedure in a Lisa Workshop .OBJ file."""
    data = object_file.read_bytes()
    position = 0
    code = bytearray()
    modules = 0
    while position + 4 <= len(data):
        block_type = data[position]
        size = int.from_bytes(data[position + 1:position + 4], "big")
        body = data[position + 4:position + size]
        if block_type == OBJ_EOF_MARK:
            break
        if block_type == OBJ_MODULE_NAME:
            modules += 1
        elif block_type == OBJ_CODE_BLOCK:
            address = int.from_bytes(body[0:4], "big")
            chunk = body[4:]
            if len(code) < address + len(chunk):
                code.extend(bytes(address + len(chunk) - len(code)))
            code[address:address + len(chunk)] = chunk
        elif block_type not in (OBJ_END_BLOCK, OBJ_ENTRY_POINT):
            sys.exit(
                f"{object_file.name}: unexpected object block type ${block_type:02X} at offset {position}: "
                "the program must be one procedure without external references or relocation."
            )
        if size < 4:
            sys.exit(f"{object_file.name}: bad object block size {size} at offset {position}")
        position += size
    if modules != 1:
        sys.exit(f"{object_file.name}: expected exactly 1 procedure, found {modules}")
    return bytes(code)


def make_blocks(program: bytes, bootloader: bytes, num_blocks: int) -> tuple[list[bytes], list[bytes]]:
    """Tags (20 bytes) and data (512 bytes) of all blocks, in logical order."""
    if len(bootloader) > BOOTLOADER_MAX_SIZE:
        raise ValueError(f"The bootloader has {len(bootloader)} bytes, more than {BOOTLOADER_MAX_SIZE}")
    if bootloader[4:6] != b"\xaa\xaa":
        raise ValueError("The bootloader does not start with a boot block tag (bytes 4-5 must be $AA $AA)")
    bootloader = bootloader.ljust(BOOTLOADER_MAX_SIZE, b"\x00")
    tags = [bootloader[0:20], bootloader[532:552]]
    data = [bootloader[20:532], bootloader[552:1064]]

    program_blocks = -(-len(program) // BLOCK_DATA_SIZE)
    if program_blocks == 0:
        raise ValueError("The program is empty")
    if 2 + program_blocks > num_blocks:
        raise ValueError(f"The program needs {2 + program_blocks} blocks, the disk has {num_blocks}")
    padded = program.ljust(program_blocks * BLOCK_DATA_SIZE, b"\x00")
    message = LOADING_MESSAGE.ljust(18).encode("ascii")[:18]
    for index in range(program_blocks):
        chunk = padded[index * BLOCK_DATA_SIZE:(index + 1) * BLOCK_DATA_SIZE]
        is_last = index == program_blocks - 1
        tags.append(block_checksum(chunk) + (TAG_FOR_LAST_BLOCK if is_last else message))
        data.append(chunk)
    unused = num_blocks - len(data)
    tags.extend([bytes(BLOCK_TAG_SIZE)] * unused)
    data.extend([bytes(BLOCK_DATA_SIZE)] * unused)
    return tags, data


def make_raw_image(tags: list[bytes], data: list[bytes]) -> bytes:
    """Raw 532-byte blocks (tag, then data) in drive block order.

    No interleave: LisaEm's profile.c maps a drive block number with
    deinterleave5() and lib_raw_profile_image.c maps the result with
    interleave5(); the two cancel out, so drive block N is record N of the
    file. (The 5:1 interleave that LisaFileSystemTool.py undoes is applied by
    LOS to its own sector numbers before it asks the drive for a block.)
    """
    return b"".join(tag + block for tag, block in zip(tags, data))


def _dc42_checksum(data: bytes) -> int:
    """Disk Copy 4.2 checksum: for each big-endian word, add, then rotate right by 1 (32 bits)."""
    checksum = 0
    for (word,) in struct.iter_unpack(">H", data):
        checksum = (checksum + word) & 0xFFFFFFFF
        checksum = ((checksum >> 1) | ((checksum & 1) << 31)) & 0xFFFFFFFF
    return checksum


def floppy_program_checksum(data: bytes) -> bytes:
    """The checksum the floppy bootloader checks: for each big-endian word of the
    loaded program sectors, acc := rol16(acc + word) (not complemented)."""
    acc = 0
    for (word,) in struct.iter_unpack(">H", data):
        acc = (acc + word) & 0xFFFF
        acc = ((acc << 1) | (acc >> 15)) & 0xFFFF
    return struct.pack(">H", acc)


def make_floppy_dc42_image(program: bytes, bootloader: bytes) -> bytes:
    """A bootable 400K Sony floppy disk image in Disk Copy 4.2 format.

    Sector 0 holds the bootloader; sectors 1.. hold the program, which the
    bootloader loads to $800. Each sector has a 12-byte tag: the boot tag for
    sector 0, the loading message for the program sectors, and for the last
    program sector "Last out!\\0" plus the checksum of all program sectors.
    """
    if len(bootloader) > BLOCK_DATA_SIZE:
        raise ValueError(f"The floppy bootloader has {len(bootloader)} bytes, more than {BLOCK_DATA_SIZE}")
    program_sectors = -(-len(program) // BLOCK_DATA_SIZE)
    if program_sectors == 0:
        raise ValueError("The program is empty")
    if 1 + program_sectors > FLOPPY_SECTORS:
        raise ValueError(f"The program needs {1 + program_sectors} sectors, a 400K floppy has {FLOPPY_SECTORS}")
    loaded = program.ljust(program_sectors * BLOCK_DATA_SIZE, b"\x00")
    data = (bootloader.ljust(BLOCK_DATA_SIZE, b"\x00") + loaded).ljust(FLOPPY_SECTORS * BLOCK_DATA_SIZE, b"\x00")
    message = FLOPPY_LOADING_MESSAGE.ljust(FLOPPY_TAG_SIZE).encode("ascii")[:FLOPPY_TAG_SIZE]
    tags = FLOPPY_BOOT_TAG + message * (program_sectors - 1) + FLOPPY_LAST_TAG + floppy_program_checksum(loaded)
    tags = tags.ljust(FLOPPY_SECTORS * FLOPPY_TAG_SIZE, b"\x00")
    header = (
        struct.pack("64p", b"-not a Macintosh disk-")
        + struct.pack(">IIII", len(data), len(tags), _dc42_checksum(data), _dc42_checksum(tags[12:]))
        + b"\x00\x02\x01\x00"  # disk type: 400K GCR; format: single-sided; magic
    )
    return header + data + tags


def default_output_name(image_format: str, blocks: int) -> str:
    """PramUtils-ProFile-5MB.image (or -10MB, or -<N>blocks), or PramUtils-Floppy-400k.dc42."""
    if image_format == "dc42":
        return "PramUtils-Floppy-400k.dc42"
    size = {BLOCKS_5MB_PROFILE: "5MB", 2 * BLOCKS_5MB_PROFILE: "10MB"}.get(blocks, f"{blocks}blocks")
    return f"PramUtils-ProFile-{size}.image"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the bootable Lisa PRAM Utilities disk image.")
    parser.add_argument("-o", "--output", type=Path, help="output file (default: build/PramUtils-ProFile-5MB.image, or for dc42"
                             " build/PramUtils-Floppy-400k.dc42)")
    parser.add_argument("-f", "--format", choices=("image", "dc42"), default="image",
                        help="ProFile: raw .image in drive block order (default); or dc42: a 400K Sony floppy")
    parser.add_argument("-k", "--blocks", type=int, default=BLOCKS_5MB_PROFILE,
                        help=f"ProFile only: number of blocks (default {BLOCKS_5MB_PROFILE}: a 5 MB ProFile)")
    parser.add_argument("--assembler", type=Path,
                        default=Path(os.environ.get("LISA_ASSEMBLER", DEFAULT_ASSEMBLER)),
                        help="path of assembler/assembler.py of the LisaPascalCrossCompiler")
    args = parser.parse_args()

    for message in (LOADING_MESSAGE, FLOPPY_LOADING_MESSAGE):
        if any(ch not in BOOT_ROM_CHARS for ch in message):
            sys.exit(f"The loading message {message!r} has characters that the boot ROM cannot show")

    subprocess.run([sys.executable, str(PROJECT_DIR / "tools" / "make_font.py")], check=True)
    object_file = assemble(args.assembler)
    program = extract_code(object_file)
    binary_file = BUILD_DIR / f"{PROGRAM_NAME}.BIN"
    binary_file.write_bytes(program)
    print(f"Program: {len(program)} bytes ({-(-len(program) // BLOCK_DATA_SIZE)} blocks), loaded at $800: "
          f"{binary_file.relative_to(PROJECT_DIR)}")

    if args.format == "image":
        tags, data = make_blocks(program, BOOTLOADER_FILE.read_bytes(), args.blocks)
        image = make_raw_image(tags, data)
        what = f"a {args.blocks}-block ProFile"
    else:
        image = make_floppy_dc42_image(program, FLOPPY_BOOTLOADER_FILE.read_bytes())
        what = "a 400K Sony floppy, Disk Copy 4.2"
    output = args.output or BUILD_DIR / default_output_name(args.format, args.blocks)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(image)
    print(f"Wrote {output} ({len(image):,} bytes, {what})")


if __name__ == "__main__":
    main()
