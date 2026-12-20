# egpuctl: Design summary for Claude Code

As of 2026-12-19, after development step 31, prepare's files, the last of the steps that took the old script out of the repository, and the laptop's switch to its files. The doc online, "egpuctl: Design summary for Claude Code", has the text of 2026-11-21, before the decisions of steps 1 to 5.

## How to use this document

This is the full brief for building egpuctl and egpuctl-tray. You, Claude Code, write all of the code; the user reviews it, runs the steps that touch the hardware, and makes the decisions. It replaces the planning conversations of Oct–Nov 2026 and the original design doc, so you need neither.

**Sources of truth**

1. **This doc**, `docs/DESIGN.md` and the files it lists under "The documents": what egpuctl and egpuctl-tray do and why: each command's checks, their order, the waits, the register writes and every message; the C program's structure, its command line, `COMMAND help`, the plans, JSON output, the state files, the tray, packaging and tests. `CLAUDE.md` points to it.
2. **The code**, for how it is done.
3. **The tests**, which pin the behaviour: the harness's expected files in `tests/expected/` hold what each scenario's run does, its messages included, and the `run` and `blocks` tests hold what the lock and prepare must do as constants of their own.

Where they disagree, ask the user which is right.

**What exists already (Dec 19, 2026)**

- `~/Projects/egpuctl` is a git repository on branch `master`. It starts with a commit GitHub made (LICENSE and README) and has the remote `origin`, github.com/ydze/egpuctl. Steps 1 to 31 are committed and tagged `step-01` to `step-31`. The user pushes to it themselves, from time to time; Claude Code pushes nothing.
- The helper is whole: every command of the command line under "The command line". The harness checks it in 38 scenarios, with a simulator in the hardware's place, against expected files that hold what each run does (`tests/expected/`); every parser and the register reader have fuzz targets; `./tools/package.sh` builds the package and checks it, and only the user installs it (under Packaging).
- Every source in `egpuctl/src` has its Doxygen comments, to the rules in conventions.md (step 21), and the scripts in `tools/` and `packaging/PKGBUILD` have their comments, to what those rules mean for Python and bash (step 22), as do the C tests in `tests/unit` and `tests/fuzz` (step 23), the fake system in `tests/fakesystem` with `tests/testlib.py` (step 24), and the Python tests, `tests/check_*.py` (step 25). `tools/check_docs.py` checks all of them as part of `./tools/check.sh`, and refuses any mention of the script egpuctl replaced.
- Before step 18 the commands had other names: `run GEN CLOCKS` (now `link --lock GEN`), `prepare` (`system --prepare`) and `undo` or `uninstall` (`system --restore`), each dry run through `--dry-run` (now `--plan`). laptop.md and decisions.md quote the commands as the user ran them then.
- On the laptop (under "The user's laptop"): the package of step 31 (`1.0.0dev.r48.g2f1b6cb-1`) is installed since Dec 19, in place of step 20's of Dec 5, and the user locks with `sudo egpuctl link --lock 4`. Since Dec 19 the laptop runs kernel 7.4.0-rc7, the driver 620.85.02 and kmod 34.4, with the softdeps of Nov 28, when the driver came to 620 and the softdep file was put in place by hand. On Dec 19 the package's `system --prepare` created the block file and replaced the softdep file with their new texts, and left GRUB as it was; then the user removed the old block file by hand. So /etc/modprobe.d holds egpuctl's two files alone, the block works, and in the boot after, the lock did what it always does.
- Rollout's stage 3, a week of cold boots locking from the terminal, passed on Dec 11: by Dec 2 the user had used egpuctl for days, "working great, no issues at all", on Dec 7 the package of step 20 "works well", and on Dec 11 they closed the gate, as egpuctl works as intended. The refactoring they asked for on Dec 2, the new command line with `clock` and `link --unlock`, is done (steps 18 to 20). Meanwhile every source was documented (steps 21 to 25, under "Development plan"), and on Dec 8 the user asked for the old script to leave the repository, so that egpuctl's texts and prepare's files can change: steps 26 to 31, all done. In step 30 the tests took their texts from one copy, `tests/texts.py`, and every text took the look the user set on Dec 11 (conventions.md, Texts): a bullet for a step's title, each line at column 1 or indented by two per level. In step 31 prepare's files took names and texts of egpuctl's own: the block file is `/etc/modprobe.d/egpuctl-block.conf`, the GRUB file's backup `grub.egpuctl-backup`, and prepare compares each file byte for byte and says when it replaces one.
- The tray is locked (Dec 11): the gate before it has passed, but none of its steps starts until the user gives the go-ahead (under "Rules for working on this machine").
- The docs are being restructured (Dec 20), so that each session reads only what its work needs: `docs/restructure.md` has the plan and its state, and each of its steps is a `Docs NN` commit, without a tag.
- The user's own `README.md`, `LICENSE` and `.editorconfig`. Claude Code drafted the README's text for their review and keeps it up to date, with their OK, as a step changes what it says; the README is theirs, so add to it only with their OK. Their Claude Code settings, `.claude/settings.local.json`, stay out of git; their global gitignore covers them.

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

This file is the core of the design: read it in full before any work. The rest is in the files below; read the ones the work touches before starting it. In all of them "this doc" means the design as a whole, and a section the text names ("under State file", "under "status"") is in the file that lists it here.

| File | What it holds | Read it |
| --- | --- | --- |
| `docs/plan.md` | Development plan: every step, done and to come; Rollout and rollback: the gates, and what to do when something goes wrong | At the start of every step |
| `docs/build.md` | Repository and build: Layout, the CMake files, CMakePresets.json, texts.h and the general help, Dependencies; Packaging: the PKGBUILD, `tools/package.sh`, Installed files, Outside the package | When a step adds a file, or changes the build, the package or the general help |
| `docs/conventions.md` | Code conventions: files, names, C, texts, the layout of lines, what a comment says (what, why, when), the Doxygen comments, the comments in the build's settings files, and what the rules mean for Python and bash, in the tools and the tests | Before writing or reviewing code |
| `docs/helper.md` | egpuctl, the C23 helper: Commands, The command line, what `link --lock` and the other commands do in brief, How each part is built, Finding the eGPU, PCI registers, Running other programs, The run lock, Files in /etc and /boot, Output format | For any work on the helper |
| `docs/commands.md` | Each command in detail: status (the block's check among it), prepare and restore, link --lock (the dry run, H1, R3, R4, the lock record), link --unlock, clock --lock and clock --unlock | When a step changes a command, or its tests |
| `docs/interface.md` | Interface between the programs: Calling the helper, Exit codes, JSON output and the result codes, `status --json`, State file, The clock record, Versioning | When a step changes the JSON, a result code or a record; for the tray |
| `docs/requirements.md` | Security and correctness requirements: the IDs (S, H, R, C, T) that code, tests and reviews point at, and how each is met | When code or a test names an ID; before a review |
| `docs/testing.md` | Testing and verification: the harness, the fake system, every test and what it covers, fuzzing, the checks on the user's machine, Done when | When a step adds or changes tests |
| `docs/laptop.md` | The user's laptop: what was read from it and what the user ran on it, with dates | When a test or a fake models the laptop, or the user runs something on it |
| `docs/decisions.md` | Open questions and settled decisions, with dates | When a question comes up; a step that settles one adds it |
| `docs/tray.md` | egpuctl-tray, the C++23/Qt 6 tray: its states, menu and window, how it's written | For the tray's steps |
| `docs/restructure.md` | The docs restructure: how a step runs, the rules it puts in place, what points into docs/, its steps and which are done | At the start of every restructure step |

**What the files say, and what git keeps.** They say what egpuctl does now, and why: a choice, and the alternative it beat, stay with what they explain. When something came about is history, and git keeps it: each step's commit message has what the step changed, its decisions, its tests and their counts, its deliberate faults and its fuzz runs (`git show step-17`), and every tag has the brief as it stood then (`git show step-20:docs/DESIGN.md`, the last single file, has every step's full account). So a step writes what it changes into the files as they read now, without "since step N" or "until step N"; its entry in plan.md is a line or two, and the rest goes into its commit message. What it settles goes into decisions.md, with the date, and what the user ran on the laptop into laptop.md.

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

## Background

The eGPU resets the laptop unless its PCIe link speed is locked before the NVIDIA driver loads. egpuctl does that.

**Hardware and software.** ASUS Vivobook S 16 OLED (2025, model M5606WA, AMD Ryzen AI 9 HX 370), with a GIGABYTE AORUS RTX 5060 Ti AI BOX on USB4. Manjaro, kernel 7.4.0-rc2 and the NVIDIA open driver 620.70.06 since Nov 28 (`linux74`, `linux74-nvidia-open` and `nvidia-utils`), with kmod 34.3; before that kernel 7.2 and the driver 615.71.09 (since Nov 12, so the runs of Nov 22 and Nov 27 were on them). The Radeon iGPU drives the desktop; games run on the eGPU through `prime-run`.

**The problem.** The GPU lowers its PCIe link speed when idle and raises it when rendering starts. Over this laptop's USB4 link, that speed change resets the whole machine at once (kernel bug 221319).

**The fix.** Before the driver loads, set Link Control 2 on the switch downstream port above the GPU and on the GPU itself: target speed Gen 4, hardware autonomous speed changes off. Then retrain the link. At its core it's three register writes (addresses as on this machine; the program finds them):

```
setpci -s 02:00.0 CAP_EXP+30.w=0024:002f   # Link Control 2 on the port: target 16 GT/s, no autonomous speed changes
setpci -s 03:00.0 CAP_EXP+30.w=0024:002f   # the same on the GPU
setpci -s 02:00.0 CAP_EXP+10.w=0020:0020   # Link Control on the port: retrain the link
```

Everything else makes that safe and visible: runtime power management off on the path, ASPM and L1 substates off, checks before and after, and loading the driver by hand with runtime D3 off.

**How the driver is kept from loading on its own.** Both blocks are on the user's system since before egpuctl, and `system --prepare` makes them:

- `/etc/modprobe.d/egpuctl-block.conf` holds `install nvidia /bin/false`, and the same for `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`. It stops udev and nvidia-modprobe; the lock loads the modules with `modprobe --ignore-install`.
- The kernel parameters `modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0` sit at the start of `GRUB_CMDLINE_LINUX_DEFAULT` in `/etc/default/grub`. `thunderbolt.clx=0` turns off USB4 low-power states.
- `/etc/modprobe.d/egpuctl-softdep.conf`, which `system --prepare` writes, and which the user put in place by hand on Nov 28: an empty `softdep MODULE pre:` for each of the four. modprobe skips a module's install line when the module has a softdep (kmod's `ignorecmd`), and of a module's softdep lines it takes only the first, reading its files sorted by name across its folders, with `modules.softdep` from the module folder among them (kmod 34's libkmod-config.c and libkmod-module.c). nvidia.ko 620 brings a softdep of its own (`pre:` crypto modules, in `modules.softdep`), and `/usr/lib/modprobe.d/nvidia-utils.conf` another (`softdep nvidia post: nvidia-uvm nvidia-drm`, in 615 already). The file's name sorts before both, so its empty softdeps come first, and modprobe runs the install lines. `--ignore-install` skips the module's own softdeps either way, so `link --lock` loads the modules as before.
- The boot blacklist stops only what loads the driver by an alias, as udev does; a load by name, `modprobe nvidia` as nvidia-modprobe runs it, only the install line stops. `status` and the lock ask modprobe itself whether a load would get past the block (the block's check, under "status").

**Why the lock runs by hand.** The laptop once had a boot service: a udev rule started a systemd unit whenever the GPU appeared. The box drops and reconnects once or twice while it starts, and when the driver had already loaded by then, the login screen hung. Since Oct 18 the user locks by hand after logging in, once the box has settled, now with `sudo egpuctl link --lock 4`. They deleted the service and rule files by hand.

**Good to know.** `supergfxd` (ASUS GPU switching) fights over the eGPU, so `status` and the lock warn when it's enabled or running. The user shuts down before unplugging the box; sleep with the eGPU attached is untested.

## Goals, constraints and non-goals

**Goals**

- Keep the eGPU stable: lock the GPU link at Gen 4 with autonomous speed changes off, before the NVIDIA driver loads.
- Make it convenient. The tray shows whether the box is connected, settled and locked, and whether the driver is loaded. One click starts the lock once the box has settled.
- Keep the system close to stock. Nothing new stays installed besides the two programs, pacman tracks every file, and run-time state lives only in `/run`.
- Stay auditable. The code is checked against the numbered requirements, and the harness pins its behaviour, every message, write and wait, in 38 scenarios.

**Constraints**

- Manjaro with KDE Plasma 6 on Wayland, kernel 7.4.0-rc2, NVIDIA open driver 620.70.06, the AI BOX on USB4.
- Manual mode: the lock runs after login, once the box has finished reconnecting. Nothing NVIDIA loads at boot.
- The driver blocks stay as they are: the modprobe.d install lines and the two kernel parameters, and the softdep file, which makes modprobe run those lines.
- Linux only.

**Non-goals**

- No root daemon, system D-Bus service or KAuth helper.
- No automatic lock at boot: the boot service hung the login screen when the box reconnected after the driver had loaded.
- No NVML in either program, because its header comes with CUDA, not with the driver. GPU numbers come from `nvidia-smi`.
- No new kernel parameters and no change to how the driver is blocked: the block file's install lines block it, and the softdep file only makes modprobe run them (settled Nov 28). By kmod's rules, nvidia-utils.conf's softdep, in 615 already, had modprobe skip nvidia's line before the driver 620 too; nothing loaded the driver by name before the lock then, so nothing showed it.

## Architecture

Two programs, split by privilege. The tray runs as the user and only watches; the helper runs as root, does one job per call and exits.

- **egpuctl** (C23, `/usr/bin/egpuctl`) runs as root: through `sudo` from a terminal, or `pkexec` from the tray. It reads sysfs and `/proc`, reads and writes PCI registers through libpci, runs a few system programs, logs to the journal, writes the state files in `/run/egpuctl/`, and exits.
- **egpuctl-tray** (C++23, Qt 6 and KDE Frameworks 6, `/usr/bin/egpuctl-tray`) runs as the user from login. It watches udev events, a few world-readable sysfs files, the lock record and the clock record, and `nvidia-smi` once the link is locked. When the user clicks Start, it runs `pkexec /usr/bin/egpuctl link --lock GEN --json` and follows the run through the helper's JSON lines; Lock clocks and Unlock clocks run `clock` the same way.
- **What connects them:** a command line, exit codes, JSON lines on stdout and the state files, nothing else. They never share code, so a change on one side can't corrupt the other.
- Each lock costs one password prompt, in Plasma's own polkit dialog.
