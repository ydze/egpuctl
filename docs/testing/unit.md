# The unit tests

The unit tests in C, in `tests/unit`: a CTest test for each part of egpuctl that reads or builds values, texts or files, calling its functions directly.
They run nothing outside themselves, so they run directly, outside the fake system.

## Each test

- `args`: the argument grammar, `args_parse()` on every command, action and option and every error, and `args_show()`.
- `egpu`: `egpu_parse_path()` on the paths realpath() gives, and `egpu_join()`; the `discover` check finds the eGPU itself.
- `files`: reading, searching, writing and removing files in a scratch folder: every byte, the 64 KiB limit, a text across the 4 KiB chunks, links followed when read and replaced when written, permissions whatever the umask, kept times, and failures that leave nothing behind.
- `grub`: the GRUB file's search and edits, which do what grep, sed and awk do, with the results those commands gave.
- `host`: the checks of the command line and the block file, and prepare's comparison, byte for byte, where even one NUL byte or line break too many or too few counts, for the softdep file too, whose name must sort before `modules.softdep` and `nvidia-utils.conf`.
    - And `host_parse_depends()` on what the user's computer's modprobe printed on Nov 28 (`docs/hardware/program-readings.md`) and on every kind of line: each module by its file's name, dashes and the parts after the first dot, `builtin`, install lines that aren't `/bin/false`, lines kmod doesn't print, empty ones, a loaded module after one it can't judge, and only LENGTH bytes read.
- `json`: the writer: members of every kind, escapes, nesting, the longest line that fits and one a byte longer, and members where they can't go.
    - And the reader, which takes exactly what the writer writes and reads back every byte the writer can be given.
- `kmsg`: kernel log records' first lines taken apart, and the scanner fed logs up to 2 KiB in pieces of every size and split at every byte, and longer ones in pieces of a few sizes and split around their line breaks.
    - The first record with the text, in whole seconds; the text in a dictionary line, in a line that isn't a record or across two lines, which don't count.
    - NUL bytes, a last line without its line break, and lines longer than any record.
- `nvidia`: nvidia-smi's output, and the driver's list of clocks, `nvidia_lowest_clocks()`.
    - The user's computer's list, over 16 KB; the lowest pair wherever it is; a lower graphics clock with a higher memory clock before and after it; leading zeros, 1 and NVIDIA_CLOCK_MAX, 0 refused.
    - An empty list, a cut one, and lines it can't read, by the offset of the first.
- `pcie`: register values and masks, the register constants against libpci's, the words for every value of every field, masked writes and setpci's notation.
- `record`: the three records of `docs/interface/lock-record.md` and `docs/interface/clock-record.md`.
    - The lock record: every member, its type and range and what comes together; the writer, record.h's line byte for byte; records with and without the GPU's members and the lock's read back as written, any byte of their text too, and a text of the longest length made only of characters that need escapes.
    - The clock record the same way: every member, the pair only for `low` and together, the writer byte for byte, round trips, and never read as a lock record.
    - The unlock's record: the writer byte for byte, whatever GEN and CLOCKS hold, a round trip, every member needed, neither GEN nor CLOCKS with it, `ok` false refused, `action` only `"lock"` or `"unlock"` and once, and a lock's record with `"action":"lock"` and without.
- `sysfs`: reading a small file, never through a link or a FIFO; what is at a path; the parsers of sysfs values; and `sysfs_write()`: the value replaces what was there whole; never through a link, into a folder or a FIFO, and never a new file; a write that stops partway, at a file size limit, fails.

## The tray's

Its state logic replays event sequences: a box start-up with two drops, a replug while locked, nvidia-smi going quiet.
