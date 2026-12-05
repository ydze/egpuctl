# egpuctl: Design summary for Claude Code

As of 2026-12-05, after development step 20, `link --unlock`, the last of the three steps of the refactoring the user asked for once egpuctl had run for days without a problem, after step 18's new command line (`link`, `system`, `COMMAND help`) and step 19's `clock --lock CLOCKS` and `clock --unlock`. The doc online, "egpuctl: Design summary for Claude Code", has the text of 2026-11-21, before the decisions of steps 1 to 5.

## How to use this document

This is the full brief for building egpuctl and egpuctl-tray. You, Claude Code, write all of the code; the user reviews it, runs the steps that touch the hardware, and makes the decisions. It replaces the planning conversations of Oct–Nov 2026 and the original design doc, so you need neither.

**Sources of truth, in this order**

1. **v4**, the bash script `egpu-linklock.sh` (678 lines, SHA-256 `fb38ef3b2c7397dbc5cbae058cc28d01db67ca72bbd7b83f3c0920110ac1f2d3`). It defines what `link --lock` (v4's `run`), `status`, `system --prepare` (v4's `prepare`) and `system --restore` (v4's `uninstall` or `undo`) do: the checks, their order, the waits, the register writes and every message. Where this doc and v4 disagree about behaviour, v4 wins, apart from the deliberate changes under Feature parity.
2. **This doc**, for everything new: the C program's structure, its command line, `COMMAND help`, the dry runs, JSON output, the state file, the tray, packaging and tests.

In the repository, v4 is `reference/egpu-linklock-v4.sh`. This doc is `docs/DESIGN.md` and the files it lists under "The documents", and `CLAUDE.md` points to it. `sha256sum reference/egpu-linklock-v4.sh` must print the hash above. Since step 9 the copy is executable (mode 755), so the user can run it from there, as `sudo ./reference/egpu-linklock-v4.sh`; only its mode changed, never its content. Keep `reference/` out of the build and the package. Tests may read it: since step 10 the `blocks` test takes v4's block text, its parameters and its sed and awk from it, and since step 11 the `run` test its messages, step titles, register writes and modules, since step 12 its waits, since step 13 its nvidia-smi calls, the patterns it reads their answers with and its awk program for the power limit. They run v4's sed and awk programs on scratch data, but neither runs v4. Since step 14 the comparison harness (`check_harness.py`) runs v4 itself, unchanged, but only on the fake system, inside the test's namespace, and takes from it the texts it looks for in what v4 did. If the file is missing, ask for it; never reconstruct v4's behaviour from this doc alone.

**What exists already (Dec 5, 2026)**

- `~/Projects/egpuctl` is a git repository on branch `master`. It starts with a commit GitHub made (LICENSE and README) and has the remote `origin`, github.com/ydze/egpuctl. Steps 1 to 20 are committed and tagged `step-01` to `step-20`. Nothing has been pushed.
- Until step 18 the commands kept v4's names: `run GEN CLOCKS`, `prepare` and `undo` (or `uninstall`), each dry run through `--dry-run`. Step 18 renamed them, `link --lock GEN`, `system --prepare` and `system --restore`, the dry runs `link --plan lock GEN` and `system --plan prepare` or `--plan restore` (under "The command line"). The entries below from before step 18 quote the commands as they were then, as the user ran them.
- The user's own `README.md`, `LICENSE` and `.editorconfig`. The README's text was drafted in step 16, with their OK, for their review, and brought up to date in step 17 at their request: the softdep file, the block's check, and the tests' scratch folders in /tmp. Their Claude Code settings, `.claude/settings.local.json`, stay out of git; their global gitignore covers them.
- Step 11's last part, the dry run on the user's machine, came on Nov 23, after `step-11` was committed: `sudo ./build/dev/egpuctl/egpuctl run 4 none --dry-run`, the box settled and the driver not loaded. It plans exactly v4's writes, in v4's order (under "The user's laptop" in Testing and verification).
- Steps 12 and 13, the lock and the driver, are tested on the fake system only. Since step 13 `run` is whole, so every command is written. Since step 14 the comparison harness shows egpuctl doing what v4 does in 39 scenarios, apart from the listed changes, with a simulator in the hardware's place. Since step 15 every parser and the register reader have fuzz targets in `tests/fuzz`, which every check replays and `./tools/fuzz.sh` runs with libFuzzer, and `main()` empties the environment before anything else. Per Rollout, the first real run waits for the package.
- Since step 16 the package: `./tools/package.sh` builds it from the last commit of `master` with makepkg, runs every test on that build, checks the package file and gives the command that installs it, which only the user runs (under Packaging).
- On Nov 27 the user installed the package (`1.0.0dev.r21.g46a9fd3-1`); `status` gave v4's lines, the dry run planned exactly v4's writes, as on Nov 23, and the first real run, after a reboot, locked the link at Gen4 and loaded the driver without a warning, which `status` confirmed; then games ran for hours, on OpenGL and DirectX (under "The user's laptop"). That passed Rollout's stage 2.
- On Nov 28 the user updated the system: kernel 7.4.0-rc2 (`linux74`, in place of `linux72`), the NVIDIA open driver 620.70.06 (`linux74-nvidia-open`, `nvidia-utils`), kmod 34.3 and kwin 6.8.2. At the next boot the driver loaded on its own, 11.5 s after boot, 0.7 s after the login screen's kwin started, though both blocks were in place and `status` said so; `run` stopped with v4's third explanation, the link unlocked at Gen1. The cause, read in kmod's source (34.2 and 34.3): modprobe skips a module's install line when the module has a softdep, and nvidia.ko 620 brings one, as does nvidia-utils.conf (already in 615, so by those rules nvidia's line was skipped before too); the boot blacklist stops only loads by alias, so a load by name, likely kwin's Vulkan probe through nvidia-modprobe, new in this boot, got past both. The user put `/etc/modprobe.d/egpuctl-softdep.conf` in place by hand, checked as a plain user with `modprobe -C … --show-depends` against the real modprobe and then on the real configuration, rebooted cold, and `sudo egpuctl run 4 none` locked at Gen4 with v4's lines and no warning (under "The user's laptop"). Step 17 makes that part of egpuctl: the softdep file from `prepare`, and the block's check in `status` and `run`.
- Rollout's stage 3, a week of cold boots locking from the terminal with v4 as the fallback, is under way: by Dec 2 the user had used egpuctl for days, "working great, no issues at all". They then asked for a refactoring, first a new command line: `version`, `help`, `COMMAND help`, `status`, `link --lock GEN` and `--unlock`, `clock --lock CLOCKS` and `--unlock`, `system --prepare` and `--restore`, and `system --plan prepare` or `restore`. Step 18 gives it with today's behaviour, step 19 adds `clock`, which the user ran on the laptop on Dec 4 (the dev build, as on the fake system), and step 20 `link --unlock`, whose plan the user ran on the laptop on Dec 5 (under Development plan). The lock is now `sudo egpuctl link --lock 4`. The tray's own steps come after that.

**How to work with the user**

- They were learning C by typing every line themselves and no longer have time for that. Write the code yourself; explain only what each step changed and how you checked it.
- They come from C# and .NET, so a C# comparison is the quickest way to explain something new.
- Work through the development steps in order. When a step is done and checked, show the user what changed; commit it and tag it `step-NN` (an annotated tag) once they agree.
- A step is checked when `./tools/check.sh` passes (Testing and verification).
- Run builds and checks as plain single commands, filtered with `| grep` or `| head` if needed: no shell variables, loops or redirects into `/tmp`, so the user's permission rules can match them.
- Keep the system clean and close to stock: install nothing permanently and write nothing outside the project folder without asking. The package is the only way the programs reach the system.
- Their machine: Manjaro, KDE Plasma 6 on Wayland at 200% scale, VS Code with Claude Code. Tools: GCC 16.2.1, CMake 4.4.4, Ninja 1.13.2, clangd 23.1.1.

The original design doc is at [egpuctl: Design](https://claude.ai/artifact/5FJrusRHRbqMLtW6a2LyUb), for the user; everything in it is in this doc.

## The documents

This file is the core of the design: read it in full before any work. The rest is in the files below, which until Dec 5 were sections of this one; read the ones the work touches before starting it. In all of them "this doc" means the design as a whole, and a section the text names ("under State file", "under "status"") is in the file that lists it here.

| File | What it holds | Read it |
| --- | --- | --- |
| `docs/plan.md` | Development plan: every step, done and to come; Rollout and rollback, the gates before v4 retires | At the start of every step |
| `docs/build.md` | Repository and build: Layout, the CMake files, CMakePresets.json, texts.h and the general help, Code conventions, Dependencies; Packaging: the PKGBUILD, `tools/package.sh`, Installed files, Outside the package | Before writing code (Code conventions, texts.h); when a step adds a file or changes the build or the package |
| `docs/helper.md` | egpuctl, the C23 helper: Commands, The command line, what `link --lock` and the other commands do in brief, How each part is built, Finding the eGPU, PCI registers, Running other programs, The run lock, Files in /etc and /boot, Output format | For any work on the helper |
| `docs/commands.md` | Each command in detail: status (the block's check among it), prepare and restore, link --lock (the dry run, H1, R3, R4, the lock record), link --unlock, clock --lock and clock --unlock | When a step changes a command, or its tests |
| `docs/interface.md` | Interface between the programs: Calling the helper, Exit codes, JSON output and the result codes, `status --json`, State file, The clock record, Versioning | When a step changes the JSON, a result code or a record; for the tray |
| `docs/requirements.md` | Security and correctness requirements: the IDs (S, H, R, C, T) that code, tests and reviews point at, and how each was settled | When code or a test names an ID; before a review |
| `docs/testing.md` | Testing and verification: the comparison harness, the fake system, every test and what it covers, fuzzing, the checks on the user's machine, Done when | When a step adds or changes tests |
| `docs/laptop.md` | The user's laptop: what was read from it and what the user ran on it, with dates | When a test or a fake models the laptop, or the user runs something on it |
| `docs/parity.md` | Feature parity with v4: what egpuctl keeps, changes, drops and adds | When behaviour differs from v4, or a test allows a difference |
| `docs/decisions.md` | Open questions and settled decisions, with dates | When a question comes up; a step that settles one adds it |
| `docs/tray.md` | egpuctl-tray, the C++23/Qt6 tray: its states, menu and window, how it's written | For the tray's steps |

## Rules for working on this machine

You run on the laptop with the eGPU. A wrong register write or an early driver load can hard-reset it, and a broken GRUB or modprobe.d edit can stop it from booting. So everything that touches the real system is the user's to run.

**Never do these, unless the user asks for that exact action in this session:**

- Run `sudo`, `pkexec` or anything else as root. For a root step, give the user the command and ask for its output.
- Run egpuctl's `link`, `clock` or `system` against the real system, with or without root, `--plan` included (before step 18: `run`, `prepare` and `undo`; `clock` since step 19). That includes starting them only to see a grammar error: `tests/unit/test_args.c` covers their grammar, and the `cli` test runs their grammar errors on the fake system only.
- Run v4 (`egpu-linklock.sh`, its copy `reference/egpu-linklock-v4.sh`, or an installed `egpu-linklock` command) anywhere but inside the harness.
- Write PCI configuration space (setpci, libpci writes) or any writable file under `/sys`; load or unload kernel modules.
- Touch anything that uses the NVIDIA GPU before the user has locked it: `nvidia-smi`, `nvidia-settings`, `prime-run`, CUDA, Vulkan or OpenGL programs on it. They can load the driver around the lock.
- Edit `/etc/default/grub`, `/etc/modprobe.d/`, `/boot`, systemd units or udev rules. Run `update-grub`, `grub-mkconfig`, `systemctl` with a changing verb, `modprobe` or `udevadm control`.
- Install or remove packages (`pacman`, `makepkg -s` or `-i`, AUR helpers, `pip`, `npm -g`), egpuctl's own package included, or push to a remote.
- Start a tray build that can reach the real helper. Test builds point at a fake helper in the build folder (T2).

**Safe to do on your own:** build; run `./tools/check.sh`, the tests and the fuzzers (`./tools/fuzz.sh`; `fuzz_pcie`, which writes a config file for each input, runs only on the fake system and refuses to start anywhere else); run the harness, which runs v4 and egpuctl on the fake system inside `unshare --map-root-user --mount` (see Testing and verification); build and check the package with `./tools/package.sh`, which runs makepkg without `-s`, `-r` or `-i`, so it installs nothing, and keeps everything in `build/package` (since step 16); run `egpuctl help`, `egpuctl COMMAND help` and `egpuctl version`. Read-only looks at the real system without root are fine too: `lspci`, reading files under `/sys` or `/proc`, `ls -l` on installed files, your own `journalctl` output.

**What only the user does:** every root command (dry runs, the first real run, installing the package with `sudo pacman -U`); plugging and powering the box; answering the open questions. Before the first real run they take a Timeshift snapshot, save their work and run it from a terminal, with v4 at hand.

If the laptop resets or hangs during a test, stop. Ask for `sudo journalctl -b -1 -t egpuctl` (and `-t egpu-linklock` for v4) and don't retry until the cause is understood. Never suggest replugging the box while the driver is loaded.

## Background

The eGPU resets the laptop unless its PCIe link speed is locked before the NVIDIA driver loads. The bash script egpu-linklock v4 does that today; egpuctl replaces it.

**Hardware and software.** ASUS Vivobook S 16 OLED (2025, model M5606WA, AMD Ryzen AI 9 HX 370), with a GIGABYTE AORUS RTX 5060 Ti AI BOX on USB4. Manjaro, kernel 7.4.0-rc2 and the NVIDIA open driver 620.70.06 since Nov 28 (`linux74`, `linux74-nvidia-open` and `nvidia-utils`), with kmod 34.3; before that kernel 7.2 and the driver 615.71.09 (since Nov 12, so v4's runs of Nov 22 and egpuctl's of Nov 27 were on them; this doc said 610.57.04 until step 16). The Radeon iGPU drives the desktop; games run on the eGPU through `prime-run`.

**The problem.** The GPU lowers its PCIe link speed when idle and raises it when rendering starts. Over this laptop's USB4 link, that speed change resets the whole machine at once (kernel bug 221319).

**The fix.** Before the driver loads, set Link Control 2 on the switch downstream port above the GPU and on the GPU itself: target speed Gen 4, hardware autonomous speed changes off. Then retrain the link. At its core it's three register writes (addresses as on this machine; the program finds them):

```
setpci -s 02:00.0 CAP_EXP+30.w=0024:002f   # Link Control 2 on the port: target 16 GT/s, no autonomous speed changes
setpci -s 03:00.0 CAP_EXP+30.w=0024:002f   # the same on the GPU
setpci -s 02:00.0 CAP_EXP+10.w=0020:0020   # Link Control on the port: retrain the link
```

Everything else makes that safe and visible: runtime power management off on the path, ASPM and L1 substates off, checks before and after, and loading the driver by hand with runtime D3 off.

**How the driver is kept from loading on its own.** Both blocks are already on the user's system, made by the script's `prepare` (or `install` in v3 and v4):

- `/etc/modprobe.d/egpu-linklock.conf` holds `install nvidia /bin/false`, and the same for `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`. It stops udev and nvidia-modprobe; the lock loads the modules with `modprobe --ignore-install`.
- The kernel parameters `modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0` sit at the start of `GRUB_CMDLINE_LINUX_DEFAULT` in `/etc/default/grub`. `thunderbolt.clx=0` turns off USB4 low-power states.
- Since Nov 28, `/etc/modprobe.d/egpuctl-softdep.conf`, the user's by hand, then `prepare`'s since step 17 (`system --prepare`'s since step 18): an empty `softdep MODULE pre:` for each of the four. modprobe skips a module's install line when the module has a softdep (kmod's `ignorecmd`), and of a module's softdep lines it takes only the first, reading its files sorted by name across its folders, with `modules.softdep` from the module folder among them (kmod 34's libkmod-config.c and libkmod-module.c). nvidia.ko 620 brings a softdep of its own (`pre:` crypto modules, in `modules.softdep`), and `/usr/lib/modprobe.d/nvidia-utils.conf` another (`softdep nvidia post: nvidia-uvm nvidia-drm`, in 615 already). The file's name sorts before both, so its empty softdeps come first, and modprobe runs the install lines. `--ignore-install` skips the module's own softdeps either way, so `link --lock` loads the modules as before.
- The boot blacklist stops only what loads the driver by an alias, as udev does; a load by name, `modprobe nvidia` as nvidia-modprobe runs it, only the install line stops. Since step 17 `status` and the lock ask modprobe itself whether it would (under "status").

**Why the lock runs by hand.** v3 and v4 also had a boot service: a udev rule started a systemd unit whenever the GPU appeared. The box drops and reconnects once or twice while it starts, and when the driver had already loaded by then, the login screen hung. Since Oct 18 the user locks by hand after logging in, once the box has settled: `sudo ./egpu-linklock.sh run 4 none`. They deleted the service and rule files by hand.

**Good to know.** `supergfxd` (ASUS GPU switching) fights over the eGPU, so v4 warns when it's enabled or running. The user shuts down before unplugging the box; sleep with the eGPU attached is untested.

## Goals, constraints and non-goals

**Goals**

- Keep the eGPU stable exactly as v4 does: lock the GPU link at Gen 4 with autonomous speed changes off, before the NVIDIA driver loads.
- Make it convenient. The tray shows whether the box is connected, settled and locked, and whether the driver is loaded. One click starts the lock once the box has settled.
- Keep the system close to stock. Nothing new stays installed besides the two programs, pacman tracks every file, and run-time state lives only in `/run`.
- Lose no feature of the script, with one deliberate exception: the boot service.
- Stay auditable. The code is checked against the numbered requirements, and an automated comparison shows it behaves like v4.

**Constraints**

- Manjaro with KDE Plasma 6 on Wayland, kernel 7.4.0-rc2, NVIDIA open driver 620.70.06 (since Nov 28), the AI BOX on USB4.
- Manual mode: the lock runs after login, once the box has finished reconnecting. Nothing NVIDIA loads at boot.
- The driver blocks stay as they are: the modprobe.d install lines and the two kernel parameters, and since step 17 the softdep file, which makes modprobe run those lines.
- Linux only.

**Non-goals**

- No root daemon, system D-Bus service or KAuth helper.
- No automatic lock at boot: the boot service hung the login screen when the box reconnected after the driver had loaded.
- No NVML in either program, because its header comes with CUDA, not with the driver. GPU numbers come from `nvidia-smi`.
- No new kernel parameters and no change to how the driver is blocked: v4's install lines block it. The softdep file of step 17 only makes modprobe run them (settled Nov 28). By kmod's rules, nvidia-utils.conf's softdep, in 615 already, had modprobe skip nvidia's line before the driver 620 too; nothing loaded the driver by name before the lock then, so nothing showed it.

## Architecture

Two programs, split by privilege. The tray runs as the user and only watches; the helper runs as root, does one job per call and exits.

- **egpuctl** (C23, `/usr/bin/egpuctl`) runs as root: through `sudo` from a terminal, or `pkexec` from the tray. It reads sysfs and `/proc`, reads and writes PCI registers through libpci, runs a few system programs, logs to the journal, writes the state file in `/run/egpuctl/`, and exits.
- **egpuctl-tray** (C++23, Qt 6 and KDE Frameworks 6, `/usr/bin/egpuctl-tray`) runs as the user from login. It watches udev events, a few world-readable sysfs files, the state file and `nvidia-smi`. When the user clicks Start, it runs `pkexec /usr/bin/egpuctl link --lock GEN --json` and follows the run through the helper's JSON lines.
- **What connects them:** a command line, exit codes, JSON lines on stdout and one state file, nothing else. They never share code, so a change on one side can't corrupt the other.
- Each lock costs one password prompt, in Plasma's own polkit dialog.
