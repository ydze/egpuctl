# Audit batch 11: the harness, and the tests of status and the clocks

What three more test scripts gave the terminology item (`docs/plan/audit.md`); a clash of W1 to W104 seen again here has its new places in its own file.

- [x] `tests/check_harness.py`
- [x] `tests/check_status.py`
- [x] `tests/check_clock.py`

## Clashes

Noted while reading these scripts, then compared with the texts, the helper, the docs and the simulator.

| ID | The clash | Names or meanings, and the places of each | Proposed |
| --- | --- | --- | --- |
| W105 | A link that isn't locked | "not locked": the texts, such as `CLOCK_NOT_LOCKED`, and the comments; "unlocked": `check_harness.py`, `unlocked()` in `hardware.py`, though the state `unlocked` of status's JSON means that `link --unlock` ran; "open": `PORT_OPEN` and `GPU_OPEN` in `check_status.py` | "not locked", in names too; "unlocked" for what the unlock leaves |
| W106 | The box, there for egpuctl to use | "connected": `LOCK_GPU_LOST`, `docs/architecture.md`, `docs/commands/status.md`, `fakesys.py`, `check_status.py`, `check_discover.py`; "plugged in": `lock.c`, `docs/commands/lock.md`, `check_lock.py`; "attached": `docs/hardware/computer.md` | "connected"; "plugged in" for the cable alone, as in `EGPU_NO_GPU`, which asks for power and authorization too |
| W107 | The box or its GPU leaving the bus; its return is W93 | "has gone away": the texts; "went away": `record.h`, `pcie.h`, the comments of `texts.py`; "drops": `lock.c`, `docs/commands/lock-recheck.md`, `docs/hardware/driver-block.md`, `hardware.py`, `check_harness.py`; "is gone": H3, `pcie.h`; "has just gone": `check_discover.py`; "has fallen off the bus": `check_status.py`; to drop is also to discard, such as a signal: `signals.h` | "goes away" |
| W108 | "clocks", in the tests | The GPU's two clocks: everywhere; the time and the time since boot: `clocks()` in `check_harness.py`, `clocks_now()` in `check_lock.py`, `check_unlock.py` and `check_clock.py`, where `clocks` is the first too | "clocks" for the GPU's; `times_now()` for the second |
| W109 | The line above a group of checks | "heading": `heading()` in `testlib.py`, `docs/testing/parallel.md`; "header": `check_harness.py`, whose `SMI_HEADER` is the first line nvidia-smi prints; the line that starts a docstring's section: `header` in `check_docs.py` | "heading"; "header" for nvidia-smi's |
| W110 | "settle" | udevadm's wait for new devices: `SETTLE` in `check_lock.py`, `docs/commands/lock.md`; the box having settled (W22); the wait for a test's own runs: `settle()` in `testlib.py`, `check_lock.py`, `check_status.py`, `docs/testing/parallel.md` | `wait_for_runs()` for the last |
