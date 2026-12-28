# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time: English and the comments are done, terminology is read and its fixes are in progress.
After it come assumptions that hold on one machine alone, and structure.
Before an item starts, the user agrees what it looks for, and its batches.

## Terminology

- Looks for: one name per thing, in the docs, the comments, the names in the code and the printed texts.
- A finding: one thing with two names, or one word used for two things.
- Not a finding: a name from outside, such as the kernel's, PCIe's or nvidia-smi's, where the text speaks of that thing.
- Read first, all of it, and nothing changed: a new name can change the code, or what egpuctl prints and so `tests/expected/`.
- Each batch's clashes go in its `audit-NN.md`, each with its places and the name to keep; a clash an earlier batch found gets the later batch's places there.
- Decided on Dec 28: the user accepted every name proposed, with what it changes in the README and `docs/tray/`; W5's second name is "the GPU and its port", and W35's is "probe".
- What stays: each fix puts its words in the table of `.claude/rules/docs.md`, and in `tools/check_docs.py` where a program can check them; a name that stands in one file alone needs no row.
- Left out: `tests/expected/`, as its words are those of `egpuctl/src/texts.h`, the simulator, the fake programs and the harness, which batches 1, 9 and 11 cover, and `tests/fakesystem/supported-clocks.csv`, which is numbers.

### The fixes

One step per row, in order; a step fixes its clashes in every place, takes them out of their `audit-NN.md`, and leaves this table.

| What it renames | Clashes |
| --- | --- |
| The driver blocks and the GRUB menu, printed texts first | W1, W2, W9, W11, W24, W34, W71, W72, W85 |
| The link and the lock, printed texts first | W3, W4, W5, W7, W8, W13, W16, W29, W54, W100, W101, W105 |
| The clocks, printed texts first | W6, W10, W12, W15, W49 |
| The brief, the README and `docs/tray/` | W17 to W23, W26, W27, W28, W33, W36, W39, W41, W42, W43, W48, W53, W62, W76, W77, W88, W115 |
| The code of the lock, the link, status and the registers | W14, W44, W45, W46, W47, W50, W55, W56, W64, W73, W79, W93, W96, W106, W107 |
| The records, the JSON and the output | W32, W59, W60, W61, W63, W65 to W69, W83, W84 |
| The command line, the files and the programs | W25, W52, W74, W75, W78, W80, W81, W82, W94, W111, W113, W114 |
| The fake system and the tests | W35, W37, W38, W40, W58, W70, W89 to W92, W95, W97, W98, W99, W102, W103, W104, W108, W109, W110, W112, W116, W117, W118 |
| Fuzzing and the tools | W51, W86, W87, W119 to W125 |

### The batches

The docs and the printed texts went first, as they set the names; the batches keep their numbers from English and the comments.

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
