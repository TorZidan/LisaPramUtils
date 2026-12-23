# Lisa PRAM Utilities

The Apple Lisa vintage computer has 64 bytes of parameter memory (PRAM). 
It contains various machine settings
(see below). Typically they can be edited and saved in the PRAM using the Preferences LOS desktop app.
As long as the Lisa is plugged into a power outlet, the PRAM persists shutdowns and reboots.

This tool is a stand-alone "PRAM tester and configuration tool" for the Apple Lisa. It boots from a
ProFile hard disk image (ESProfile, IDEFile, Cameo/Aphid, X/ProFile, LisaEm) or from a
400K floppy, shows the 64 bytes of the Lisa's parameter memory (PRAM),
and offers five choices:

1. **PRAM Test**: saves the 64 PRAM bytes in RAM, writes `$00` to all of them and reads
   them back, does the same with `$FF`, with a different value in each byte, and with the
   inverse of those values, then restores the PRAM from the saved copy and reads it back.
   After a failure it names the RAM chip and the bad bits, see
   [What the PRAM Test finds](#what-the-pram-test-finds).
2. **Full 1 KB static RAM test (it includes the PRAM)**: the same test for the whole static RAM that the PRAM is a
   part of, and that the floppy disk controller uses, see
   [The full 1 KB static RAM test](#the-full-1-kb-static-ram-test).
3. **Fix checksum**: computes the right checksum word and writes it to PRAM bytes 62-63
   (only those two bytes), then reads the PRAM back and checks it. When the checksum is
   already right, the menu says "(not necessary, checksum is OK)" and the choice writes
   nothing. The checksum alone does not make the PRAM valid for LOS 3.x, which also needs
   version 4; the program then says so.
4. **LOS 3.x utils**: a submenu. When LOS 3.x would reject the PRAM (a wrong checksum or
   a version other than 4), it says so at the top, with the checksum result and the
   version, and points to option 1.
   1. **Write good default values for LOS 3.x**: the values that LOS 3.x itself uses for
      a PRAM it cannot read (`DEFAULTPM` in `SOURCE-STARTUP.TEXT`: contrast 6, dimmed
      contrast 4, beep volume 3, dims after 2 minutes, double-click 4, mouse on, scaling
      off, short memory test, key repeat 400/100 ms), but starting up from `#11` and with
      a Profile at `#11` in the device list: `DEFAULTPM` leaves the list empty, and a
      valid PRAM without that entry makes a ProFile on the built-in parallel port fail to
      boot with error 10738. The time stamp is the old one plus 1, so LOS 3.x copies the
      new PRAM to its boot disk at the next boot. It shows the values and writes all 64
      bytes only after you type `Y`. A ProFile on a 2-port card needs option 3 afterwards.
   2. **Decode LOS 3.x Preferences from PRAM**: the
      settings in PRAM bytes 4-8 (startup device, memory test, contrast, dimmed contrast,
      dim delay, beep volume, mouse, double-click delay, key repeat), MemLoss, the time
      stamp, and the device list with the position, driver and port of each entry. With a
      PRAM version other than 4 it decodes the bytes anyway, with a warning. The
      layout comes from `pmem` in `SOURCE-STARTUP.TEXT`, the meanings from LOS
      (`FADECONERT`, `SET_PREFERENCES`) and Preferences (`APPW/PREFMAIN`).
   3. **Assign all parallel ports in LOS 3.x to ProFile**:
      the PRAM counterpart of LisaFileSystemTool's `change-boot-id all-parallel`. It makes
      sure the device list has the Profile driver at `#11` (the built-in parallel port), and
      for expansion slots 1-3 the 2 Port Card at `#N` and the Profile at `#N#1` and `#N#2`.
      A parallel port with another device (e.g. a printer) gets the Profile driver; a slot
      with another card (e.g. a Priam card) is skipped; all other entries are kept. It lists
      the changes and writes them only after you type `Y`: the new device list, CDcount, a
      time stamp one higher (so LOS 3.x copies the new PRAM to its boot disk at the next
      boot) and the checksum (PRAM bytes 2-3 and 9-63; bytes 4-8 are never written). It
      needs version 4 and a right checksum (choice 3 of the main menu fixes the checksum).
   4. **Back to the main menu**.

   After choice 1, 2 or 3, a key returns to this submenu.
5. **Shutdown**: switches the Lisa off.


![The PRAM Test, on a real Lisa](docs/pram_test_on_real_lisa.jpg)

(The PRAM Test, on a real Lisa)


![The PRAM Test, run in the test emulator](docs/pram_test.png)

![The full 1 KB static RAM test, run in the test emulator](docs/ram_test.png)

(The screenshots come from the test emulator, see [Tests](#tests).)

## How to use it

* In the **LisaEm** emulator: attach `PramUtils-ProFile-5MB.image` as a ProFile and boot from it; or insert
  the floppy `PramUtils-Floppy-400k.dc42` (made with `./build.py --format dc42`) and boot from
  the floppy drive.
* On a real Lisa that uses a **ESProfile, Cameo/Aphid, IDEFile** ProFile hardware emulator: copy `PramUtils-ProFile-5MB.image` to the device's card,
  the way you would any other `.image` file.
* On a real Lisa with **A real floppy**: write `PramUtils-Floppy-400k.dc42` (a 400K Sony disk in Disk Copy 4.2
  format) to a 400K 3.5" disk with a Disk Copy 4.2-compatible tool, for a Lisa 2/5 or
  Lisa 2/10 with the Sony drive.

The image boots from any parallel port: the built-in one (the external port of a Lisa
2/5, the internal port of a Lisa 2/10) and either port of a 2-port parallel card in any
expansion slot. It does not depend on the PRAM device configuration that LOS needs
(see PRAM.md, boot error 10738).

The screen shows the PRAM as a hex dump, its version word and checksum word, and the
result of the checksum test. (LOS 3.x takes the PRAM as valid only with a right checksum
and version 4, its format; otherwise it loads the PRAM from its boot disk.) From the version word it
also names the systems that likely wrote the PRAM last: version 2 for LOS 1.0, LOS 2.0
or MacWorks XL 3.0, version 4 for LOS 3.0 or 3.1. This is a hint, not proof: a system
rewrites the PRAM only when the user changes a setting or when it finds the PRAM invalid
at boot (LOS 1.0 booted after LOS 2.0 leaves LOS 2.0's PRAM as it is). Type `1` to `4`
(the main keys or the keypad). Choice 5, or the Lisa's power button (while the menu waits
for a key), switches the Lisa off, the way LOS does it (`PowerDown` in `libhw-MACHINE`):
it sends the COPS command `$21` (power off, timer off, clock on), using the handshake of
`COPSCMD` in `LIBHW-DRIVERS`. The COPS reports the power button as the bytes `$80 $FB`.

The PRAM Test leaves the PRAM as it found it, unless the PRAM is faulty: then it shows
which bytes it could not restore. Do not switch the Lisa off during the test (it takes a
fraction of a second): the PRAM would be left with test values, which is an invalid
PRAM, and LOS would load the PRAM from the snapshot on its boot volume at the next boot.

**LisaEm:** turn off *Boot ROM speedup hacks* in the LisaEm preferences (config key
`cheatromtests`) before running the PRAM Test or the full
static RAM test, and restart the emulated Lisa. With it on (the default), LisaEm clears bit 6 of every
byte written to `$FCC18D` (PRAM offset `$06`, the boot ROM's memory-test setting) when
the boot ROM is version F or later (`lisa_wb_Oxc000_flopmem()` in `memory.c`). The `$FF`
step then fails with "the first at offset $06: read $BF, expected $FF", the step with the
inverse values fails too, and the test blames bit 6. (The full test shows this byte as
offset `$00C6`.) This comes from LisaEm, not from the PRAM: a real Lisa passes both tests.

A failing test shows the number of wrong bytes, and the first one:

```
  Writing $FF to all PRAM bytes and reading back .. FAILED
      64 byte(s) wrong, the first at offset $00: read $0F, expected $FF
```

### What the PRAM Test finds

The PRAM is in two static RAM chips (type 2114 or 444C, 4 data bits each) on the I/O
board. On the Lisa 2/5 I/O board, **U1B** holds bits 0-3 of every byte and **U2B** holds
bits 4-7 (sheet "Floppy Disk Controller" of the
[schematic](https://github.com/alexthecat123/Lisa-PCBs/blob/main/2-5%20I-O%20Board%20Schematic.pdf)
in alexthecat123's Lisa-PCBs). On another I/O board, such as the one of the Lisa 2/10, the
chips may have other positions: look up which one holds which bits. After a failure, the test prints a line
for each chip that failed:

| Message | Meaning |
|---------|---------|
| `bad data bit(s) 0 2` | these bits were wrong in the `$00` or `$FF` step: a bad chip, or a bad connection of its data lines |
| `no effect of address bit(s) 3` | bytes whose offsets differ only in this bit share one cell: an address line of the chip is stuck or not connected |
| `shorted lines or bad chip, wrong bit(s) 1 5` | only the steps with different values (or the restore) failed, in another way: for example two data lines or two address lines shorted together |

Bit 0 is the lowest bit. Address bit N of a PRAM offset is bit N+1 of the 68000 address,
because the PRAM uses only odd addresses. On the Lisa 2/5 board, these are the chip pins
to check:

| Data bit | Pin | | Address bit | Pin of both chips |
|----------|-----|-|-------------|-------------------|
| 0 (U1B), 4 (U2B) | 14 | | 0 | 5 |
| 1 (U1B), 5 (U2B) | 13 | | 1 | 6 |
| 2 (U1B), 6 (U2B) | 12 | | 2 | 7 |
| 3 (U1B), 7 (U2B) | 11 | | 3 | 4 |
| | | | 4 | 3 |
| | | | 5 | 2 |

When both chips fail, first check what they
share (power, address and control lines): two bad chips are less likely. The messages are
a hint where to look, not proof that a chip is bad.

The steps with different values are needed for the address lines: when all bytes hold the
same value, a byte that lands in the wrong cell goes unnoticed.

**Not tested:** the 64 bytes are only a part of these chips, which hold 1 KB together, so
the PRAM Test covers 6 of their 10 address lines and 1/16 of their cells. The next test
covers all of them.

### The full 1 KB static RAM test

This test does the same steps, with the same messages, for all 1024 bytes at the odd
addresses `$FCC001`..`$FCC7FF`. The offsets and address bits it shows count from
`$FCC001`: the PRAM is at offsets `$C0`-`$FF`. Address bits 6, 7, 8 and 9 are pins 1, 17,
16 and 15 of both chips on the Lisa 2/5 board.

The floppy disk controller (a 6504 processor) keeps its variables, its stack and its sector
buffer in this RAM, so it must not run during the test:

1. The command `$88` makes the controller wait in its ROM, where it only reads the byte at
   offset 0.
2. The program saves the 1024 bytes, tests them, and restores them.
3. The values `$69` and `$96` at offset 0 make the controller start again, as after a
   reset. It clears its variables, but not the PRAM. The program waits until the
   controller has set its ROM version (offset `$18`) again; this takes a few seconds.

This follows the [source code of I/O ROM 88](http://bitsavers.trailing-edge.com/bits/Apple/Lisa/firmware/)
(`WaitRom` and `Restart`); the I/O ROMs A8 (Lisa 2) and 40 (Lisa 1) have the same code.

* If the controller does not take the command (`NO ANSWER`, after about 10 seconds),
  nothing is tested. Very bad static RAM can be the cause: the controller needs it to run.
  The PRAM Test does not need the controller.
* If the controller does not start again (`NO ANSWER` at that step), switch the Lisa off before you use a floppy disk.
  LisaEm always shows `NO ANSWER` here, because it does not emulate the restart; this does
  not count as a failure.
* As with the PRAM Test, do not switch the Lisa off during the test: the PRAM would be lost.

This test passes on a real Lisa. In LisaEm, first turn off *Boot ROM speedup hacks*, see
[How to use it](#how-to-use-it).

## PRAM layout

The PRAM lives at the odd addresses `$FCC181`..`$FCC1FF` of the I/O
board's shared memory (`INIT_READ_PM`/`INIT_WRITE_PM` in `source-STARASM2.TEXT`). This
shared memory is 1 KB of static RAM at the odd addresses `$FCC001`..`$FCC7FF`, which the
68000 shares with the floppy disk controller (a 6504 processor). The controller uses the
rest of it for its commands, variables, stack and sector buffer, but does not access the
PRAM part (Lisa Hardware Manual, September 1982, sections 2.5.1 and 6.3.1).

The PRAM layout (`pmem` in `SOURCE-STARTUP.TEXT`):

| PRAM offset | Field |
|-------------|-------|
| 0-1 | `Version` (4 for LOS 3.x; LOS 1.x/2.x use version 2; it uses no `DevConfig`) |
| 2-3 | `TimeStamp` |
| 4-8 | `BootVol` (high nibble of byte 4), contrast, beep volume, mouse, repeat-rate, ... settings |
| 9 | `CDcount`: the number of device entries |
| 10-59 | `DevConfig`: the packed device entries (this is what we are interested in), unused bytes are `0xFF` |
| 60-61 | `MemLoss` |
| 62-63 | `Checksum`: over the 32 big-endian words, `acc = rol16(acc + word)` must end up 0 (boot ROM routine at `$FE00BC`; verified on ~60 disk images) |

## How it boots

The image is not an LOS volume; it holds just a bootloader and the program:

| Blocks | Contents |
|--------|----------|
| 0-1 | Tom Stepleton's [`bootloader_hd`](https://codeberg.org/stepleton/bootloader_hd) (public domain), unchanged |
| 2-27 (for the current program size) | the program, 512 bytes per block; each block tag holds a checksum and the text `PRAM UTILITIES`, which the boot ROM shows while the block loads; the last block's tag marks the end |
| the rest | zeros |

The boot ROM loads block 0 to `$20000` and runs it (it needs `$AA $AA` in bytes 4-5 of
the block tag). The bootloader finds the boot port from the boot device byte at `$1B3`,
loads the program to `$800`, checks each block's checksum, and jumps to `$800`.

This was chosen over the LOS boot process (boot block, `SYSTEM.LLD`, `SYSTEM.OS`), which
needs a whole LOS file system. `bootloader_hd` is the ProFile sibling of the floppy
bootloader `stepleton/bootloader`, and the one the Cameo/Aphid Selector uses.

The floppy image (`--format dc42`) uses that floppy bootloader instead
([`stepleton/bootloader`](https://codeberg.org/stepleton/bootloader), its 400K Sony
build, public domain, unchanged). It is a 400K Sony disk in Disk Copy 4.2 format: 800
sectors of 512 data bytes and **12 tag bytes**, in sector order, disk type `$00` (400K
GCR), format `$02` (single-sided):

| Sectors | Contents |
|---------|----------|
| 0 | the bootloader; tag `Booo $AA $AA oooot!` (the boot ROM needs `$AA $AA` in tag bytes 4-5) |
| 1-26 (for the current program size) | the program; each tag holds `PRAM UTILS`, which the boot ROM shows while the sector loads; the last tag is `Last out!` `$00` and the checksum of all program sectors (for each word, `acc := rol16(acc + word)`) |
| the rest | zeros |

The boot ROM loads sector 0 and runs it; the bootloader loads sectors 1.. to `$800`
until it finds the `Last out!` tag, checks the checksum, and jumps to `$800`.

The `.image` format is the one of `LOS_Compilation_Base.image`: 532-byte blocks (20 tag
bytes, then 512 data bytes), record N holding the block the drive returns for a read of
block N. There is no interleave at this level: LisaEm's `profile.c` maps a block number
with `deinterleave5()` and `lib_raw_profile_image.c` maps it back with `interleave5()`.
The 5:1 interleave that LisaFileSystemTool undoes is applied by LOS to its own sector
numbers, before it asks the drive for a block.

## The source code

`src/PRAMUTIL.TEXT` is written for the Lisa Workshop 68000 Assembler (the syntax of the
LOS sources), and is assembled with the Python version of that assembler from
[LisaPascalCrossCompiler](https://github.com/TorZidan/LisaPascalCrossCompiler). It is one
procedure with only PC-relative references, so it runs at any address.

* **PRAM**: 64 bytes at the odd addresses `$FCC181`, `$FCC183`, ... `$FCC1FF`, accessed one
  byte at a time (LOS uses `MOVEP.L`, `INIT_READ_PM`/`INIT_WRITE_PM` in `source-STARASM2`).
* **Checksum test**: for the 32 big-endian words, `acc := rol16(acc + word)`; the checksum
  is right if `acc` ends up 0 (LOS `VERIFY_CKSUM`, boot ROM at `$FE00BC`).
* **Screen**: 90 x 36 characters of the 8 x 9 "Lisa Console" font of Tom Stepleton's
  [`lisa_io`](https://codeberg.org/stepleton/lisa_io) (public domain), drawn into the video
  memory, which is the last 32 KB of RAM (end of RAM from the boot ROM's `$2A8`).
* **Screen layout**: the top text row stays empty, and so does the first column of every
  row: the text starts at row 1, column 1.
* **Keyboard**: polls the keyboard VIA at `$FCDD81` (interrupt flag register bit 1, then
  output register A) and decodes the COPS bytes: key downs with the US key map of
  `lisa_io`; key ups, mouse moves and COPS reports are skipped.
* Interrupts are off the whole time (`ORI #$0700,SR`), and the program has its own stack.

## How to build it

The prebuilt disk images in [How to use it](#how-to-use-it) are everything you need.
Still, if you want to get your hands dirty, here is how the sausage is made.

Needs Python 3.9+ and the
[LisaPascalCrossCompiler](https://github.com/TorZidan/LisaPascalCrossCompiler) checkout
(standard library only, nothing to install). By default the assembler is expected at
`../LisaPascalCrossCompiler/assembler/assembler.py` (next to this repo's folder); set `LISA_ASSEMBLER` or pass
`--assembler` otherwise.

```sh
export LISA_ASSEMBLER=../LisaPascalCrossCompiler/assembler/assembler.py   # path to assembler.py
./build.py                    # -> build/PramUtils-ProFile-5MB.image (5 MB ProFile, raw .image)
./build.py --format dc42      # -> build/PramUtils-Floppy-400k.dc42 (400K Sony floppy, Disk Copy 4.2)
./build.py -k 19456           # -> build/PramUtils-ProFile-10MB.image (10 MB ProFile)
./build.py -o my.image        # any output file name
```

The build writes to `build/`: `PRAMUTIL.OBJ` (the Workshop object file), `PRAMUTIL.LST`
(the listing, with addresses relative to `$800`), `PRAMUTIL.BIN` (the code bytes, loaded
at `$800`), and the disk image. `src/FONT.TEXT` is generated by `tools/make_font.py`.

## Tests

```sh
python3 tests/test_pramutil.py -v
```

* **Image tests**: bootloader blocks, program blocks with their checksums and tags, the
  last-block tag, the raw `.image` block order (LisaEm's two block mappings cancel out),
  and the 400K floppy DC42 layout (header, checksums, boot tag, `Last out!` tag and its
  checksum).
* **Program tests**: `tests/m68k_mini.py` is a small 68000 interpreter (just the
  instructions this program uses; odd-address word accesses fail, as on a real 68000)
  with a model of the Lisa's RAM, PRAM and keyboard COPS. The tests run `PRAMUTIL.BIN`,
  type keys (with mouse and clock bytes mixed in), and read the screen back as text with
  the font. They cover: the main screen with a valid PRAM, an all-zero PRAM and a bad
  checksum; the empty top row and left margin on every screen; a passing PRAM Test that restores the PRAM (and the exact sequence of PRAM
  writes); a PRAM with 4-bit cells; a stuck bit that also breaks the restore; address bits
  without effect, in one RAM chip or both; shorted data and address lines;
  the full static RAM test with a model of the floppy disk controller (a passing test, address
  faults, bad cells, and a controller that does not answer or does not restart); Fix checksum (with
  the checksum already right, a wrong checksum, and a version-2 PRAM);
  the main menu and the LOS 3.x utils submenu, also with a version-2 PRAM and its
  note for an invalid PRAM; writing the defaults (and cancelling it); decoding the LOS 3.1 Preferences and device
  list; assigning the parallel ports (adds, a replaced printer, a skipped Priam card,
  cancel, a wrong checksum, and the same result as LisaFileSystemTool's
  `change-boot-id all-parallel`); Shutdown by choice 5 and by the power button (the COPS command `$21`, with LisaEm's
  CRDY behaviour); and ignored keys.

`tools/screenshot.py` runs the program the same way and makes the program screenshots in
`docs/` (`main_screen.png`, `pram_test.png`, `ram_test.png`, `los3_utils_menu.png`, `los3_defaults.png`,
`los3_preferences.png`, `assign_parallel_ports.png`); run it after changing what the
program shows. Each comes from a sample PRAM and the keys typed, listed in `SCREENSHOTS`
in the script. `tools/screenshot.py [--pram sample|los31|los2] OUT.png [KEY ...]` makes a
single one. These show what the program draws: the other PNGs in `docs/` are screenshots
of LisaEm.

The PRAM Test and the full static RAM test were also run on a real Lisa, where both pass, and
in LisaEm (see the note on *Boot ROM speedup hacks* in [How to use it](#how-to-use-it)).

## Files

| Path | What |
|------|------|
| `src/PRAMUTIL.TEXT` | the program (Lisa Workshop assembler) |
| `src/FONT.TEXT` | generated font data (`tools/make_font.py`) |
| `build.py` | assembles the program, builds the disk image |
| `tools/make_font.py` | `.BYTE` font data from `third_party/lisa_io/font_Lisa_Console.x68` |
| `tools/screenshot.py` | makes the program screenshots in `docs/` with the test emulator |
| `tests/test_pramutil.py` | the tests |
| `tests/m68k_mini.py` | the small 68000 interpreter used by the tests |
| `third_party/bootloader/` | `Bootloader_sony_400k.bin`: the 400K Sony floppy bootloader of stepleton/bootloader on Codeberg (commit `a070bbb`; identical to the copy built into its `dc42_build_bootable_disk.py`), and its UNLICENSE |
| `third_party/bootloader_hd/` | `bootloader_hd.bin`: the bootloader binary built into `build_bootable_disk_image.py` of stepleton/bootloader_hd on Codeberg (commit `456755a`, the 30 March 2020 release), and its LICENSE (Unlicense) |
| `third_party/lisa_io/` | `font_Lisa_Console.x68` from stepleton/lisa_io on Codeberg (commit `b600666`), and its LICENSE (Unlicense) |

## Related: PRAM.md and the `change-boot-id` command of LisaFileSystemTool

[PRAM.md](https://github.com/TorZidan/LisaFileSystemTool/blob/main/PRAM.md), part of the
[LisaFileSystemTool](https://github.com/TorZidan/LisaFileSystemTool) project, explains
why a LOS 3.x disk image often
boots only from the position where it was set up: if moved to another position (e.g. from
the internal disk of a Lisa 2/10 to a ProFile on the parallel port of a Lisa 2/5, or to a
port of a 2-port card), it fails with boot error 10738. It also describes that project's
`change-boot-id` command, which fixes this on the disk image, from a modern computer: LOS
3.x keeps a copy (a "snapshot") of the PRAM in the MDDF sector of its boot volume, and
`change-boot-id` adds the device entries for the new boot position to that copy. LOS
loads the copy into the PRAM when the PRAM of the machine is invalid.

The two tools work on the two sides of the same problem. Use `change-boot-id` when the
Lisa cannot boot LOS from the disk image yet, when you prepare an image for another Lisa
or another boot position, or when the machine's PRAM is invalid anyway. Use Lisa
PRAM Utilities when the machine has a valid PRAM, which has priority over the copy on
the disk, and you need to see, test or change that PRAM itself: for example to check
that the PRAM keeps its contents (PRAM Test), to repair a PRAM that LOS rejects (Fix
checksum, or Write good default values), or to add the ProFile entries right in the
machine's PRAM (Assign all parallel ports).

## Disclaimer

I used AI in this project, to write most of the code and parts of this doc.

## License

Published under the GNU General Public License v3.0.
