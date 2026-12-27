# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time; the first is English, at the user's request.
English has been read once, and is being read a second time, at the user's request, for what the first reading missed; the rest of the audit waits for it.
After it, the user first agrees the next item: what it looks for, and its batches.
Proposed for it, not agreed: what the comments say, and which only repeat the docs, as shortening those first leaves less to read for the items after it.

## English

- Looks for: sentences that are unclear or wrong, in what egpuctl prints, in the docs and in the comments; a wrong fact found on the way counts too.
- Not a finding: a sentence that is only plain, or that could be put another way.
- Fixed in its batch: the user asked for the fixes with the item, so a batch is read, fixed, checked and shown as one change, with no list of findings first.
- Check names: batch 14 alone took what the tests print, at the user's request; the labels of the harness's runs stayed, as each names its expected file.
- Left out: `tests/expected/`, as its words are those of `egpuctl/src/texts.h`, the simulator, the fake programs and the harness, which batches 1, 9 and 11 cover, and `tests/fakesystem/supported-clocks.csv`, which is numbers.
- The second reading: each sentence is checked against the code it describes, as about half of what the first missed in batch 1 were wrong facts in clear sentences.
- Found for batch 14, in what these tests print:
    - `lock`: the line that sums up its files names sys, run, etc and boot, but `everything()` compares the whole fake system, without the programs' calls and `/run/mount`.
    - `status`: a check's name says that modprobe gets past the line for nvidia_modeset, which only counts as loaded.
    - `fuzz`: the hint on how to get an input as a file starts fuzz_pcie without `fake_device.py`, where it refuses to run.
    - `hardening`: the number of sources it gives counts the compile commands, of which `replay.c` has one for each fuzz target.

| Batch | What it covers | KB | First | Second |
| --- | --- | --- | --- | --- |
| 1 | Printed texts: `texts.h`, `tests/texts.py` | 94 | Yes | Yes |
| 2 | CLAUDE.md, README.md, `.claude/`; in `docs/`: its own files, `plan/`, `requirements/`, `hardware/`, `interface/` | 111 | Yes | Yes |
| 3 | In `docs/`: `helper/`, `commands/`, `build/`, `testing/`, `tray/` | 137 | Yes | Yes |
| 4 | `lock.*`, `link.*`, `clock.*`, `nvidia.*`, `kmsg.*`, `signals.*`, `runlock.*`, with their unit tests and fuzz targets | 170 | Yes | Yes |
| 5 | `pcie.*`, `pcie_regs.h`, `egpu.*`, `sysfs.*`, with theirs and their drivers | 174 | Yes | Yes |
| 6 | `record.*`, `json.*`, `output.*`, with theirs and the output driver | 205 | Yes | Yes |
| 7 | `args.*`, `main.c`, `exit_codes.h`, `status.*`, `blocks.*`, `files.*`, `grub.*`, `host.*`, `program.*` | 163 | Yes | Yes |
| 8 | The unit tests and fuzz targets of batch 7, and the rest of `tests/unit/` and `tests/fuzz/` | 186 | Yes | Yes |
| 9 | `tests/fakesystem/`, `tests/testlib.py` | 141 | Yes | Yes |
| 10 | `check_lock.py`, `check_unlock.py` | 172 | Yes | Yes |
| 11 | `check_harness.py`, `check_status.py`, `check_clock.py` | 175 | Yes | Yes |
| 12 | The other checks in `tests/` | 178 | Yes | Yes |
| 13 | `tools/`, `packaging/`, the CMake files, the settings files | 151 | Yes | Yes |
| 14 | The names of the checks and the headings that every test in `tests/` prints | 153 | Yes | |
