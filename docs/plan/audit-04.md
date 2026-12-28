# Audit batch 4: the lock, the link and the clocks

Terminology, as `docs/plan/audit.md` says; places for W1 to W43 went to the files of batches 1 to 3.

- [x] `egpuctl/src/`: `lock.c`, `link.c`, `clock.c`, `nvidia.c`, `kmsg.c`, `signals.c`, `runlock.c`, each with its header
- [x] `tests/unit/`: `test_kmsg.c`, `test_nvidia.c`
- [x] `tests/fuzz/`: `fuzz_kmsg.c`, `fuzz_nvidia.c`

## Clashes

Each was seen in the code or its comments; a text's macro is named without its `TXT_`.

| ID | What clashes | Names or meanings, with their places | Proposed |
| --- | --- | --- | --- |
| W44 | The GPU answering on the bus | "answers": every text, the JSON's `answers`, the comments; "alive": `link_alive()`, `found.alive` in `status.c`, `alive()` in `check_lock.py`; "silent": the name `LOCK_GPU_SILENT`, `gpu_silent()` and the like in `check_lock.py`, `check_clock.py`, `check_status.py` and `check_harness.py`; "dead", "dies": `hardware.py`, "dies" in `check_harness.py` too | "answers", in names too, such as `link_gpu_answers()` |
| W45 | "locked", in `run.locked` of `lock.c` | Link Control 2 written on both ends, which is so after `link --unlock` too; everywhere else, a link that holds a lock, as in `link_locked()` | A name for what it says, such as `run.written` |
| W46 | Unlocking the link | "unlock": the command, every text; "take the lock away": `lock.h` in two places, `check_unlock()` in `lock.c` | "unlock" |
| W47 | "undo" | The driver changing what the lock set: `HELP_LINK`, `load_driver()`; going back after a write or a clock that failed: `undo_unlock()`, `undo_lock()` in `clock.c`, `UNDONE` in `check_unlock.py` and `check_clock.py`, `UNLOCK_UNDONE`, `CLOCK_LOCK_UNDONE`, `CLOCK_WOULD_UNDO`, whose own words are "put back"; what restore does: `blocks.h`, `undone` in `fuzz_grub.c`; restore's old name | "put back" for the second, in names too; "undo" stays for the others |
| W48 | The signals held | "termination signals": R3, `lock.h`, `lock.c`, `clock.c`, `docs/commands/`; "the signals that ask a program to end", "a request to end": `signals.h`, `signals.c` | "termination signals", explained once in `signals.h` |
| W49 | What the query of status gives | "values": the comments of `nvidia.h`, `enum nvidia_value`, `NVIDIA_VALUES`; "numbers": `struct nvidia_numbers`, `show_numbers()`, `status.h`, `program.h`, `docs/commands/status.md`, `docs/architecture.md`, `docs/tray/`; both: `check_status.py`, `check_harness.py` | "values", as "P8" and "[N/A]" are no numbers |
| W50 | The search of the kernel log | "scan": the names in `kmsg.h`; "search": their comments; "scanner": the same comments, `test_kmsg.c`, `fuzz_kmsg.c`, `docs/testing/` | "scan", and "the scanner" for the code that does it |
| W51 | A program of `tests/fuzz/` | "fuzz target": its sources, `docs/testing/fuzz-targets.md`, the CMake files; "fuzzer": CLAUDE.md, `kmsg.h`, `kmsg.c`, `docs/build/presets.md`, `tools/fuzz.sh`, `seeds.py`; libFuzzer is a name from outside | "fuzz target" |
| W52 | A folder | "folder": the brief, `RUNLOCK_FOLDER`, `MODULES_FOLDER`, every other comment; "directory": `SYSFS_DIRECTORY`, `sysfs.h`, `tests/unit/sysfs_driver.c` and `check_fakesys.py`, `listener.py`; the C library's "Is a directory" is from outside | "folder", `SYSFS_FOLDER` |
| W53 | The first checks of a command | "the preflight": `docs/commands/`, the tests; "the preflight check": `runlock.h`, `host.h`, `sysfs.h`, `lock.c`; "preflight checks": the title in `texts.h` | "the preflight" |
