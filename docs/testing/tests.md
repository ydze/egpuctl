# The tests

The CTest tests, in `tests/`, and the file that describes each.

| Test | What it runs | File |
| --- | --- | --- |
| `args`, `egpu`, `files`, `grub`, `host`, `json`, `kmsg`, `nvidia`, `pcie`, `record`, `sysfs` | The unit tests in C | `docs/testing/unit.md` |
| `output`, `cli`, `fakesys`, `discover`, `registers`, `programs` | One part of egpuctl, on the fake system | `docs/testing/parts.md` |
| `status` | `egpuctl status` | `docs/testing/status.md` |
| `clock` | `egpuctl clock` and its plans | `docs/testing/clock.md` |
| `unlock` | `egpuctl link --unlock` and its plan | `docs/testing/unlock.md` |
| `blocks` | `egpuctl system --prepare` and `--restore`, and their plans | `docs/testing/blocks.md` |
| `lock` | `egpuctl link --lock` and its plan | `docs/testing/lock.md`, `docs/testing/lock-cases.md` |
| `harness` | egpuctl on the hardware simulator, against its expected files | `docs/testing/harness.md` |
| `hardening` | What every build of the program must be | `docs/testing/hardening.md` |
| `fuzz` | Every fuzz target, on a fixed series of inputs | `docs/testing/fuzzing.md`, `docs/testing/fuzz-targets.md` |

The package check, `check_package.py`, isn't a CTest test, as it needs the package: `tools/package.sh` runs it on the package it built (`docs/build/package-sh.md`).

## The checks' texts

`tests/texts.py` holds every text of texts.h that a Python check compares, in texts.h's groups and order; how a text is written there is in `.claude/rules/texts.md`.

- The checks build each message they expect from these texts and the values; the harness builds the line that masks the record's uptime the same way.
- A literal of their own is data: what a fake program prints, a record's text that status shows as it is, output_driver's sample messages.
- The C tests use texts.h's names themselves.
- Seven texts no Python check compares stay out: the environment not cleared, libpci failing, memory running out, a GRUB file that can't be read, the unlock's port not put back (not staged, `docs/testing/unlock.md`), a message too long and a bad one.
- A text changed in texts.h alone fails the checks that compare it.
