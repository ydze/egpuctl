# Audit batch 7: the command line, status, the blocks and the programs

For the terminology item of `docs/plan/audit.md`; places for W1 to W70 are with those clashes.

- [x] `egpuctl/src/`, each source with its header: `args.c`, `status.c`, `blocks.c`, `files.c`, `grub.c`, `host.c`, `program.c`
- [x] `egpuctl/src/`, alone: `main.c`, `exit_codes.h`

## Clashes

Read in the code and its comments; texts are named as before, without `TXT_`.

| ID | The clash | Names or meanings, and the files they are in | Proposed |
| --- | --- | --- | --- |
| W73 | `enum lock_state` in `status.c` | What became of the last link command, and of the last clock command: `found.clock` holds `LOCK_APPLIES` for clocks that nothing locked | `enum record_state`, with names such as `STATE_APPLIES` |
| W74 | "prepare" | The command `system --prepare`; how a program's start is set up: `prepare()` in `program.c` | `set_up_start()` for the second |
| W75 | "option" | `--json`, `--gpu` and `--force`: `docs/helper/command-line.md`, `enum option`, `options`; what asks for an action, such as `--lock`: the field `option` of `struct action_info`, `PLAN` and `find_action()` in `args.c` | "option" for the first; "flag" for an action's, beside its word after `--plan` |
| W76 | supergfxd, to `status` | "software that fights over the eGPU": `host.h`, `status.h`, `docs/interface/status-json.md`; "conflicting software": `docs/commands/`; "conflicts": `host_warn_conflicts()`, the JSON's `conflicts`, which can't change | "conflicting software", explained once as what fights over the eGPU |
| W77 | The machine egpuctl runs on | "the computer": `host.h`, `host.c`, the texts; "the host": `docs/build/sources.md`, the table in `.claude/rules/docs.md`; "machine": `docs/hardware/link-fix.md`, README, `check_hardening.py` | "the computer"; "host" only in the names of `host.c` |
| W78 | What one read of a file gives | "chunk": `FILES_CHUNK`, `files.c`, `program.c`, a variable in `kmsg.c`; "piece": `kmsg.h`, `docs/requirements/inputs.md`, `test_kmsg.c`, `fuzz_kmsg.c` | "chunk" |
| W79 | A file that is there but can't be read | `SYSFS_UNREADABLE`, `PCIE_UNREADABLE`; `FILES_FAILED` in `files.h` | `FILES_UNREADABLE` |
| W80 | A command line that doesn't fit the grammar | "wrong command line": `args.c`, `replay.c`, CLAUDE.md, `docs/interface/json.md`; "bad command line": `main.c`; "grammar error": `docs/testing/parts.md`, `check_cli.py`, `check_harness.py`; "wrong usage", of a tool: `check_docs.py`, `tools/fuzz.sh`; the result code `bad-arguments` can't change | "wrong command line" |
