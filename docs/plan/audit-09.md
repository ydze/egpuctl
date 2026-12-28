# Audit batch 9: the fake system

What the terminology item (`docs/plan/audit.md`) found in what the tests run on; more places of W1 to W88 went to their own files.

- [x] `tests/fakesystem/`, the system: `fakesys.py`, `run.sh`, `listener.py`, `group.py`
- [x] `tests/fakesystem/`, the programs: `program.sh`, `kmod.py`, `stuck.py`
- [x] `tests/fakesystem/`, the hardware: `hardware.py`
- [x] `tests/testlib.py`

## Clashes

Seen in the scripts, then searched for in the docs, the helper and the other tests.

| ID | The clash | Names or meanings, with the files | Proposed |
| --- | --- | --- | --- |
| W89 | The file the fakes tell the simulator through | "the hub": `hardware.py`'s comments, `hub` in `program.sh` and `check_harness.py`; `CONTROL` and `CONTROL_NODE`: `hardware.py`, where "control" is a device's power/control | "the hub", so `HUB` and `HUB_NODE` |
| W90 | "event" | One thing in a run's timeline: `mark()` in `hardware.py`, `check_harness.py`; what the simulator is told to do once something happens: `events` in ROOT/hardware.json, `self.events`; the messages a run must print: `events` in `check_lock.py`, `check_unlock.py`, `check_clock.py`, `check_status.py`, `check_blocks.py`; the member `event` of a JSON line can't change | "event" for the timeline's; "trigger" for the second, `triggers` in the file too; "message" for the third, so `messages` |
| W91 | "marker" | An event as the simulator sends it: `hardware.py`, `check_harness.py`, `docs/testing/simulator.md`; the file that shows a /sys is the fake one: `MARKER` in `fakesys.py` and `fuzz_pcie.c`, `docs/testing/fuzz-targets.md` | "event" for the first; "marker" for the file alone |
| W92 | "scenario" | What ROOT/hardware.json says of the hardware: `hardware.py`, `simulate()` in `fakesys.py`, `docs/testing/simulator.md`; the same as "settings": `reference()` in `check_harness.py`; a scenario of the harness, several runs, each with a hardware.json of its own (W38) | "simulation" for the first, `simulate(**simulation)`; "scenario" for the harness |
| W93 | The box, or its GPU, leaving the bus and being there again | "comes back": the texts, `lock.c`, `docs/commands/lock-recheck.md`, `hardware.py`, `docs/testing/simulator.md`; "reconnects": `docs/hardware/driver-block.md`, `docs/tray/`; "replug", also where nobody pulled the cable: `record.c`, `record.h`, `status.c`, `docs/interface/lock-record.md`, `replug()` in `hardware.py` | "comes back"; "replug" for what the user does with the cable, as in `docs/testing/computer.md` |
| W94 | A PCI device's configuration space | "configuration space": `pcie.c`, `docs/helper/pcie.md`, most tests; "config space": `register_at()` in `fakesys.py`, `check_lock.py`, `check_clock.py`, `check_fuzz.py`, `docs/testing/lock.md` | "configuration space" |
| W95 | egpuctl, as a test runs it | "the program": `hardware.py`, `side_by_side()` in `testlib.py`, `docs/testing/simulator.md`, `check_hardening.py`, `check_package.py`, and `packaging/PKGBUILD`, which says "the helper" too; "the command": `run()` and `check()` in `testlib.py`; "egpuctl's own command": `check_blocks.py`, `check_lock.py`; elsewhere a program is one that egpuctl starts, and a command is `link` or the like | "egpuctl"; COMMAND for what `run.sh` runs, whatever it is |
| W96 | A program that no signal ends, left behind | "abandoned": `PROGRAM_ABANDONED`, R1, `stuck.py`; "gives up on": `program.c`; "left running": the text, `check_programs.py`, where it is also what a program leaves behind, which egpuctl ends | "abandoned"; the text keeps "left running", which says what it means; "left behind" for the second |
