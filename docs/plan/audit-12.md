# Audit batch 12: the rest of the checks in `tests/`

The terminology item's reading (`docs/plan/audit.md`) of the ten scripts that were left there; where they show a clash of W1 to W110, that clash names them in its own file.

- [x] `tests/check_blocks.py`
- [x] `tests/check_cli.py`
- [x] `tests/check_discover.py`
- [x] `tests/check_fakesys.py`
- [x] `tests/check_fuzz.py`
- [x] `tests/check_hardening.py`
- [x] `tests/check_output.py`
- [x] `tests/check_package.py`
- [x] `tests/check_programs.py`
- [x] `tests/check_registers.py`

## Clashes

Each word was noted in its script first, then searched for in the helper, the docs, the tools and the rest of the tests.

| ID | The clash | Names or meanings, and where they stand | Proposed |
| --- | --- | --- | --- |
| W111 | Who may read and write a file | "permissions": S6, `docs/helper/files.md`, `files.h`, `runlock.c`, `fakesys.py`, `check_blocks.py`, `test_files.c`; "mode": S1, `docs/build/installed.md`, `egpuctl/CMakeLists.txt`, `check_package.py`, `check_harness.py`; "mode" is also W98's | "permissions"; `mode` only where a field or a parameter goes to `chmod()` or the like |
| W112 | A fake system's files at one moment | "snapshot": `snapshot()` in `fakesys.py`, for the folders prepare and restore change, `check_blocks.py`, the variable in `check_lock.py`; "everything": `everything()`, for all of them, in `check_lock.py`, `check_unlock.py`, `check_clock.py` and `check_harness.py` | "snapshot", and `snapshot()` for both |
| W113 | "word", for a register | What pcie.c says of its value, "in words": `pcie.h`, `texts.h`, most tests; its width of 16 bits: `shown()` in `check_registers.py`, whose one sentence has both; elsewhere the width is "16-bit" | "words" for the first; "16-bit" and "32-bit" for the width |
| W114 | "stopped", for a program egpuctl runs | Ended at its time limit: `PROGRAM_TIMED_OUT`, `docs/helper/programs.md`, `STOPPED` in `check_programs.py`; halted by SIGSTOP until SIGCONT: `program.c`, `docs/helper/programs.md` too, `docs/testing/parts.md`, `check_programs.py` | "stopped" for the first; "suspended" for the second |
| W115 | The computer's own GPU | "the iGPU": `docs/hardware/computer.md`, `docs/hardware/egpu-readings.md`, `fakesys.py`, `seeds.py`; "built-in AMD GPU" and `INSIDE`: `check_registers.py`; the "built-in laptop GPU" of `HOST_SUPERGFXD_1` is what supergfxd takes the eGPU for, so it stays | "the iGPU" |
| W116 | A symlink to nothing | "dangling": `docs/testing/blocks.md`, `test_sysfs.c`, `test_files.c`, `check_blocks.py`; "leads nowhere", "a link to nowhere", "can't be followed", and "dangles" in names: `check_discover.py` | "dangling" |
| W117 | "stale", in the tests | A GRUB menu without the parameters: `STALE` in `check_blocks.py`, `docs/testing/blocks.md`; an expected file that no check has: `stale` in `check_harness.py` | "stale" for the menu; `unused` for the files |
| W118 | `environment` in `check_hardening.py` | The imports that read the environment, at the top level; the environment egpuctl starts in, in `logged_time()` | `environment_readers` for the first |
| W119 | "test build" | Any build but the fuzz preset's: `check_fuzz.py`; a tray build that runs a fake helper: CLAUDE.md | "every build but the fuzz preset's", as `check_fuzz.py` says too |
