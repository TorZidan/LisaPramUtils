# Third-party files

The files in this folder were written by Tom Stepleton and are in the public domain:
each project is released under the [Unlicense](https://unlicense.org), and its license
file is next to the files taken from it. None of the files is modified;
`bootloader_hd.bin` is the binary that its project builds into its own Python script,
written out as a file.

## `bootloader_hd/`: the ProFile bootloader

From [stepleton/bootloader_hd](https://codeberg.org/stepleton/bootloader_hd) on Codeberg, commit
`456755a30ae7a1f1ee508d1108ef5c7ced99aed4` (21 January 2024; the bootloader is the
release of 30 March 2020).

| File | Where it comes from |
|------|---------------------|
| `bootloader_hd.bin` | The bootloader binary (834 bytes) built into `build_bootable_disk_image.py` of that repository, as the base64 string `_BUILT_IN_BOOTLOADER`, decoded. Its source is `bootloader_hd.x68` there. |
| `LICENSE` | `LICENSE` of that repository (the Unlicense). |

`build.py` puts it into blocks 0 and 1 of the ProFile image (`--format image`). It boots
from any parallel port and loads the program from block 2 onwards to `$800`.

## `bootloader/`: the 400K Sony floppy bootloader

From [stepleton/bootloader](https://codeberg.org/stepleton/bootloader) on Codeberg, commit
`a070bbba867bf9a8913a8392eb7583107bbaeb61` (2 January 2026; the same change as commit
`b60eb41` on GitHub, where the file was first taken from, and the same file).

| File | Where it comes from |
|------|---------------------|
| `Bootloader_sony_400k.bin` | `Bootloader_sony_400k.bin` of that repository (288 bytes), unchanged. It is identical to the `sony_400k` bootloader built into `dc42_build_bootable_disk.py` there. Its source is `Bootloader.X68` there. |
| `UNLICENSE` | `UNLICENSE` of that repository. |

`build.py` puts it into sector 0 of the floppy image (`--format dc42`). It loads the
program from sector 1 onwards to `$800`.

## `lisa_io/`: the screen font

From [stepleton/lisa_io](https://codeberg.org/stepleton/lisa_io) on Codeberg, commit
`b60066680952d2af2e7fc2cd375365754701ce78` (22 December 2026). Compared with the
copy taken before (GitHub, commit `3503901`, 13 February 2021), only comments and a
new macro changed in this file; the glyphs, and so `src/FONT.TEXT`, are the same.

| File | Where it comes from |
|------|---------------------|
| `font_Lisa_Console.x68` | `font_Lisa_Console.x68` of that repository, unchanged: the 8 x 9 pixel "Lisa Console" font, 256 glyphs, as EASy68K `DC.B` lines. |
| `LICENSE` | `LICENSE` of that repository (the Unlicense). |

`tools/make_font.py` turns the glyphs `$20`..`$7E` into `src/FONT.TEXT` (Lisa Workshop
`.BYTE` lines). The key map in `src/PRAMUTIL.TEXT` (`KEYMAP`) also comes from this
project (the US key map in `lisa_console_kbmouse.x68`, unchanged in that commit), copied there as `.BYTE` lines.

## Checksums

SHA-256 of the files as taken:

```
30a14a2133a4cbf76ab255af156f05a5d1a182b0576b19eb2d8cb252d8eef095  bootloader_hd/bootloader_hd.bin
cd79329d867f27e29575d5865ed623af740ee102d1a4f241a79c83914416464d  bootloader/Bootloader_sony_400k.bin
b606c82b98f07d4aaea6e0c78181d9782416f3d15698bbb7f8b1304c9e0fbcb9  lisa_io/font_Lisa_Console.x68
```
