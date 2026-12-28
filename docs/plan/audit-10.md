# Audit batch 10: the lock's and the unlock's tests

Read in the two long scripts of the terminology item (`docs/plan/audit.md`); what they add to W1 to W96 is in those files.

- [x] `tests/check_lock.py`
- [x] `tests/check_unlock.py`

## Clashes

Found in these scripts, then looked up in the texts, the helper, the docs and the other tests.

| ID | The clash | Names or meanings, and in which files | Proposed |
| --- | --- | --- | --- |
| W97 | A function that builds a fake system | "a build": `check_lock.py`, `check_blocks.py`, `check_harness.py`; "a builder": `check_unlock.py`, `check_clock.py`, `check_status.py`, `check_discover.py`; "build" is also egpuctl's, as in "in every build"; a function that changes one thing in it is "a build" too in `check_blocks.py`, "a change" in `check_lock.py`, `check_unlock.py` and `check_harness.py` | "builder", in names too, such as `scenario()`'s parameter; "change" for the second |
| W98 | "mode", of a test's run | The terminal or `--json`, "in both modes": `check_unlock.py`, `check_clock.py`, `check_status.py`, `check_output.py`; the plan or the lock: `modes` in `check_lock.py`, where `outputs` is the first; both at once: `run_modes()` in `check_harness.py`, whose `MODE` is what it does with the expected files; what becomes of a program's output: `check_programs.py`, `program_driver.c` | "output" for the terminal or `--json`; "mode" for the plan or the lock; `UPDATE` for the harness's; `keep` for the last |
| W99 | "changes", in the tests | What a builder does to a fake system: `then()` in `check_unlock.py`, `check_clock.py`; what a run does to its files: `scenario()`'s `changes` there and in `check_lock.py`, `check_blocks.py`; arguments passed on: `reference()` in `check_unlock.py`; a record's members that differ: `with_record()` and the like in `check_status.py`; the failure once the GPU or the port changed: `Load.changed` in `check_lock.py` | "changes" for the first; `files_after` for the second; `arguments` for the third; `members` for the fourth; `failure` for the last |
| W100 | What the unlock sets Link Control 2 to | "the PCIe defaults": `HELP_LINK`, `lock.h`, `lock.c`, `args.h`, `docs/commands/`; "the defaults" alone: `UNLOCK_HELD`, `UNLOCK_DONE`, `check_unlock.py`; "their defaults": README | "the PCIe defaults", as the clocks have the driver's (W10) |
| W101 | The kind of port an eGPU's GPU is below | "switch downstream port": `PCIE_TYPE_DOWNSTREAM`, H1, `docs/commands/`, `pcie.h`, `lock.c`; "a switch port": `HELP_LINK`, README; "an eGPU switch port": `LOCK_NOT_SWITCH_PORT`, `output.h`, `check_harness.py`; "a switch's port": `lock.c`, `check_lock.py`; an upstream port is a switch's too, so that failure can read "is not an eGPU switch port (its type: switch upstream port)" | "switch downstream port"; the result code `not-switch-port` stays |
| W102 | The box's upstream port, 0000:01:00.0 | "upstream port": `docs/hardware/egpu-readings.md`, `hardware.py`, the comment in `fakesys.py`; "the switch": the name `SWITCH` in `fakesys.py` and the tests, `check_lock.py`'s comments, where "the switch's ports" means the whole switch | "upstream port", so `UPSTREAM_PORT`; "switch" for the whole |
| W103 | What `check_lock.py` and `check_unlock.py` both have | The run locks a test holds: `held`, in `check_clock.py`, `check_status.py` and `check_blocks.py` too, and `holders`, while `held()` in the second is a signal's warning; whether a run is a plan: `is_plan`, `plan`, while `plan()` in the first gives a plan's messages; the record's members: `record_of()`, `recorded()`; `end`: how the run ended in the first, the messages before the last in the second | The same names in both: `holders`, `is_plan`, `recorded()`; `end` for the first meaning |
| W104 | "hook" | The function a failure calls: `output_on_fail()`, `docs/commands/lock-record.md`; code for the tests in egpuctl, which has none: S5; the scripts of the fake programs: a heading in `check_lock.py` | "hook" for the first two; "scripts" for the third |
