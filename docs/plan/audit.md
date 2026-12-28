# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time: English is done, the comments are in progress.
After them come terminology, assumptions that hold on one machine alone, and structure.
Before an item starts, the user agrees what it looks for, and its batches.

## The comments

One reading takes all that the plan lists on comments, as each point judges the same sentences.

- Repeats: a comment that retells what `docs/` holds is cut to what the code's reader needs, with the requirement's ID, such as H7.
- What, why and when: each block answers all three, and a comment inside a function says only why (`.claude/rules/comments.md`).
- Too long: how the code works, a list of callers, and what the next line of code already shows.
- Tables: each becomes plain sentences, or moves to the docs.
- A fact only a comment holds moves to the docs, or stays: none is lost.
- Only comments change, no code; a finding in the code itself goes to `docs/plan/next.md`.
- Fixed in its batch: a batch is read, fixed, checked and shown as one change, with no list of findings first.
- Left out: the docs, which the comments are compared with, `.claude/settings.json` and `tests/expected/`, which hold no comments, and `tests/fakesystem/supported-clocks.csv`, which is numbers.

The batches keep their numbers from English, whose 2, 3 and 14 were the docs and what the tests print.
Batch 4 is the model for how deep the cuts go, as the user agreed: every block keeps the parts the rules ask for, and loses what it retells; its `lock.h` and `clock.h` show it best.

| Batch | What it covers | KB | Done |
| --- | --- | --- | --- |
| 4 | `lock.*`, `link.*`, `clock.*`, `nvidia.*`, `kmsg.*`, `signals.*`, `runlock.*`, with their unit tests and fuzz targets | 172 | Yes |
| 1 | Printed texts: `texts.h`, `tests/texts.py` | 95 | Yes |
| 5 | `pcie.*`, `pcie_regs.h`, `egpu.*`, `sysfs.*`, with theirs and their drivers | 176 | Yes |
| 6 | `record.*`, `json.*`, `output.*`, with theirs and the output driver | 206 | Yes |
| 7 | `args.*`, `main.c`, `exit_codes.h`, `status.*`, `blocks.*`, `files.*`, `grub.*`, `host.*`, `program.*` | 166 | Yes |
| 8 | The unit tests and fuzz targets of batch 7, and the rest of `tests/unit/` and `tests/fuzz/` | 188 | Yes |
| 9 | `tests/fakesystem/`, `tests/testlib.py` | 151 | Yes |
| 10 | `check_lock.py`, `check_unlock.py` | 176 | Yes |
| 11 | `check_harness.py`, `check_status.py`, `check_clock.py` | 179 | Yes |
| 12 | The other checks in `tests/` | 182 | Yes |
| 13 | `tools/`, `packaging/`, the CMake files, the settings files | 157 | |
