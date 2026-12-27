# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time; the first is English, at the user's request.

## English

- Looks for: sentences that are unclear or wrong, in what egpuctl prints, in the docs and in the comments; a wrong fact found on the way counts too.
- Not a finding: a sentence that is only plain, or that could be put another way.
- Fixed in its batch: the user asked for the fixes with the item, so a batch is read, fixed, checked and shown as one change, with no list of findings first.
- Check names: batch 14 alone took what the tests print, at the user's request; the labels of the harness's runs stayed, as each names its expected file.
- Left out: `tests/expected/`, as its files hold only what `egpuctl/src/texts.h` prints, and `tests/fakesystem/supported-clocks.csv`, which is numbers.

| Batch | What it covers | KB | Done |
| --- | --- | --- | --- |
| 1 | Printed texts: `texts.h`, `tests/texts.py` | 94 | Yes |
| 2 | CLAUDE.md, README.md, `.claude/`; in `docs/`: its own files, `plan/`, `requirements/`, `hardware/`, `interface/` | 111 | Yes |
| 3 | In `docs/`: `helper/`, `commands/`, `build/`, `testing/`, `tray/` | 137 | Yes |
| 4 | `lock.*`, `link.*`, `clock.*`, `nvidia.*`, `kmsg.*`, `signals.*`, `runlock.*`, with their unit tests and fuzz targets | 170 | Yes |
| 5 | `pcie.*`, `pcie_regs.h`, `egpu.*`, `sysfs.*`, with theirs and their drivers | 174 | Yes |
| 6 | `record.*`, `json.*`, `output.*`, with theirs and the output driver | 205 | Yes |
| 7 | `args.*`, `main.c`, `exit_codes.h`, `status.*`, `blocks.*`, `files.*`, `grub.*`, `host.*`, `program.*` | 163 | Yes |
| 8 | The unit tests and fuzz targets of batch 7, and the rest of `tests/unit/` and `tests/fuzz/` | 186 | Yes |
| 9 | `tests/fakesystem/`, `tests/testlib.py` | 141 | Yes |
| 10 | `check_lock.py`, `check_unlock.py` | 172 | Yes |
| 11 | `check_harness.py`, `check_status.py`, `check_clock.py` | 175 | Yes |
| 12 | The other checks in `tests/` | 178 | Yes |
| 13 | `tools/`, `packaging/`, the CMake files, the settings files | 151 | Yes |
| 14 | The names of the checks and the headings that every test in `tests/` prints | 153 | Yes |
