# egpuctl: Design summary for Claude Code

The doc online, "egpuctl: Design summary for Claude Code", has the text of 2026-11-21, before the decisions of steps 1 to 5.

## How to use this document

This is the full brief for building egpuctl and egpuctl-tray. It replaces the planning conversations of Oct–Nov 2026 and the original design doc, so you need neither.

**Sources of truth**

1. **This doc**, `docs/DESIGN.md` and the files `docs/index.md` lists: what egpuctl and egpuctl-tray do and why: each command's checks, their order, the waits, the register writes and what each message means; the C program's structure, its command line, `COMMAND help`, the plans, JSON output, the state files, the tray, packaging and tests. `CLAUDE.md` points to it.
2. **The code**, for how it is done, and `egpuctl/src/texts.h` for every message's exact text.
3. **The tests**, which pin the behaviour: the harness's expected files in `tests/expected/` hold what each scenario's run does, its messages included, and the `run` and `blocks` tests hold what the lock and prepare must do as constants of their own.

Where they disagree, ask the user which is right.

The original design doc is at [egpuctl: Design](https://claude.ai/artifact/5FJrusRHRbqMLtW6a2LyUb), for the user; everything in it is in this doc.

## The documents

This file is the core of the design: read it in full before any work. `docs/index.md` maps every other file and says when to read it; read the ones the work touches before starting it. `docs/conventions/docs.md` says how the docs are written.

## Rules for working on this machine

You run on the laptop with the eGPU. A wrong register write or an early driver load can hard-reset it, and a broken GRUB or modprobe.d edit can stop it from booting. So everything that touches the real system is the user's to run.

**Never do these, unless the user asks for that exact action in this session:**

- Run `sudo`, `pkexec` or anything else as root. For a root step, give the user the command and ask for its output.
- Run egpuctl's `link`, `clock` or `system` against the real system, with or without root, `--plan` included, or an older build's `run`, `prepare` or `undo`. That includes starting them only to see a grammar error: `tests/unit/test_args.c` covers their grammar, and the `cli` test runs their grammar errors on the fake system only.
- Write PCI configuration space (setpci, libpci writes) or any writable file under `/sys`; load or unload kernel modules.
- Touch anything that uses the NVIDIA GPU before the user has locked it: `nvidia-smi`, `nvidia-settings`, `prime-run`, CUDA, Vulkan or OpenGL programs on it. They can load the driver around the lock.
- Edit `/etc/default/grub`, `/etc/modprobe.d/`, `/boot`, systemd units or udev rules. Run `update-grub`, `grub-mkconfig`, `systemctl` with a changing verb, `modprobe` or `udevadm control`.
- Install or remove packages (`pacman`, `makepkg -s` or `-i`, AUR helpers, `pip`, `npm -g`), egpuctl's own package included, or push to a remote.
- Start the tray, which is locked (Dec 11): none of its steps, and no code, build file, test or package file for it, until the user gives the go-ahead. tray.md changes only when they ask. With the go-ahead, agree the tray's step list with them first (plan.md, under "The tray"), and take this lock out of the docs and CLAUDE.md with their OK.
- Start a tray build that can reach the real helper. Test builds point at a fake helper in the build folder (T2).

**Safe to do on your own:** build; run `./tools/check.sh`, the tests and the fuzzers (`./tools/fuzz.sh`; `fuzz_pcie`, which writes a config file for each input, runs only on the fake system and refuses to start anywhere else); run the harness, which runs egpuctl on the fake system inside `unshare --map-root-user --mount` (see Testing and verification), with `--update` or `--update-all` too, which change only `tests/expected/`; build and check the package with `./tools/package.sh`, which runs makepkg without `-s`, `-r` or `-i`, so it installs nothing, and keeps everything in `build/package`; run `egpuctl help`, `egpuctl COMMAND help` and `egpuctl version`. Read-only looks at the real system without root are fine too: `lspci`, reading files under `/sys` or `/proc`, `ls -l` on installed files, your own `journalctl` output.

**What only the user does:** every root command (plans, real runs, installing the package with `sudo pacman -U`); plugging and powering the box; answering the open questions. Before the first real run they take a Timeshift snapshot, save their work and run it from a terminal.

If the laptop resets or hangs during a test, stop. Ask for `sudo journalctl -b -1 -t egpuctl` and don't retry until the cause is understood. Never suggest replugging the box while the driver is loaded.

## Goals, constraints and non-goals

**Goals**

- Keep the eGPU stable: lock the GPU link at Gen 4 with autonomous speed changes off, before the NVIDIA driver loads.
- Make it convenient. The tray shows whether the box is connected, settled and locked, and whether the driver is loaded. One click starts the lock once the box has settled.
- Keep the system close to stock. Nothing new stays installed besides the two programs, pacman tracks every file, and run-time state lives only in `/run`.
- Stay auditable. The code is checked against the numbered requirements, and the harness pins its behaviour, every message, write and wait, in 38 scenarios.

**Constraints**

- The user's computer, as `docs/hardware/computer.md` describes it.
- Manual mode: the lock runs by hand after login (`docs/hardware/driver-block.md`).
- The driver blocks stay as they are: the modprobe.d install lines and the two kernel parameters, and the softdep file, which makes modprobe run those lines.
- Linux only.

**Non-goals**

- No root daemon, system D-Bus service or KAuth helper.
- No NVML in either program, because its header comes with CUDA, not with the driver. GPU numbers come from `nvidia-smi`.
- No new kernel parameters and no change to how the driver is blocked: the block file's install lines block it, and the softdep file only makes modprobe run them (settled Nov 28). By kmod's rules, nvidia-utils.conf's softdep, in 615 already, had modprobe skip nvidia's line before the driver 620 too; nothing loaded the driver by name before the lock then, so nothing showed it.

## Architecture

Two programs, split by privilege. The tray runs as the user and only watches; the helper runs as root, does one job per call and exits.

- **egpuctl** (C23, `/usr/bin/egpuctl`) runs as root: through `sudo` from a terminal, or `pkexec` from the tray. It reads sysfs and `/proc`, reads and writes PCI registers through libpci, runs a few system programs, logs to the journal, writes the state files in `/run/egpuctl/`, and exits.
- **egpuctl-tray** (C++23, Qt 6 and KDE Frameworks 6, `/usr/bin/egpuctl-tray`) runs as the user from login. It watches udev events, a few world-readable sysfs files, the lock record and the clock record, and `nvidia-smi` once the link is locked. When the user clicks Start, it runs `pkexec /usr/bin/egpuctl link --lock GEN --json` and follows the run through the helper's JSON lines; Lock clocks and Unlock clocks run `clock` the same way.
- **What connects them:** a command line, exit codes, JSON lines on stdout and the state files, nothing else. They never share code, so a change on one side can't corrupt the other.
- Each lock costs one password prompt, in Plasma's own polkit dialog.
