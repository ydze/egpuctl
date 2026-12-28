# Audit batch 6: the records, the JSON and the output

Terminology again (`docs/plan/audit.md`); what this batch adds to W1 to W58 is in the files they are in.

- [x] `egpuctl/src/`: `record.c`, `json.c`, `output.c`, each with its header
- [x] `tests/unit/`: `test_record.c`, `test_json.c`, `output_driver.c`
- [x] `tests/fuzz/`: `fuzz_record.c`, `fuzz_json.c`

## Clashes

All were seen in the files named; a macro of `texts.h` is given without its `TXT_`.

| ID | What clashes | Names or meanings, and who uses them | Proposed |
| --- | --- | --- | --- |
| W59 | A function that takes a text apart | "parser": `args.h`, `test_record.c`'s file comment, `fuzz_record.c`, `test_sysfs.c`, C5; "reader": the rest of `test_record.c`, `nvidia.h`, `nvidia.c`, `fuzz_nvidia.c`, `fuzz_host.c`, `seeds.py`; "reader" is also the JSON reader, the register reader, and whoever reads egpuctl's output, in `output.h`, `output.c` and `docs/helper/output.md` | "parser", as the functions are `…_parse()`; the JSON reader and the register reader stay; "whoever reads the output" for the last |
| W60 | `record_format()` and `clock_record_format()` | "the writer": `test_record.c`, `docs/testing/unit.md`; "the formatter": `fuzz_record.c`; what writes the file is `record_write()` | "the formatter" |
| W61 | "record", in names | The lock record alone: `struct record`, `record_read()` and the others, `RECORD_FILE`, `RECORD_APPLIES`, `take_lock()`, the texts `RECORD_DONE` and on, `record()` and `set_record()` in `fakesys.py`, all beside `clock_record_…`; both records: `enum record_status`, `record_inode()` | `lock_record_…` for the lock's, such as `struct lock_record`, and `take_lock_member()`; `record_…` for both |
| W62 | "record", for the journal | What the journal keeps of a run: "the journal keeps the record", in `output.h`, `docs/helper/output.md`, `.claude/rules/c.md`, and "they only make the record safer" in `output.c`; everywhere else, one of the two records | "the journal keeps every message" |
| W63 | One run of egpuctl | "run": `.claude/rules/docs.md`, `lock.c`, the lock record's comments; "command": `clock.c`, `check_clock.py`, `docs/commands/clock.md`, the clock record's comments, "why the command stopped" in `output.h` and `docs/interface/json.md`; "call of egpuctl": `output.h`, `main.c`, `args.h`, `args.c`; "stops egpuctl", where `lock.c` says "stops the run": `blocks.c`, `grub.h`, `host.h` | "run"; "command" for what is run, such as `link`, and "call" for a program egpuctl calls |
| W64 | A recorded lock that still counts | "applies": `RECORD_APPLIES`, the state `applies`, `record_applies()`, the docs; "holds": the file comments of `record.h` and `test_record.c`, `status.c`; "in place": `test_record.c`, `set_pcie()` in `fakesys.py` | "applies"; "holds" for what Link Control 2 has in it |
| W65 | A JSON object that came out wrong | "marked": `json.h`, `json.c`; `overflow`: its field in `struct json`, set for a member where none can go too, and `EXPECT_OVERFLOW()`; "failed": `test_json.c`; "invalid": `fuzz_json.c` | "failed", as `json_end()` fails: `json->failed`, `EXPECT_FAILURE()` |
| W66 | After the result line or the failure is printed | "the result is out": the comments, `docs/helper/output.md`; `finished`: the variable in `output.c`, where "a finished JSON line" is another thing | `result_out` |
| W67 | A name and its value in a JSON object | "member": `json.h`, the records, the docs; "key": a parameter's comment in `status.c` | "member" |
| W68 | The character `\n` | "line break": the comments and the docs; `newline`: variables in `nvidia.c`, `program.c`, `grub.c`, `fuzz_grub.c` | `line_break` in names too, or leave, as `newline` is C's word |
| W69 | A step line with `n` 0 | "a step without a number": `docs/helper/output.md`, `docs/interface/json.md`, `output.h`; "a heading without a number": `output.h` | "a step without a number" |
| W70 | `system --prepare` | "sudo egpuctl prepare", an older build's command, in the sample messages of `output_driver.c` and `tests/check_output.py`; `LOCK_CLX_ON` names today's | The text `LOCK_CLX_ON` prints |
