# Architecture

What egpuctl and egpuctl-tray aim for, what bounds them, and how the work is split between them.

## Goals

- Stable: the link locked at Gen 4 with autonomous speed changes off, before the NVIDIA driver loads (`docs/hardware/link-fix.md`).
- Convenient: the tray shows whether the box is connected, settled and locked, and whether the driver is loaded; one click starts the lock once the box has settled.
- Close to stock: nothing new stays installed besides the two programs, pacman tracks every file, and run-time state lives only in `/run`.
- Auditable: the code is checked against the numbered requirements (`docs/requirements/`), and the harness pins its behaviour, every message, write and wait, in its scenarios (`docs/testing/harness.md`).

## Constraints

- The user's computer, as `docs/hardware/computer.md` describes it.
- Manual mode: the lock runs by hand after login (`docs/hardware/driver-block.md`).
- The driver blocks stay as they are: the block file's install lines, the two kernel parameters, and the softdep file, which only makes modprobe run those lines (`docs/hardware/driver-block.md`); no new kernel parameter, and no other way of blocking the driver.
- Linux only.

## Non-goals

- No root daemon, system D-Bus service or KAuth helper.
- No NVML in either program, as its header comes with CUDA, not with the driver; GPU numbers come from `nvidia-smi`.

## Two programs, split by privilege

The tray runs as the user and only watches; the helper runs as root, does one job per call and exits.

- egpuctl, the helper: C23, `/usr/bin/egpuctl`, run as root, through `sudo` from a terminal or `pkexec` from the tray; it reads sysfs and `/proc`, reads and writes PCI registers through libpci, runs a few system programs, logs to the journal, writes the state files in `/run/egpuctl/`, and exits.
- egpuctl-tray, the tray: C++23, Qt 6 and KDE Frameworks 6, `/usr/bin/egpuctl-tray`, run as the user from login; it watches udev events, a few world-readable sysfs files, the lock record and the clock record, and `nvidia-smi` once the link is locked.

## What connects them

A command line, exit codes, JSON lines on stdout and the state files, nothing else.
They never share code, so a change on one side can't corrupt the other.
When the user clicks Start, the tray runs `pkexec /usr/bin/egpuctl link --lock GEN --json` and follows the run through the helper's JSON lines; Lock clocks and Unlock clocks run `clock` the same way.
Each lock costs one password prompt, in Plasma's own polkit dialog.
