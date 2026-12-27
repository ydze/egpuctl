# The audit in progress

Part 1, practices (`docs/plan/next.md`), one item at a time; the first is English, at the user's request.

## English

- Looks for: sentences that are unclear or wrong, in what egpuctl prints, in the docs and in the comments; a wrong fact found on the way counts too.
- Not a finding: a sentence that is only plain, or that could be put another way.
- Fixed in its batch: the user asked for the fixes with the item, so a batch is read, fixed, checked and shown as one change, with no list of findings first.
- Found often, so looked for in the batches left: "but for a plan" (except for one), "hasn't the parameters", "a link, say", "as ever", "a line break more" (an extra one), "its speed" where it can be the GPU's or the link's, "last word" (the last thing a run does), "one more" (a byte longer), "or else" at a sentence's end (or something else), "each of its own size" (allocated at exactly its size), "root's and readable by all" (a file that all can read and only root can write), "as they are by default, since an ignored one is inherited" (signals set to their defaults), "reads it as a record it can't read" (treats it as one), "can't go so" (can't be written that way), "but its times" (the members after its uptime), "This one rebuilds it" of a constant that follows another (its own name for what it is), "which none may" (there must be none), "the map itself apart" (except the map itself).
- Out of date in some comments, so looked for too: the check `run`, now `lock`, and `status` as a reader of the kernel log, which only `link --lock` reads.
- Check names: batches 1 to 13 leave what the tests print as it is, and batch 14 takes it, at the user's request; found so far: "as ever" in `check_lock.py`, `check_unlock.py`, `check_status.py`, `check_clock.py` and `check_blocks.py`, "power states but D0" in `check_lock.py` and `check_harness.py`, and the wrong "held from the first change to the end" in `check_unlock.py`, as the unlock holds the signals from before the sync; in `check_clock.py` the same words are right; "the three explanations" in `check_harness.py`, as the lock has four and the scenario shows three; and in `check_status.py`, "systemctl called" of a run that calls modprobe too, and names that don't fit after "a record" or "a clock record", such as "a record a success that wrote no lock"; in `check_blocks.py`, "busy, before anything", as the preflight comes first, and "not there, as it says"; and in `check_registers.py`, the heading "every word pcie.c has", as the reference gives the rest of them.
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
| 14 | The names of the checks and the headings that every test in `tests/` prints | | |
