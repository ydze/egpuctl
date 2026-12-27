# The harness

`tests/check_harness.py`, CTest's `harness`: egpuctl run on the reference in many states, each run compared with its expected file in `tests/expected/`.
The hardware it runs on, and each run's timeline, are in `docs/testing/simulator.md`.

## Scenarios and checks

- Each scenario builds the reference in some state and runs egpuctl on it, on the terminal, with `--json` or as a plan; each run is a check.
- Every check except the 7 that measure times has its expected file, named after the scenario and the check, such as `lock-reference.on-the-terminal.txt`; anything that differs from it fails.
- The scenarios, 38 of them, with 101 checks: the reference and GEN 3, ASPM on, power/control and power states, nvidia-smi and udevadm missing, two GPUs and `--gpu`, a root port and `--force`, the lock the hardware ignores, a link below GEN, the GPU dying at the retrain, a link that keeps training, a slow retrain, the driver undoing the lock and ASPM, retraining at Gen5 or losing the link, modules that don't load, the driver loaded already with three of the four explanations, the other checks that stop the lock, CLx and the block file, not root and lockdown, L1 PM Substates, a GPU function that doesn't answer, and the closing text on a terminal.
- Then Ctrl+C during the lock and while the driver loads; the box coming back during the lock, and the kernel refusing the port's writes, where loading the driver would be a hazard; udevadm settle hanging; the run lock held; and status, prepare, restore and the command line.
- The scenarios run side by side, as most of their time is egpuctl's waits: about 18 s in all.

## An expected file

What the run did:

- The command and its exit code.
- With `--json`, the result line and the steps' total; on the terminal, what egpuctl printed before its messages (a help, by its name) and its closing text.
- Its timeline.
- Its lock record, with its time, uptime and inode as placeholders.
- Every file of the fake system the run changed, the registers in the config files (the bytes that changed), power/control, /sys/module, /etc, /boot and /run among them: a text file by the lines that changed, a new one whole.

## Rules no file can change

Every check with an expected file also holds egpuctl to these:

- No hazard, and no trouble in the harness.
- What it printed is its messages by output.c's rules, on the terminal between what it printed first and its closing text, with `--json` one line per message and the result line last (R5).
- Its lock record is readable by all, with the inode the simulator gave the GPU's folder and times within the run.

The 7 checks that measure times hold it to these:

- H4: after the retrain, a slow retrain, a link that keeps training and udev's settle, egpuctl waits at least as long as the lock needs (0.4 s, 0.6 s, 4.0 s and 4.4 s, 2.0 s), and at most 0.5 s longer, and the whole lock on the reference takes at most 4 s.
- R1: a udevadm settle that hangs is stopped after 15 s.

## --update and --update-all

- `--update` takes a check whose run differs from its file only in texts: its messages, its closing text, what it printed before its messages and its result's text.
- It compares the file and the run with those texts masked (`skeleton()`), so a write, a program or a file that changed fails it; so does a changed failure text that is also in the lock record, where it isn't masked.
- A value inside a message, such as a write in a plan, counts as text to `--update`; the `lock` test checks those values against constants of its own.
- `--update-all` takes every check that differs, and removes the files no check has.
- Either writes only once every check passes, or else changes nothing, and `git diff tests/expected` shows the change for review.

## How egpuctl runs

- As the user runs it with sudo: by its full path, with a clean environment (`env -i`), `LC_ALL=C` and `PATH=/usr/bin`.
- Each run starts in a process group of its own (`group.py`), as a terminal runs a job, so a Ctrl+C reaches egpuctl and the program it waits for, as a real one does.
- Everything runs inside `unshare --map-root-user --mount`: root's user ID without root's power, so a missing fake fails instead of touching the real system.
- Both namespaces work on the user's computer's kernel, and FUSE inside them (`stuck.py`); Claude Code's sandbox has no user namespaces, so the harness runs outside it.
