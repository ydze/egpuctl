# What comes next

The work to come; the tray's steps are in `docs/plan/tray-steps.md`.
A step leaves this file once it is done, as git holds its account: a development step's tag, `step-NN`, and any other step's commit.

## In order

1. The audit (`.claude/skills/audit/SKILL.md`), in three parts; each reads every file, samples none, and its notes say which files it covered:
    1. Practices: terminology, assumptions that hold on one machine alone, structure.
        - For structure: the functions of `sysfs.c` read any small file, those of /proc and the records too, so what they and the file are called is decided there.
    2. Linters: they need packages the user installs and a Python venv in /tmp, so it starts only with the user's OK.
    3. Correctness, against the requirements (`docs/requirements/`).

A changelog starts with the first release.

## Development steps to come

From the user's decisions of Dec 19.
Their details were in the notes of that day's audit, which are gone, so when a step is planned the user confirms that its decision still stands, and agrees its scope.

- The alternative style in the printed help.

From the audit:

- A test of `program_show_output()` (`program.c`): where a program's output is cut at 64 KiB, the last line shown must end with `TXT_OUTPUT_CUT`; `tests/check_programs.py` tests only the cut itself.
- `tests/check_blocks.py` spells out one of egpuctl's messages, "Line 22 would read: …", which it must build from `GRUB_LINE_WOULD_READ` of `tests/texts.py` (`docs/testing/tests.md`); `tests/check_unlock.py` spells out a step's title, "Checks", which is `LOCK_STEP_CHECKS` there.
- Some of the tests' functions have arguments no scenario gives: in `tests/check_clock.py`, `changes` and `outputs` of `scenario()`, and both of `low_lines()`; in `tests/check_blocks.py`, `softdep`, `params` and `menu` of `prepared()`, and both of `restored()`.
- The tests' scripts write out much the same helpers, which could be in `tests/testlib.py`: `step()`, `info()`, `warn()`, `line()` and `expected()` in the `lock`, `unlock`, `clock`, `status` and `blocks` tests, `everything()`, `lock_files()`, `record_state()` and `clocks_now()` in the first three, and `SYNC`, which `tests/testlib.py` has already, in `unlock`, `clock` and `status`.
- `tests/check_hardening.py`: its check that TZ doesn't move the journal's time can't fail on a machine at UTC-10, as it compares times of day, and UTC+14, the time zone it sets, has the same one there.
- `test_files.c`, `test_sysfs.c`, `fuzz_grub.c` and `fuzz_sysfs.c` make their scratch folder in /tmp even where `$TMPDIR` is set, which `.claude/rules/tests.md` says it goes in.
