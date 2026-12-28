# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time: English and the comments are done, terminology is in progress.
After it come assumptions that hold on one machine alone, and structure.
Before an item starts, the user agrees what it looks for, and its batches.

## Terminology

- Looks for: one name per thing, in the docs, the comments, the names in the code and the printed texts.
- A finding: one thing with two names, or one word used for two things.
- Not a finding: a name from outside, such as the kernel's, PCIe's or nvidia-smi's, where the text speaks of that thing.
- Read first, all of it, and nothing changed: a new name can change the code, or what egpuctl prints and so `tests/expected/`.
- Each batch's clashes go in its `audit-NN.md`, each with its places and the name to keep; a clash an earlier batch found gets the later batch's places there.
- After the last batch, the user gets one list of the clashes and decides on each; the fixes are steps after that.
- What stays: each decision goes in the table of words in `.claude/rules/docs.md`, and in `tools/check_docs.py` where a program can check it.
- Left out: `tests/expected/`, as its words are those of `egpuctl/src/texts.h`, the simulator, the fake programs and the harness, which batches 1, 9 and 11 cover, and `tests/fakesystem/supported-clocks.csv`, which is numbers.

The docs and the printed texts go first, as they set the names; the batches keep their numbers from English and the comments.

| Batch | What it covers | KB | Read |
| --- | --- | --- | --- |
| 1 | Printed texts: `texts.h`, `tests/texts.py` | 90 | Yes |
| 2 | CLAUDE.md, README.md, `.claude/`; in `docs/`: its own files, `plan/`, `requirements/`, `hardware/`, `interface/` | 119 | Yes |
| 3 | In `docs/`: `helper/`, `commands/`, `build/`, `testing/`, `tray/` | 147 | Yes |
| 4 | `lock.*`, `link.*`, `clock.*`, `nvidia.*`, `kmsg.*`, `signals.*`, `runlock.*`, with their unit tests and fuzz targets | 158 | Yes |
| 5 | `pcie.*`, `pcie_regs.h`, `egpu.*`, `sysfs.*`, with theirs and their drivers | 163 | Yes |
| 6 | `record.*`, `json.*`, `output.*`, with theirs and the output driver | 191 | Yes |
| 7 | `args.*`, `main.c`, `exit_codes.h`, `status.*`, `blocks.*`, `files.*`, `grub.*`, `host.*`, `program.*` | 147 | Yes |
| 8 | The unit tests and fuzz targets of batch 7, and the rest of `tests/unit/` and `tests/fuzz/` | 176 | Yes |
| 9 | `tests/fakesystem/`, `tests/testlib.py` | 143 | Yes |
| 10 | `check_lock.py`, `check_unlock.py` | 169 | Yes |
| 11 | `check_harness.py`, `check_status.py`, `check_clock.py` | 171 | Yes |
| 12 | The other checks in `tests/` | 172 | Yes |
| 13 | `tools/`, `packaging/`, the CMake files, the settings files | 139 | Yes |
