# Audit batch 3: the brief's second half

Terminology, as `docs/plan/audit.md` says; places for W1 to W31 went to `docs/plan/audit-01.md` and `docs/plan/audit-02.md`.

- [x] `docs/helper/`: its 8 files
- [x] `docs/commands/`: its 17 files
- [x] `docs/build/`: its 9 files
- [x] `docs/testing/`: its 20 files
- [x] `docs/tray/`: its 5 files

## Clashes

All were seen in the docs, and a macro is named without its `TXT_`.

| ID | What clashes | Names or meanings, and where | Proposed |
| --- | --- | --- | --- |
| W32 | "run" | One run of egpuctl: `.claude/rules/docs.md`; one run of a program it starts, "every run has a time limit": `docs/helper/programs.md`, `program.h`, `program.c`, `program_driver.c`; "a run of a program", egpuctl's: `testlib.py`; the word `run` before a program in an expected file: `event_lines()` in `check_harness.py` | Only egpuctl's; "every program has a time limit" |
| W33 | The time signals are held | "the hold": R3, `docs/commands/clock.md`, `docs/helper/programs.md`; "the window": `docs/commands/lock-signals.md`, which says "hold" too | "the hold"; a window is the tray's |
| W34 | The computer without egpuctl's changes | "the normal setup": `RESTORE_DONE`; "the stock setup": `docs/commands/restore.md`, as `docs/architecture.md` says "close to stock" | "the stock setup" |
| W35 | "driver" | The NVIDIA driver; the tests' small C programs, `pcie_driver` and four more: `docs/build/layout.md`, `docs/build/analysis.md`, and in `docs/testing/` `parts.md`, `fakesystem.md`, `fake-programs.md`, `tests.md`; `pcie.h`, `pcie_driver.c`, `egpu_driver.c`, `sysfs_driver.c`, `output_driver.c`, `program_driver.c`, and the scripts that run them, such as `check_programs.py`; "driver programs": `tests/CMakeLists.txt`, `docs/build/layout.md` | Another name for the programs, such as `pcie_probe` |
| W36 | Locking from the tray | "Start eGPU": `docs/tray/menu.md`; "Start": `docs/tray/states.md`, `docs/tray/code.md`, `docs/architecture.md`; beside it stand "Lock clocks" and "Start at login", which is something else | "Lock link", beside "Lock clocks"; `docs/tray/` changes only when the user asks |
| W37 | "check" | One thing a test compares: `docs/testing/harness.md` and the counts of checks; a whole CTest test: "the `discover` check" in `docs/testing/unit.md`, "a Python check" in `docs/testing/tests.md`, the title of `docs/testing/parts.md`, `testlib.py`, `tests/CMakeLists.txt`; a build with all its tests: `tools/check.sh`; both in one sentence, "CTest's test kmsg; the check lock": most of `tests/unit/`, such as `test_kmsg.c` and `pcie_driver.c` | "test" for what CTest runs, "check" for one comparison in it |
| W38 | A state a test puts egpuctl in | "scenario": the harness, `scenario()` in nine more of `tests/check_*.py`, and `docs/testing/blocks.md` once; "case": the C tests, `docs/testing/lock.md` and the like, comments of `check_unlock.py`, `check_discover.py` and `check_programs.py`; "state": `check_fakesys.py`; the counter `scenarios` of `check_lock.py`, `check_unlock.py` and `check_clock.py` counts runs | "scenario" for a fake system that egpuctl or a part of it runs on, in the docs too; "case" for a row of a C test's table; `runs` for the counter |
| W39 | "the command line" | egpuctl's arguments: `docs/helper/command-line.md`; the kernel's: `docs/testing/unit.md`, `docs/testing/fuzz-targets.md`, `docs/testing/fakesystem.md`, `docs/commands/status.md`, `docs/hardware/program-readings.md` | "the kernel command line" for the kernel's, always in full |
| W40 | The fake system | "fake hosts": the first line of `docs/testing/fakesystem.md`; "simulated computer": `check_harness.py`, `tests/CMakeLists.txt`; "fake system": everywhere else, the same file too | "fake system" |
| W41 | "rollback" | Going back to a computer without egpuctl: `docs/plan/rollout.md`; the port's old value written back: `docs/testing/unlock.md` | "putting the port back" for the second, as the unlock's texts say |
| W42 | A text that doesn't fit | "truncated": C2 in `docs/requirements/code.md`, `.claude/rules/c.md`; "cut": every other doc and the printed texts | "cut" |
| W43 | "config file" | A device's configuration space in sysfs: `docs/helper/pcie.md`, the tests' docs; a program's settings: S2 in `docs/requirements/security.md`, `config_files()` in `kmod.py`, whose class `Config` is modprobe's settings, and the one in `fakesys.py` a configuration space | "settings file" for the second, as `.claude/rules/settings-files.md` says |
