# Audit batch 8: the rest of the unit tests and the fuzz targets

Read for the terminology item (`docs/plan/audit.md`); the places it adds to W1 to W80 stand with them.

- [x] `tests/unit/`: `check.h`, `test_args.c`, `test_files.c`, `test_grub.c`, `test_host.c`, `program_driver.c`
- [x] `tests/fuzz/`, the targets: `fuzz_args.c`, `fuzz_grub.c`, `fuzz_host.c`
- [x] `tests/fuzz/`, what they share: `fuzz.h`, `replay.c`, `seeds.py`, `fake_device.py`

## Clashes

Each was seen in the code or the comments, and searched for in the other folders.

| ID | The clash | Names or meanings, and where each is | Proposed |
| --- | --- | --- | --- |
| W81 | One argument of egpuctl's command line | "argument": `args.h`, `docs/helper/command-line.md`; "token": `walk()` and `check_parse()` in `fuzz_args.c`; "word": `check_words()` there, `words` in `test_args.c`; in `args.c` a word is an action's name after `--plan` | "argument"; "word" for the action's name alone |
| W82 | What `host.c` finds out about a block | "check": `host.h`, `host.c`, `docs/testing/unit.md`; "test": `test_host.c`, `fuzz_host.c`, `docs/testing/fuzz-targets.md`, so "host.c's tests" are not the test `host` | "check"; "test" for CTest's, as W37 proposes |
| W83 | A part of a struct | "field": `.claude/rules/names.md`, the comments; "member": `check_parse()` in `fuzz_args.c`, of `struct args`, and `check_docs.py`, for an enumerator too; in the other files a member is a JSON object's (W67) | "field"; "member" for JSON's |
| W84 | true or false, in JSON | "boolean": `record.c`, `test_json.c`; "flag": the field `flag` in `json.h`, `record.c`, `fuzz_json.c`, `seeds.py`; "a yes or no": `json.h` | "boolean", in names too, as W75 proposes "flag" for `--lock` and the like |
| W85 | "fresh" | A fake system just built, for one run: `check_lock.py`, `check_unlock.py`, `check_clock.py`, `check_status.py`, `check_programs.py`, `docs/testing/lock.md`, `docs/testing/unlock.md`; a computer, or its GRUB file, that prepare hasn't changed: `seeds.py`, `docs/testing/blocks.md`; both: `check_blocks.py`, `check_harness.py` | "fresh" for the first; "stock" for the second, as W34 proposes |
| W86 | "series" | The random numbers: `fuzz.h`, the parameters in `replay.c`; the inputs made with them: `replay.c`, `check_fuzz.py`, `tools/fuzz.sh`, `tests/CMakeLists.txt`, `docs/testing/fuzzing.md`; the changes that make one: the file comment of `replay.c` | "series" for the inputs; "the random numbers" for the first |
| W87 | An input that `replay.c` makes from a seed | "input made from the seeds": the comments, the printed line, `docs/testing/fuzzing.md`; "mutation": `--mutations`, `mutate()`, `check_fuzz.py`, though one such input has up to four changes | "input made from the seeds"; `--inputs` and `make_input()` |
| W88 | What the kernel logs, and what it was started with | "the kernel log", "the kernel command line": `kmsg.h`, `host.h`, the texts, the docs; "the kernel's log": `test_kmsg.c`, `fuzz_kmsg.c`, `seeds.py`; "the kernel's command line": `seeds.py`, `fakesys.py`, `check_harness.py` | "the kernel log" and "the kernel command line" |
