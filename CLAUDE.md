# egpuctl

A C23 root helper, `egpuctl`, and a C++23/Qt 6 tray, `egpuctl-tray`, that lock the eGPU's PCIe link speed before loading the NVIDIA driver.
Without the lock, the GPU's changes of link speed over USB4 reset the user's computer (`docs/hardware/link-fix.md`).

This file holds only what is built and why, the hard rules and where the rest of the brief is; what goes where is in `.claude/rules/docs.md`.

## Where the brief is

- Every session: this file, and `.claude/rules/user.md` and `.claude/rules/shell.md`, which load with it.
- A kind of file: the rest of `.claude/rules/`, each file loaded by itself once Read, Edit or Write opens a file it covers.
- A step of work, from its scope to its commit: the `step` skill.
- Other procedures: the skills `audit`, `prove-tests` and `computer`, the last for what the user runs and for a reset or a hang.
- Facts: `docs/`, only what the task needs; `docs/index.md` lists each file and when to read it, so search it for the task's words, such as `grep -n -i lock docs/index.md`, rather than read it whole.

## Hard rules

This is the user's computer, with the eGPU.
A wrong register write or an early driver load can hard-reset it, and a broken GRUB or modprobe.d edit can stop it from booting, so everything that touches the real system is the user's to run.

Never, unless the user asks for that exact action in this session:

- Run `sudo`, `pkexec` or anything else as root; for a root step, give the user the command and ask for its output.
- Run egpuctl's `link`, `clock` or `system` against the real system, with or without root, `--plan` included, or an older build's `run`, `prepare` or `undo`; not even to see how a wrong command line is refused, which `tests/unit/test_args.c` and, on the fake system, the `cli` test cover.
- Write PCI configuration space (setpci, libpci writes) or any writable file under `/sys`; load or unload kernel modules.
- Touch anything that uses the NVIDIA GPU before the user has locked it, as it can load the driver around the lock: `nvidia-smi`, `nvidia-settings`, `prime-run`, CUDA, Vulkan or OpenGL programs on it.
- Edit `/etc/default/grub`, `/etc/modprobe.d/`, `/boot`, systemd units or udev rules; run `update-grub`, `grub-mkconfig`, `systemctl` with a changing verb, `modprobe` or `udevadm control`.
- Install or remove packages (`pacman`, `makepkg -s` or `-i`, AUR helpers, `pip`, `npm -g`), egpuctl's own included, or push to a remote.
- Work on the tray, which is locked: none of its steps, and no code, build file, test or package file for it, until the user gives the go-ahead; `docs/tray/` changes only when they ask. With the go-ahead, agree the tray's step list with them first (`docs/plan/tray-steps.md`), and remove this rule with their OK.
- Start a tray build that can reach the real helper: test builds point at a fake helper in the build folder (T2).

Safe without asking:

- Build; run `./tools/check.sh`, the tests, and the fuzzers with `./tools/fuzz.sh`; one of the fuzzers, `fuzz_pcie`, writes a config file for each input, so it runs only on the fake system and refuses to start anywhere else.
- Run the harness, also with `--update` or `--update-all`, which change only `tests/expected/`; it runs egpuctl on the fake system inside `unshare --map-root-user --mount` (`docs/testing/harness.md`).
- Build and check the package with `./tools/package.sh`, which runs makepkg without `-s`, `-r` or `-i`, so it installs nothing, and keeps everything in `build/package`.
- Run `egpuctl help`, `egpuctl COMMAND help` and `egpuctl version`.
- Look at the real system without root, read-only: `lspci`, files under `/sys` or `/proc`, `ls -l` on installed files, your own `journalctl` output.

The user alone runs every root command, egpuctl's plans and real runs and `sudo pacman -U` among them, and plugs and powers the box.

If the computer resets or hangs during a test, stop: ask for `sudo journalctl -b -1 -t egpuctl`, and don't retry until the cause is understood.
Never suggest replugging the box while the driver is loaded.
