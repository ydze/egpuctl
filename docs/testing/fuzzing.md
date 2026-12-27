# Fuzzing

The fuzz targets in `tests/fuzz`, for the argument grammar, every text parser and the register reader (C5); each target is in `docs/testing/fuzz-targets.md`.
A step that changes a parser, or the register reader, also runs `./tools/fuzz.sh`.

## Two builds

- In every build but the fuzz preset's `replay.c` gives each target a `main()`, and CTest's `fuzz` (`check_fuzz.py`) runs it on its seeds and on a fixed series of inputs made from them.
- The series: bits flipped, bytes changed, put in or taken out, a part repeated, the input cut short or its end replaced by another seed's, each input in a buffer of exactly its size.
- The test runs every target on its 151 seeds and on 665,000 inputs made from them, side by side, `fuzz_pcie` on its fake system: about 3 s.
- A target that fails shows the input it failed on, and `--save` writes it to a file; it leaves no core dump.
- In the fuzz preset each target is a libFuzzer program: `./tools/fuzz.sh [SECONDS]` runs them all side by side for SECONDS, 60 by default, each from its seeds and the corpus earlier runs kept in `build/fuzz/corpus/NAME`.
- Their logs go to `build/logs/fuzz-NAME.log`, the inputs they fail on to `build/fuzz/crashes`.

## The seeds

From the reference (`seeds.py`):

- Its command lines, `clock`'s and `link --unlock`'s among them; sysfs values and paths; lock records, the unlock's records and clock records.
- nvidia-smi's answers and the user's computer's list of clocks in several forms.
- `/proc/cmdline`, the block file, the softdep file and what the fake modprobe's `--show-depends` prints for each module with the driver 620's softdeps and with the softdep file.
- The GRUB file and menu, the kernel log and the eGPU path's configuration spaces.

And a few at the limits egpuctl keeps (C2):

- An argument one character longer than egpuctl shows, a path of as many devices as egpuctl keeps (`EGPU_PATH_MAX`, 315) and one of 316, the longest string the JSON reader keeps.
- A kernel log line of `KMSG_LINE_SIZE` bytes and one longer.
- A GRUB file over three of the menu search's chunks, in lines that don't repeat, so what straddles the end of a chunk is found there or nowhere.
- A list of clocks over 64 KiB and one just within it.
