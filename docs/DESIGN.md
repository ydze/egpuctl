# egpuctl: Design summary for Claude Code

As of 2026-11-27, after development step 16, the package, installed on the user's machine, with its status, its dry run and the first real run checked; the week of cold boots comes next. The doc online, "egpuctl: Design summary for Claude Code", has the text of 2026-11-21, before the decisions of steps 1 to 5.

## How to use this document

This is the full brief for building egpuctl and egpuctl-tray. You, Claude Code, write all of the code; the user reviews it, runs the steps that touch the hardware, and makes the decisions. It replaces the planning conversations of Oct–Nov 2026 and the original design doc, so you need neither.

**Sources of truth, in this order**

1. **v4**, the bash script `egpu-linklock.sh` (678 lines, SHA-256 `fb38ef3b2c7397dbc5cbae058cc28d01db67ca72bbd7b83f3c0920110ac1f2d3`). It defines what `run`, `status`, `prepare` and `undo` do: the checks, their order, the waits, the register writes and every message. Where this doc and v4 disagree about behaviour, v4 wins, apart from the deliberate changes under Feature parity.
2. **This doc**, for everything new: the C program's structure, `help COMMAND`, JSON output, the state file, the tray, packaging and tests.

In the repository, v4 is `reference/egpu-linklock-v4.sh`. This doc is `docs/DESIGN.md`, and `CLAUDE.md` points to it. `sha256sum reference/egpu-linklock-v4.sh` must print the hash above. Since step 9 the copy is executable (mode 755), so the user can run it from there, as `sudo ./reference/egpu-linklock-v4.sh`; only its mode changed, never its content. Keep `reference/` out of the build and the package. Tests may read it: since step 10 the `blocks` test takes v4's block text, its parameters and its sed and awk from it, and since step 11 the `run` test its messages, step titles, register writes and modules, since step 12 its waits, since step 13 its nvidia-smi calls, the patterns it reads their answers with and its awk program for the power limit. They run v4's sed and awk programs on scratch data, but neither runs v4. Since step 14 the comparison harness (`check_harness.py`) runs v4 itself, unchanged, but only on the fake system, inside the test's namespace, and takes from it the texts it looks for in what v4 did. If the file is missing, ask for it; never reconstruct v4's behaviour from this doc alone.

**What exists already (Nov 27, 2026)**

- `~/Projects/egpuctl` is a git repository on branch `master`. It starts with a commit GitHub made (LICENSE and README) and has the remote `origin`, github.com/ydze/egpuctl. Steps 1 to 16 are committed and tagged `step-01` to `step-16`. Nothing has been pushed.
- The user's own `README.md`, `LICENSE` and `.editorconfig`. The README's text was drafted in step 16, with their OK, for their review. Their Claude Code settings, `.claude/settings.local.json`, stay out of git; their global gitignore covers them.
- Step 11's last part, the dry run on the user's machine, came on Nov 23, after `step-11` was committed: `sudo ./build/dev/egpuctl/egpuctl run 4 none --dry-run`, the box settled and the driver not loaded. It plans exactly v4's writes, in v4's order (under "The user's laptop" in Testing and verification).
- Steps 12 and 13, the lock and the driver, are tested on the fake system only. Since step 13 `run` is whole, so every command is written. Since step 14 the comparison harness shows egpuctl doing what v4 does in 39 scenarios, apart from the listed changes, with a simulator in the hardware's place. Since step 15 every parser and the register reader have fuzz targets in `tests/fuzz`, which every check replays and `./tools/fuzz.sh` runs with libFuzzer, and `main()` empties the environment before anything else. Per Rollout, the first real run waits for the package.
- Since step 16 the package: `./tools/package.sh` builds it from the last commit of `master` with makepkg, runs every test on that build, checks the package file and gives the command that installs it, which only the user runs (under Packaging).
- On Nov 27 the user installed the package (`1.0.0dev.r21.g46a9fd3-1`); `status` gave v4's lines, the dry run planned exactly v4's writes, as on Nov 23, and the first real run, after a reboot, locked the link at Gen4 and loaded the driver without a warning, which `status` confirmed; then games ran for hours, on OpenGL and DirectX (under "The user's laptop"). That passed Rollout's stage 2.
- Next comes Rollout's stage 3: a week of cold boots, locking with `sudo egpuctl run 4 none` from the terminal, v4 as the fallback. Then the tray's own steps.

**How to work with the user**

- They were learning C by typing every line themselves and no longer have time for that. Write the code yourself; explain only what each step changed and how you checked it.
- They come from C# and .NET, so a C# comparison is the quickest way to explain something new.
- Work through the development steps in order. When a step is done and checked, show the user what changed; commit it and tag it `step-NN` (an annotated tag) once they agree.
- A step is checked when `./tools/check.sh` passes (Testing and verification).
- Run builds and checks as plain single commands, filtered with `| grep` or `| head` if needed: no shell variables, loops or redirects into `/tmp`, so the user's permission rules can match them.
- Keep the system clean and close to stock: install nothing permanently and write nothing outside the project folder without asking. The package is the only way the programs reach the system.
- Their machine: Manjaro, KDE Plasma 6 on Wayland at 200% scale, VS Code with Claude Code. Tools: GCC 16.2.1, CMake 4.4.4, Ninja 1.13.2, clangd 23.1.1.

The original design doc is at [egpuctl: Design](https://claude.ai/artifact/5FJrusRHRbqMLtW6a2LyUb), for the user; everything in it is in this doc.

## Rules for working on this machine

You run on the laptop with the eGPU. A wrong register write or an early driver load can hard-reset it, and a broken GRUB or modprobe.d edit can stop it from booting. So everything that touches the real system is the user's to run.

**Never do these, unless the user asks for that exact action in this session:**

- Run `sudo`, `pkexec` or anything else as root. For a root step, give the user the command and ask for its output.
- Run egpuctl's `run`, `prepare` or `undo` (`uninstall`) against the real system, with or without root, `--dry-run` included. That includes starting them only to see a grammar error: `tests/unit/test_args.c` covers their grammar.
- Run v4 (`egpu-linklock.sh`, its copy `reference/egpu-linklock-v4.sh`, or an installed `egpu-linklock` command) anywhere but inside the harness.
- Write PCI configuration space (setpci, libpci writes) or any writable file under `/sys`; load or unload kernel modules.
- Touch anything that uses the NVIDIA GPU before the user has locked it: `nvidia-smi`, `nvidia-settings`, `prime-run`, CUDA, Vulkan or OpenGL programs on it. They can load the driver around the lock.
- Edit `/etc/default/grub`, `/etc/modprobe.d/`, `/boot`, systemd units or udev rules. Run `update-grub`, `grub-mkconfig`, `systemctl` with a changing verb, `modprobe` or `udevadm control`.
- Install or remove packages (`pacman`, `makepkg -s` or `-i`, AUR helpers, `pip`, `npm -g`), egpuctl's own package included, or push to a remote.
- Start a tray build that can reach the real helper. Test builds point at a fake helper in the build folder (T2).

**Safe to do on your own:** build; run `./tools/check.sh`, the tests and the fuzzers (`./tools/fuzz.sh`; `fuzz_pcie`, which writes a config file for each input, runs only on the fake system and refuses to start anywhere else); run the harness, which runs v4 and egpuctl on the fake system inside `unshare --map-root-user --mount` (see Testing and verification); build and check the package with `./tools/package.sh`, which runs makepkg without `-s`, `-r` or `-i`, so it installs nothing, and keeps everything in `build/package` (since step 16); run `egpuctl help` and `egpuctl version`. Read-only looks at the real system without root are fine too: `lspci`, reading files under `/sys` or `/proc`, `ls -l` on installed files, your own `journalctl` output.

**What only the user does:** every root command (dry runs, the first real run, installing the package with `sudo pacman -U`); plugging and powering the box; answering the open questions. Before the first real run they take a Timeshift snapshot, save their work and run it from a terminal, with v4 at hand.

If the laptop resets or hangs during a test, stop. Ask for `sudo journalctl -b -1 -t egpuctl` (and `-t egpu-linklock` for v4) and don't retry until the cause is understood. Never suggest replugging the box while the driver is loaded.

## Background

The eGPU resets the laptop unless its PCIe link speed is locked before the NVIDIA driver loads. The bash script egpu-linklock v4 does that today; egpuctl replaces it.

**Hardware and software.** ASUS Vivobook S 16 OLED (2025, model M5606WA, AMD Ryzen AI 9 HX 370), with a GIGABYTE AORUS RTX 5060 Ti AI BOX on USB4. Manjaro, kernel 7.2, NVIDIA open driver 615.71.09 (`linux72-nvidia-open` and `nvidia-utils`, since Nov 12, so v4's runs of Nov 22 were on it too; this doc said 610.57.04 until step 16). The Radeon iGPU drives the desktop; games run on the eGPU through `prime-run`.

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

- Manjaro with KDE Plasma 6 on Wayland, kernel 7.2, NVIDIA open driver 615.71.09, the AI BOX on USB4.
- Manual mode: the lock runs after login, once the box has finished reconnecting. Nothing NVIDIA loads at boot.
- The driver blocks stay as they are: the modprobe.d install lines and the two kernel parameters.
- Linux only.

**Non-goals**

- No root daemon, system D-Bus service or KAuth helper.
- No automatic lock at boot: the boot service hung the login screen when the box reconnected after the driver had loaded.
- No NVML in either program, because its header comes with CUDA, not with the driver. GPU numbers come from `nvidia-smi`.
- No new kernel parameters and no change to how the driver is blocked.

## Architecture

Two programs, split by privilege. The tray runs as the user and only watches; the helper runs as root, does one job per call and exits.

- **egpuctl** (C23, `/usr/bin/egpuctl`) runs as root: through `sudo` from a terminal, or `pkexec` from the tray. It reads sysfs and `/proc`, reads and writes PCI registers through libpci, runs a few system programs, logs to the journal, writes the state file in `/run/egpuctl/`, and exits.
- **egpuctl-tray** (C++23, Qt 6 and KDE Frameworks 6, `/usr/bin/egpuctl-tray`) runs as the user from login. It watches udev events, a few world-readable sysfs files, the state file and `nvidia-smi`. When the user clicks Start, it runs `pkexec /usr/bin/egpuctl run GEN CLOCKS --json` and follows the run through the helper's JSON lines.
- **What connects them:** a command line, exit codes, JSON lines on stdout and one state file, nothing else. They never share code, so a change on one side can't corrupt the other.
- Each lock costs one password prompt, in Plasma's own polkit dialog.

## egpuctl, the C23 helper

egpuctl is one C23 program with v4's commands, messages and register writes, minus the boot service. It runs as root, does one job per call and exits. Every text it shows lives in `texts.h`.

**Commands**

| Command | What it does | Change from v4 |
| --- | --- | --- |
| `run GEN CLOCKS` | Locks the GPU link at GEN (1–4), then loads the driver. CLOCKS is `low`, `p0` or `none` | Writes the state file; new `--dry-run` and `--json` |
| `status` | Driver blocks, driver, conflicting software, link state of the path, nvidia-smi numbers | The boot-service lines become the lock record from the state file; new `--json` |
| `prepare` | Adds the modprobe.d block and the kernel parameters; rebuilds the GRUB menu only if needed | New `--dry-run` and `--json`; files written whole (S6) |
| `undo` | Removes the driver blocks and kernel parameters, plus the boot-service files of v3 and v4 if still present | `uninstall` stays as another name. v4's copy in `/usr/local/sbin` stays, and undo says so; pacman removes egpuctl itself |
| `install` | Prints why it's gone and points to `prepare`; exits with 1 | Was: blocks, a copy in /usr/local and the boot service |
| `help [COMMAND]`, `version` | Built-in help; the program version and interface number | `version` and help for one command are new |

Two options replace v4's environment variables: `--gpu ADDRESS` (was `EGPU_GPU`) picks the GPU when there are several, and `--force` (was `EGPU_FORCE`) skips the switch-port check. ADDRESS is a full PCI address such as `0000:03:00.0`, matched by v4's pattern. `-h` and `--help` mean `help`, and `help COMMAND` explains one command, written from v4's header comment and usage text. With no command it shows the help and exits with 0, and an unknown command prints the help to stderr and exits with 1. v4 printed the help to stdout and exited with 1 in both cases; Feature parity lists the change.

**The command line, as settled in step 2** (`args.c`, `args.h`):

- The command comes first; `-h` and `--help` there mean `help`. Its options follow in any order, mixed with GEN and CLOCKS, each at most once. `--gpu` takes its ADDRESS as the next argument; there is no `--gpu=ADDRESS`. `-h` or `--help` anywhere after a command shows that command's help instead, whatever else is there.
- Each command takes only its own options: `run` takes `--dry-run`, `--json`, `--gpu` and `--force`; `status` takes `--json` and `--gpu`; `prepare` takes `--dry-run` and `--json`; `version` takes `--json`. `undo`, `uninstall` and `install` take nothing, and `help` an optional COMMAND.
- Anything else is an error before any action (S3). An unknown command, or an unknown COMMAND after `help`, prints the overview to stderr, exits with 1 and logs nothing, as in v4. Any other mistake is a failure like any other: on the terminal the command's help, then `[X]` and the reason, on stderr; with `--json` only the result line, code `bad-arguments`. The journal gets the `FAIL:` line either way.
- A wrong or missing GEN or CLOCKS keeps v4's messages, "GEN must be 1, 2, 3 or 4" and "CLOCKS must be low, p0 or none". The other messages are new: "--gpu needs a full PCI address, such as 0000:03:00.0", "egpuctl status doesn't take '--force'" and "--json is given twice". An argument shown in a message has its control codes replaced by `?` and is cut after 40 characters.
- `install` prints why it's gone on stderr and exits with 1, so a script that still calls it notices. That text isn't a failure message, and it isn't logged.
- The exit codes are named in `exit_codes.h`: `EXIT_DONE` (0) and `EXIT_FAILED` (1).
- Every command is written since step 13. The code `not-written-yet`, which marked one that wasn't, is gone with its text.

**What `run` does, in v4's order and with v4's messages**

Checks first. It validates the arguments, requires root, stops under kernel lockdown (`[integrity]` or `[confidentiality]` in `/sys/kernel/security/lockdown`), takes the run lock (H7), then waits up to 10 s for udev to settle.

- It stops if the driver is already loaded (`/sys/module/nvidia` exists). It explains which block is missing and when the driver loaded, from the `NVRM: loading NVIDIA` line in the kernel log.
- It finds exactly one NVIDIA display device (vendor `0x10de`, class `0x0300xx` or `0x0302xx`), unless `--gpu` names it. Then it finds the PCI path from the GPU up to the root port: the PCI addresses in its resolved sysfs path. The port right above the GPU is the second entry.
- It stops if the GPU is bound to a driver, if that port isn't a switch downstream port (PCIe port type 6), or if GEN is above the maximum link speed of the port or the GPU.
- It warns if USB4 low-power states are on (`/sys/module/thunderbolt/parameters/clx` is `Y`) or the modprobe.d block is missing.
- "Before" prints the state: the link's speed and width, then for the port and the GPU the Link Control 2 target, autonomous speed changes, ASPM and L1 substates.

Then the five steps:

1. **Keep the path awake.** `power/control` = `on` for every device on the path and every GPU function; a warning if a port's `power_state` isn't D0.
2. **ASPM and L1 substates off** on every real link of the path, meaning links below a root port or downstream port. First the ASPM bits of Link Control (mask `0x0003`) on every function of the device side, then on the port. Then the enable bits of L1 PM Substates Control 1 (`ECAP_L1PM+08.l`, mask `0x0000000f`), in the same order; v4 used `ECAP_L1PM+04.l` (Feature parity). Each link is reported.
3. **Lock the link.** Link Control 2 gets `0x20 | GEN` under mask `0x002f`, on the port, then the GPU. It waits for training to end: the Link Training bit (`0x0800` of Link Status), polled every 0.1 s for up to 4 s. Then it sets Retrain Link (`0x0020` of Link Control) on the port, waits 0.1 s, waits for training again and waits 0.3 s. The GPU must answer (vendor ID `0x10de`, plus Data Link Layer Link Active where the port reports it), and the speed must be at most GEN. Above GEN means the lock didn't take; below GEN is a warning.
4. **Load the driver.** It syncs the journal, then runs `modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00`, then `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`; a failure of these three is only a warning. After udev settles (30 s at most) and 2 s more, it keeps the path awake again and restores Link Control 2 if the driver changed it. It turns ASPM off again if it came back, checks that the GPU still answers, and warns if the link is now above GEN.
5. **Clocks.** Persistence mode on. `low` limits the graphics clocks to 210–1000 MHz and the power limit to the minimum, rounded up to whole watts. `p0` pins the graphics clocks from min(max, 2000) to max, and the memory clock at its max. `none` keeps the driver's defaults.

Finally it records the result in the state file and syncs the journal. When stdout is a terminal, it prints v4's closing "Ready" text. Any stop prints the reason to stderr, logs it at `err`, syncs the journal and exits with 1; from step 1 on, it records the failure in the state file first. Nothing after a failed check loads the driver (H5).

**The other commands, as v4 does them**

- **status**, in v4's order: v4's "Automatic setup" section becomes the lock record from the state file, and whether it still applies. Then come the supergfxd warning, "Driver autoload blocks" (the boot blacklist in `/proc/cmdline`, the block file, the driver) and "eGPU link state" (the path, the state lines, whether the GPU answers). When the driver is loaded and the link locked, it adds `nvidia-smi` numbers: link gen and width, P-state, clocks, power. Written in step 9, as below.
- **prepare:** it writes `/etc/modprobe.d/egpu-linklock.conf` unless the file already has v4's exact text. It adds the parameters to `GRUB_CMDLINE_LINUX_DEFAULT` unless they're there, after a backup to `/etc/default/grub.egpu-backup`. It rebuilds the menu (`update-grub`, else `grub-mkconfig -o /boot/grub/grub.cfg`) only when `grub.cfg` lacks the parameters. Written in step 10, as below.
- **undo:** it removes `/etc/systemd/system/egpu-linklock.service` and `/etc/udev/rules.d/99-egpu-linklock.rules` if present, then reloads systemd and udev. It removes the modprobe.d file and the parameters from the GRUB file, rebuilds the menu, and prints v4's warning that the resets come back. v4 also deleted its installed copy here; egpuctl leaves it and says so (settled in step 10). Written in step 10, as below.

**How each part is built**

| In v4 | In egpuctl |
| --- | --- |
| `setpci` reads and masked writes | libpci, the library setpci uses: it finds the PCIe and L1 PM Substates capabilities, then reads, masks and writes the same registers at the same widths |
| sysfs files (vendor, class, power, module) | Read and written directly (`sysfs.c`). A value is read whole into a fixed buffer, and one that doesn't fit is an error, never a cut value. Only regular files are read, a link at the end of a path isn't followed, and a FIFO can't make a read hang. The parsers accept exactly what the kernel writes, such as `0x10de` in lowercase hex; lockdown uses v4's test, `[integrity]` or `[confidentiality]` anywhere in the file. `power/control` gets what v4's echo wrote, `on` and a line break, only into a regular file that is there, never through a link (`sysfs_write()`, since step 12) |
| `modprobe`, `udevadm`, `nvidia-smi`, `update-grub`, `systemctl`, `journalctl --sync`, `sync` | Run by absolute path, through posix_spawn (glibc's `pidfd_spawn`), with a fixed environment and a time limit (S4, R1), as under "Running other programs" |
| `dmesg`, to tell when the driver loaded | Reads the kernel log directly, `/dev/kmsg` as dmesg reads it (`kmsg.c`, since step 11) |
| `logger` with priorities | `syslog()` with the tag `egpuctl` and the same priorities |
| Edits to the GRUB file and the modprobe.d file | Backup first, then the new file written whole: a temporary file, sync, then a rename (S6), in `files.c` since step 10 |
| Help text and every message, inside the script | `texts.h`, compiled into the program; the code uses each text by name (C6) |

**Finding the eGPU**, as `egpu.c` does it since step 6 (v4's `discover()`):

- `egpu_find()` returns a result (C3) and fills a `struct egpu`: the GPU, the port above it, the GPU's functions and the PCI path, v4's `GPU`, `DSP`, `GPU_FUNCS` and `CHAIN`. `egpu_fail()` stops with v4's message for a failure, with the code `no-gpu`, `several-gpus`, `gpu-not-found`, `no-gpu-path` or `no-port-above-gpu`.
- The search reads `vendor` and `class` of every entry in `/sys/bus/pci/devices` whose name is a full PCI address in v4's pattern, and counts vendor `0x10de` with class `0x0300xx` or `0x0302xx`. A device whose vendor or class can't be read doesn't count, and a folder that can't be read to its end counts as no GPU. The GPUs found are sorted by address, as v4's glob sorted them. "Several NVIDIA GPUs found" lists the first 16, then " ...", and names `--gpu`: "Choose one: sudo egpuctl ... --gpu <address>".
- `--gpu` skips the search, as v4's `EGPU_GPU` did, so it takes any device on the bus; its entry only has to lead to a device folder.
- The functions are the eight addresses that differ from the GPU's in the function number only, where they are on the bus: the same addresses, in the same order, as v4's glob `DDDD:BB:DD.*`.
- The path comes from `realpath()` of the GPU's entry, read from its end while each part is a full PCI address. It must end with the GPU itself, since a device's folder is named by its address, and it needs the GPU and at least the port above it. It holds up to `PATH_MAX / 13` devices, as many as any resolved path can, so no path is ever cut.

**PCI registers**, as `pcie.c` reads them since step 7:

- libpci reads each device's configuration space from `/sys/bus/pci/devices/ADDRESS/config`, through its sysfs method only. Left to choose, libpci could fall back to I/O ports or `/dev/mem`, past the kernel. A read opens the config file read-only; only a write has libpci open it read-write, for that write alone, as libpci's `writeable` stays 0. strace in the fake system showed it in step 12 (`O_RDONLY` for every read; for a write, the read `O_RDONLY`, then `O_RDWR` and one `pwrite64` of the register's width), and the `registers` test reads every register through a read-only mount. So status and a dry run never open one for writing.
- Writes since step 12: `pcie_write()` does setpci's masked write `REG=VALUE:MASK`. It finds the capability afresh, reads the register (H3: one that can't be read isn't written: `absent` or `unreadable`), then writes `(old & ~MASK) | (VALUE & MASK)` at the register's width (H2), through `pci_write_word()` or `pci_write_long()`. Bits of VALUE and MASK past the width don't count (since step 15, found by the fuzz target's model; v4's masks never have any), so the value written, which the lock record keeps, is what the register holds. A write libpci reports failed gives the status `PCIE_WRITE_FAILED`; setpci ignored it, so v4 never noticed a refused write. Only the three registers v4 writes can be written: Link Control, Link Control 2 and L1 PM Substates Control 1; any other is refused untouched, Link Status among them, whose status bits a write would clear.
- The seven registers v4 reads are an enum, each with its capability, offset, width (v4's `.w` or `.l`, H2) and setpci's name, such as `CAP_EXP+30.w`, which egpuctl shows as it is. The offsets and field masks are named constants with the PCIe specification's names in `pcie_regs.h` (C4); `test_pcie` checks each against libpci's own `header.h` at compile time. Since step 9 the lock's own mask is one too, `PCIE_LINK_CONTROL_2_LOCK` (v4's `002f`).
- Each read starts afresh, as v4 ran setpci for each: libpci looks for the capability again, then reads the register. The result is a value, `absent` (the device answers but hasn't the capability) or `unreadable`: the read failed or gave all ones (H3), or the capability lies where none can be. A standard capability must lie between 0x40 and 0xff, an extended one between 0x100 and 0xfff, and the register within that part, so a malformed device can't point a read, or later a write, into the header.
- v4's words for values: `gen_name`, `type_name`, `link_line`, `lnkctl2_line`, `aspm_line` and `l1ss_line`, with v4's words when a register can't be read ("unreadable", "LnkCtl2 unreadable", "ASPM ?", "no L1 substates"), and `port_type`, `max_gen` and `cur_gen`, which give 0 then, as v4's did. The lines built from them (`show_state`, `report_link`) come with the commands that print them.
- libpci's warnings are dropped: a failed read already shows as all ones, and stderr stays clean for `--json`. Its errors, in practice only running out of memory, fail with the code `pci-error`.
- libpci and the environment: `pci_alloc()` reads `XDG_CACHE_HOME`, only to name the cache file for DNS lookups of device names, and libpci uses libudev only for name lookups too. egpuctl never looks up names, so neither touches what it does; S2 under the requirements has the rest.

**Running other programs**, as `program.c` does it since step 8:

- egpuctl runs only the programs in one table, each by its absolute path in `/usr/bin` (on Manjaro `/bin`, `/sbin` and `/usr/sbin` lead there): `journalctl`, `sync`, `modprobe`, `udevadm`, `nvidia-smi`, `systemctl`, `update-grub` and `grub-mkconfig`. The first argument is the program's name, as a shell passes it: `/usr/bin/modprobe` is a link to kmod, which acts by that name. `program_installed()` tells whether one is there, as v4's `command -v` did: a regular file egpuctl may execute. bash's `command -v` also reports one it can't execute, when it finds no other (found in step 14, Feature parity).
- `sync` is a program here, as in v4's `flush_logs()`, not a call to `sync()`: a sync that hangs on a disk then has a time limit like everything else (R1), and the tests never flush the real disks.
- They start through glibc's `pidfd_spawn()`, `posix_spawn()` that returns a file descriptor for the new process (a pidfd) instead of its number. egpuctl waits for the process and signals it through that descriptor, which can never reach another process that got the number later. Never through a shell, never by a PATH search; the `hardening` test checks that egpuctl imports nothing else that starts programs (S4).
- Every program starts the same way, whatever egpuctl was started with: exactly the arguments it's given; the environment `PATH=/usr/bin` and `LC_ALL=C`, nothing else (PATH for the scripts: update-grub runs grub-mkconfig, which runs many more); the folder `/`; stdin `/dev/null`; no signal blocked or ignored (egpuctl itself ignores SIGPIPE, R2); no other file open; and a session of its own, so it has no terminal, and egpuctl can stop it together with whatever it starts.
- Output, as v4 redirected it: discarded (`>/dev/null 2>&1`), stdout alone (`$(cmd 2>/dev/null)`), or stdout and stderr in the order written (`$(cmd 2>&1)`). egpuctl keeps up to 8 KB, as bash's `$(...)` gives it: NUL bytes dropped, trailing line breaks removed. More is read to the end and dropped, and the result says it was cut (C2). A program gets at most 8 arguments, 1 KB in all.
- Every run has a time limit in seconds, set by the caller (R1). At the limit, the program's process group gets SIGTERM, and SIGCONT so that a stopped program can act on it; 2 s later SIGKILL. A program still there 2 s after that is waiting in the kernel, where no signal reaches it, as modprobe does when a driver hangs while loading: egpuctl stops waiting for it, leaves it running and goes on. When a program ends, whatever it left running in its group is killed, so nothing runs on without a limit and egpuctl never waits for it.
- `program_run()` reports as a warning a program that couldn't start, ran past its limit and was stopped, or couldn't be stopped: "modprobe did not finish within 60 s and could not be stopped: it is waiting in the kernel, so it was left running". How a program ended by itself, its exit code or a signal, is for the caller to judge. It never stops egpuctl, so `output_fail()` can use it.
- It sets SIGCHLD back to its default first: had whoever started egpuctl ignored it, the kernel would reap each program at once, and egpuctl couldn't learn how it ended.
- In a session of its own, a program doesn't get Ctrl+C from the terminal: Ctrl+C stops egpuctl, and the program it was waiting for runs on without it, to its own end. v4's Ctrl+C reached both. Settled in step 12: outside the lock, Ctrl+C ends egpuctl at once, as in v4; during the lock, R3 holds it, the journal's sync before the retrain included (under "run"). Settled in step 13: R3 holds it while the driver loads too, through step 4's checks, so a modprobe it would have left loading on its own is always followed by them; step 5, the clocks, isn't held.
- Its first user is the journal's sync, `journalctl --sync` (10 s) then `sync` (60 s). The other programs come with their commands, each call with its own limit: in `run`, `udevadm settle` 15 s before the checks and 35 s after the driver's load, `modprobe` 60 s, `nvidia-smi` 60 s.
- `program_show_output()` (since step 10) shows each line a program printed as a message, where v4 let the program print to the terminal: status's nvidia-smi, prepare's and undo's update-grub, undo's systemctl and udevadm. A last line that was cut says so (C2).

**status**, as `status.c` does it since step 9, in v4's order and with v4's lines:

- First v4's `preflight()` (`host.c`, shared with the commands to come): "Please run with sudo." (`not-root`) unless the effective user is root, then the lockdown check (`lockdown`), which stops `status` too, as in v4. v4's check for setpci is gone. A lockdown file that can't be read stops nothing, as v4's `[[ -r ]]`.
- `== Link lock`, where v4 had `== Automatic setup`: the lock record (`record.c`, under Interface). No record: "In this boot: no lock recorded ('sudo egpuctl run 4 none' locks the link and loads the driver)". A run that failed: a warning with its message and when it ran, "In this boot, the last run FAILED (754 s after boot): …". A run that succeeded: "In this boot: Setup finished: Gen4 lock, clocks=none (754 s after boot)", then whether the lock still applies: "The lock still applies: the same GPU, and Link Control 2 still holds it", or a warning that it is lost, "the GPU went away or came back since", or "Link Control 2 of 0000:03:00.0 no longer holds it (target 32GT/s (Gen5), autonomous speed changes on)", both with "Don't use the eGPU; reboot." A record it can't read gets "The lock record /run/egpuctl/state.json can't be read". v4's line about starting the boot service is gone with the service.
- Then v4's `warn_conflicts()`: `systemctl is-enabled supergfxd.service`, and only if that fails `systemctl is-active supergfxd.service`, output discarded, 10 s each. Either succeeding gives v4's three warnings. Without systemctl there is no warning, as v4's calls failed quietly.
- `== Driver autoload blocks`, v4's three lines. The boot blacklist is "modprobe.blacklist=nvidia" anywhere in `/proc/cmdline`, as `grep -F`. The block for apps is a line that starts with "install nvidia /bin/false" in `/etc/modprobe.d/egpu-linklock.conf`, as `grep '^…'`; a link at the end of that path is followed, as v4's `[[ -f ]]` and modprobe follow it (`sysfs_read_followed()`). Both files are read whole, up to 64 KiB, enough for any command line with a bootconfig; one that doesn't fit, or can't be read, holds no block. The driver is loaded when `/sys/module/nvidia` is a folder.
- Then it finds the eGPU and stops there with v4's message, with no box say, after the blocks, as v4.
- `== eGPU link state`: the path, v4's `show_state()` lines and `check_alive()` (`link.c`): "GPU answers on the bus", or the warning "GPU does NOT answer on the bus". `link_read()` reads each register `show_state()` shows once, so the lines and the JSON come from the same values; `pcie_*_words()` gives v4's words for a register already read.
- nvidia-smi only when the driver is loaded, nvidia-smi is installed, the GPU answers, and Link Control 2 of the port and of the GPU has autonomous speed changes off. Waking a GPU whose link isn't locked can change its speed, which resets the laptop, and one that doesn't answer would keep nvidia-smi waiting; then a warning says why it didn't run: "nvidia-smi not run: the link isn't locked, so waking the GPU could reset the laptop" or "… the GPU doesn't answer". The query is v4's, `--query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,clocks.gr,clocks.mem,power.draw --format=csv`, with a 20 s limit; each line it prints, stdout and stderr in order, is a message. `nvidia.c` reads the header and one line of six values for the JSON; anything else gives `"nvidia":null`.
- It changes nothing, so it takes no run lock. With `--json` the result line, text "Status of the eGPU at 0000:03:00.0", carries what it found (under Interface). It exits with 0 whenever it got this far, whatever nvidia-smi did.

**prepare and undo**, as `blocks.c` does them since step 10, in v4's order and with v4's lines:

- Both start with v4's `preflight()`: root, then kernel lockdown, which stops them too, as in v4.
- **prepare**, under `== Blocking automatic loading of the NVIDIA driver`:
    - First `/etc/default/grub`, read whole (`files.c`, below). Not there, or not a regular file, gives v4's "/etc/default/grub not found" (`grub-file-missing`), before anything changes. One longer than 64 KiB gives "Could not read /etc/default/grub: it is longer than 64 KiB" (`file-read-failed`, new).
    - The block file is in place when it holds v4's `MODCONF_TEXT` as v4 compares it, `"$(<"$MODCONF")" == "$MODCONF_TEXT"`: NUL bytes dropped and the line breaks at its end removed, a link followed. Then "Block for apps / nvidia-modprobe: already in place (…)"; otherwise it is written with v4's text byte for byte (`HOST_BLOCK_TEXT` in `host.h`), root's and readable by all: "Created /etc/modprobe.d/egpu-linklock.conf". With v4's own text, v4 and egpuctl each find the other's block in place, so switching between them changes nothing.
    - The parameters are there when they are anywhere in the GRUB file, as `grep -F` finds them, in a comment too: "Boot parameters: already in /etc/default/grub". Otherwise a line must start with `GRUB_CMDLINE_LINUX_DEFAULT=` and a quote, or v4's "No GRUB_CMDLINE_LINUX_DEFAULT line in …" (after the block file, as in v4). The edit is v4's sed, byte for byte (`grub.c`): the parameters and a space after the quote of every such line, and a last line without a line break left so. It is made in memory, in 128 KiB, or "Editing /etc/default/grub failed". Then the backup, `/etc/default/grub.egpu-backup`, as v4's `cp -a`: the old file's bytes, owner, group, permissions and times. Then the new file, with the old one's owner, group and permissions, as `sed -i` leaves them: "Added to the kernel command line: …" and "Backup of the old file: …".
    - The menu is up to date when `/boot/grub/grub.cfg` holds the parameters, searched 4 KiB at a time however long it is, a link followed: "GRUB menu already up to date". Otherwise `update-grub` runs, or where it is missing `grub-mkconfig -o /boot/grub/grub.cfg`, each with a limit of 5 minutes (R1), and v4's "Neither update-grub nor grub-mkconfig found" (`no-grub-tool`) and "Updating GRUB failed" (`grub-update-failed`). v4 let it print to the terminal as it went; egpuctl says "Updating the GRUB menu with update-grub" first, then shows each line it printed, stdout and stderr in order, as a message once it has finished, as status shows nvidia-smi's.
    - v4's closing text ends it on the terminal, without its last line, which pointed to `install`: "== Done. Reboot now. After the reboot the eGPU stays unused until you run:", then "sudo egpuctl run 4 none". With `--json` the result line's text is "Done. Reboot now.", and it carries no data.
    - `--dry-run` reads everything prepare reads and stops where prepare would stop, but writes nothing and runs no program, apart from the journal's sync after a failure, as every failure does. Its step reads "Blocking automatic loading of the NVIDIA driver (dry run)", and each change becomes a "Would": "Would create …", "Would add to the kernel command line: …", "Line 6 would read: GRUB_CMDLINE_LINUX_DEFAULT='…'" for each line it would change (a byte that isn't printable ASCII shown as `?`), "Would back up the old file as …" and "Would update the GRUB menu with update-grub". It ends with "== Dry run: nothing was changed.", which is also the result line's text with `--json`.
- **undo**, under v4's two steps; it takes no `--json`:
    - `== Removing the automatic setup`: v3's and v4's udev rule, then their unit, each removed if it is a regular file as v4's `[[ -f ]]` sees it (for a link to one, the link goes): "Removed …". Then, always and if installed, `systemctl daemon-reload` (60 s) and `udevadm control --reload` (10 s): their stdout shows, their stderr and how they end don't, as v4's `2>/dev/null || true`. If the copy of itself that v3 or v4 installed is in `/usr/local/sbin`: "Kept /usr/local/sbin/egpu-linklock, which egpu-linklock installed: delete it by hand once you no longer need it". v4 deleted it; keeping it was settled in step 10.
    - `== Removing the driver-autoload blocks`: the block file removed, or "/etc/modprobe.d/egpu-linklock.conf is not there; nothing to remove". The GRUB file is read as for prepare, after that, as in v4. If it has the parameters, v4's awk (`grub.c`): in every line the first "PARAMS " goes, or where there is none, the first "PARAMS", and every line ends with a line break. The file is written whole with the old one's owner, group and permissions, without a backup, as in v4: "Removed from the kernel command line: …"; otherwise "The boot parameters are not in /etc/default/grub; nothing to remove". Then the menu is rebuilt, always, as in v4.
    - v4's closing text: "== Done. Reboot to return to the normal setup. Note: without the link lock, …".
- A file that can't be read, written or removed gives its reason first, as a warning in the C library's words, as v4's tools printed theirs before v4's message: "/etc/default/grub.egpu-backup: Is a directory", then "Could not back up /etc/default/grub" (`backup-failed`). The other messages: "Could not write …" and "Editing … failed" (`file-write-failed`), "Could not remove …" (`file-remove-failed`), "Could not read …" (`file-read-failed`).
- Lines are read as sed reads them: a NUL byte is part of a line. v4's grep took a GRUB file with one for binary and split its lines there; its sed then changed nothing.
- Both take the run lock (H7) since step 13, right after v4's `preflight()`, as proposed in step 10; prepare's dry run, which changes nothing, doesn't.

**run**, as `run.c` does it since step 11 (its checks and its dry run), step 12 (steps 1 to 3, the lock) and step 13 (steps 4 and 5, the run lock and the lock record), in v4's order and with v4's lines.

- First v4's `preflight()`, root then kernel lockdown, as for status. Then, but for a dry run, the run lock (H7, `runlock.c`, below): "Another egpuctl run, prepare or undo is running. Try again once it has finished." (`busy`). Then `udevadm settle --timeout=10`, output discarded, with a limit of 15 s (R1), since udevadm gives up after 10 s itself; without udevadm nothing runs, as v4's call failed quietly.
- `== Checks`, in v4's order:
    - The driver loaded (`/sys/module/nvidia` is a folder) gives one of v4's three `explain_loaded()` failures (`driver-already-loaded`): the block file missing, else the boot blacklist missing, else both in place. Each says when the driver loaded, " (it was loaded 9 s after boot)": the first record in the kernel log whose message holds "NVRM: loading NVIDIA", in whole seconds since boot, as v4's `dmesg | grep -m1 | sed` gave them. A log that can't be read, or has no such record, gives no time, as in v4. v4's texts name egpuctl's commands, "Fix: run 'sudo egpuctl prepare', which blocks that too, then reboot." and "('sudo egpuctl prepare' runs it again)", and its journal tag, `grep -m8 -iE 'nvidia|NVRM|egpuctl'`.
    - The eGPU, found as status finds it (`egpu.c`), with v4's failures.
    - The GPU bound to a driver, its `driver` entry a link as v4's `[[ -L ]]` sees it: "The GPU is already bound to the 'vfio-pci' driver. Run 'sudo egpuctl prepare', reboot, then try again." (`gpu-bound`). The name is the last part of where the link leads, its control codes shown as `?`.
    - The port above the GPU: "Cannot read the PCIe capability of 0000:02:00.0" (`port-unreadable`), then, unless `--force`, "0000:00:01.1 above the GPU is a root port, not an eGPU switch port. Stopping." (`not-switch-port`).
    - v4's two warnings, pointing to `prepare`: USB4 low-power states on (thunderbolt's `clx` is `Y`), and the block file not in place.
    - "GPU 0000:03:00.0 (functions: 0000:03:00.0 0000:03:00.1)" and the path. Then GEN against the highest speed of the port and of the GPU, both read first as v4's `$(...)` did: "Gen4 is above what this link supports" (`gen-too-high`). A speed that can't be read is 0, as in v4.
- `== Before`: v4's `show_state()` (`link.c`), as status shows it.
- **The dry run** (`--dry-run`) then goes through v4's five steps, the titles ending in " (dry run)", and shows each write instead of making it: "Would write 0000:02:00.0 CAP_EXP+30.w=0024:002f: 0004 -> 0024". The write is in v4's setpci notation, REG=VALUE:MASK as v4 passed it, or `power/control=on`; then what is there now and what the write would leave there, with " (no change)" when they are the same (H6). The programs steps 4 and 5 would start read "Would run modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00", from the same arguments the run will pass. What the run checks after a step's writes, which a dry run can't, is one "Would then ..." line. It ends with "== Dry run: nothing was changed.", which with `--json` is the result line's text.
    - 1/5: power/control of every device on the path, then of every function of the GPU, where egpuctl may write it (v4's `[[ -w ]]`). The GPU is in both lists, so it comes twice, as in v4. The run then checks each device's power_state, which depends on these writes; the dry run can't.
    - 2/5: every real link, one below a root port or a switch downstream port: ASPM Control off (`CAP_EXP+10.w=0000:0003`) on every function of the device below, then on the port; then the enable bits of L1 PM Substates Control 1 (`ECAP_L1PM+08.l=00000000:0000000f`) on those that have the capability, in the same order.
    - 3/5: Link Control 2 (`CAP_EXP+30.w=0024:002f` for Gen 4) on the port, then on the GPU; then Retrain Link on the port (`CAP_EXP+10.w=0020:0020`).
    - 4/5: modprobe for each module, in v4's order, then "Would run udevadm settle --timeout=30" where udevadm is installed (since step 13). 5/5: `nvidia-smi -pm 1`, then for `low` `nvidia-smi -lgc 210,1000` and the power limit, for `p0` the pinned clocks, said in words, as their values come from nvidia-smi only once the driver is loaded. Without nvidia-smi, v4's warning "nvidia-smi not found; clocks untouched". Last, "Would record how the run ended in /run/egpuctl/state.json" (since step 13).
    - Each write starts by reading its register, as setpci's masked writes do. The plan is in sequence: where the run writes a register twice, the second write starts from what the first would leave. That happens on the port, whose Link Control step 2 changes before the retrain, and on the GPU, whose power/control step 1 writes twice; so the dry run keeps what it would write to those two devices, and to no other.
    - A register that can't be read isn't written (H3): a warning, "Cannot write 0000:03:00.1 CAP_EXP+10.w=0000:0003: it doesn't answer" (all ones, or its capability where none can be) or "...: it doesn't have that register" (no PCI Express capability). Then, as v4 did after its `wr` failed, ASPM and L1 substates go on, and the lock and the retrain stop with v4's "Could not write Link Control 2 on ..." or "Could not trigger link retraining on ..." (`write-failed`). The dry run stops there too.
    - It runs no program but udevadm settle, and the journal's sync after a failure, and changes no file: it takes no run lock and writes no lock record. The `run` test checks every file of the fake system after each run.
- **H1, the target checked again** (since step 12): before each step's writes, steps 1, 2 and 3, and again right before the retrain, which follows the waits and the sync; since step 13 also before step 4's writes, once the driver is loaded. The GPU's sysfs folder must be the one the checks found, by its inode (`record_inode()`, as the lock record keeps it): a box that drops and comes back puts new devices at the same addresses, with the same IDs and their registers as they start out, and only the inode tells. Then the GPU must answer with NVIDIA's vendor ID, its path, found again, must have the same port above it, and that port must be a switch downstream port, unless `--force`. The failures: "The GPU 0000:03:00.0 went away or came back since the checks.", "The GPU 0000:03:00.0 no longer answers as an NVIDIA GPU." and "0000:02:00.0 is no longer the port above the GPU 0000:03:00.0.", each followed by " Nothing more is written, and the driver was NOT loaded. Run it again once the box has settled." (`gpu-changed`, new); for the port, v4's own two failures again. A dry run checks the same. Once the driver is loaded, the lock is lost when the target changed, so the failures say to reboot, with the code `gpu-lost-after-load` (its next step, a reboot): "The GPU 0000:03:00.0 went away or came back since the lock." and "0000:02:00.0, the port above the GPU 0000:03:00.0, changed since the lock." (its path, or its type), each followed by " The driver is loaded, so the lock is lost: nothing more is written. Don't use the eGPU; reboot."; a GPU that doesn't answer gets v4's own "The GPU stopped answering after the driver loaded. Don't start anything on it; reboot."
- **The writes are made, and silent**, as v4's were: what they did shows in the lines that follow them. A register that can't be read isn't written (H3), and a write that fails gives a warning too: "Cannot write 0000:03:00.1 CAP_EXP+10.w=0000:0003: the write failed". Then, as v4 did after a failed `wr`, ASPM and L1 substates go on, and the lock and the retrain stop with v4's failure.
- **1/5**, v4's `keep_awake()`: `power/control` gets "on" on every device on the path, then on every function of the GPU, where egpuctl may write it (`[[ -w ]]`), and only into a regular file there (`sysfs_write()`). A write that fails gives v4's "Could not disable runtime suspend on ...". Then each device on the path must be in D0: v4's "0000:00:01.1 is in power state D3hot (expected D0)"; a `power_state` that isn't there is passed over, one that can't be read shows as "unreadable".
- **2/5**: the writes as the dry run shows them, then v4's `report_link()` for each link: "link 0000:02:00.0 -> 0000:03:00.0: port ASPM off, device ASPM off, no L1 substates".
- **3/5**, v4's lock: Link Control 2 on the port, then on the GPU. Then v4's `wait_training()`: the port's Link Training bit, polled every 0.1 s, 40 times at most (R1), else v4's warning "Link was still training before the retrain". The journal's sync (R4), the target checked again (H1), Retrain Link on the port; 0.1 s, `wait_training()` again, else "Link did not report training finished within 4 s"; 0.3 s. Then v4's `check_alive()`: the GPU's vendor ID, and the port's Data Link Layer Link Active where it reports it, else "The GPU did not come back after retraining. The driver was NOT loaded. Reboot (box connected) before trying again." (`gpu-lost-after-retrain`). Then the GPU's speed: above GEN v4's "The link is at 16GT/s (Gen4); the lock did not take. The driver was NOT loaded." (`lock-not-taken`), below GEN v4's warning "The link trained at 8GT/s (Gen3), below the requested 16GT/s (Gen4)". Last, `show_state()`. On this laptop the lines are those v4 logged on Nov 22.
- **4/5**, v4's driver (since step 13): the journal's sync (R4), then v4's `load_mod()` for each module in v4's order, `modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00`, then `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`, stdout and stderr kept, 60 s each (R1). A module is loaded when its folder is in `/sys/module`, as v4 judged it, and modprobe ended by itself, within its limit; one stopped at its limit or left running hasn't loaded. Otherwise what modprobe printed, if anything, is one warning, as v4's `warn "$out"`; then nvidia stops the run with v4's "Loading the nvidia module failed (see: sudo dmesg | tail -n 40)" (`driver-load-failed`), and each of the others gives v4's warning "Loading nvidia_uvm failed". Then `udevadm settle --timeout=30` (35 s, and nothing without udevadm), 2 s, and the target checked again (H1). Then v4's checks: `keep_awake()` again, its warnings too; Link Control 2 of the port and the GPU, v4's "Cannot read Link Control 2 of ..." or, where the lock's bits aren't the lock, "The driver changed Link Control 2 on ...; restoring the lock" and the lock written again, a write that fails only warning; ASPM, where the port's or the GPU's is on, "ASPM was re-enabled on ...; turning it off again" and step 2's writes on every link again; `check_alive()`, else v4's "The GPU stopped answering after the driver loaded. Don't start anything on it; reboot." (`gpu-lost-after-load`); a speed above GEN, v4's warning "The link is now at 32GT/s (Gen5), above the lock. Don't use the eGPU; reboot and report this."; last `show_state()`.
- **5/5**, v4's `set_clocks()` (since step 13), each nvidia-smi call 60 s (R1), its output discarded as v4's: without nvidia-smi v4's warning, "nvidia-smi not found; clocks untouched". Then `nvidia-smi -pm 1`, else "Could not enable persistence mode". `none`: "Clocks and power left at driver defaults". `low`: `-lgc 210,1000`, "GPU clocks limited to 210-1000 MHz" or "Could not limit GPU clocks"; then the minimum power limit from `--query-gpu=power.min_limit --format=csv,noheader,nounits`, read as v4's `head -n1 | tr -d ' '` and `^[0-9]+(\.[0-9]+)?$` read it, rounded up to whole watts as v4's awk did, then `-pl 63`, "Power limit set to the minimum, 63 W" or "Could not lower the power limit"; a minimum that isn't a number, "Could not read the minimum power limit". `p0`: the maximum graphics and memory clocks, both asked first, each `^[0-9]+$`; then `-lgc 2000,3090` from the lower of the maximum and 2000 MHz, "GPU clocks pinned to 2000-3090 MHz" or "Could not pin GPU clocks", and `-lmc 14001,14001`, "Memory clock pinned to 14001 MHz" or "Could not pin the memory clock"; maximums it can't read, "Could not read the maximum clocks; P0 pinning skipped". A query that ran past its limit counts as one it can't read; the numbers are decimal, up to 999999999 once rounded up too, read by `nvidia_parse_number()` (in nvidia.c since step 15, so its fuzz target reaches it; in run.c before).
- **The end** (since step 13): v4's "Setup finished: Gen4 lock, clocks=none", the lock record (below), the journal's sync (R4), and when stdout is a terminal (v4's `[[ -t 1 ]]`), v4's closing text after a blank line, never in the journal: "== Ready. The eGPU link is locked at 16GT/s (Gen4) and the NVIDIA driver is loaded.", how to start games with prime-run, and the reset hints, `sudo journalctl -b -1 -t egpuctl   (how far egpuctl got)`, where v4 said "this script". With `--json` the result line's text is "Setup finished: Gen4 lock, clocks=none", without data.
- **R3**, held signals: from the first Link Control 2 write to the end of step 4, SIGINT (Ctrl+C), SIGTERM, SIGHUP and SIGQUIT are blocked (`sigprocmask`). At the end of step 3, one that came stops the run there, before anything loads the driver: "Stopped by SIGINT, held until the lock was done: the link is locked, but the driver was NOT loaded." (`interrupted`, new). One that came while the driver loaded stops it at the end of step 4, once the driver is checked (since step 13): "Stopped by SIGINT, held until the driver was checked: the link is locked and the driver is loaded, but persistence mode and the clocks were not set." (`interrupted`). One egpuctl ignores, as under nohup, or one that was blocked when egpuctl started, wouldn't have stopped it, so it doesn't count. Then the old signal mask is back. A failure inside the window ends the run with its own message, the signal dropped. The window holds the syncs and the programs of steps 3 and 4 too, so a program that hangs holds Ctrl+C for its time limit, with 4 s more to stop it: 10 s for journalctl and 60 s for sync, 60 s for each modprobe, 35 s for udevadm. Outside the window, Ctrl+C ends egpuctl at once, as in v4: in step 5 too, which leaves the clocks partly set and no lock record written.
- **R4**: `journalctl --sync` and `sync` right before the Retrain Link write, after the Link Control 2 writes and the first training wait, so a reset in the retrain leaves the journal up to there, step 3's title and its warnings included. The `run` test copies the port's and the GPU's config files from inside the fake journalctl to show it: the lock written on both, the retrain not yet. Since step 13 also v4's own two: before the driver loads, at the start of step 4, and at the end.
- **The lock record** (since step 13, `record.c`): from step 1 on, the run records how it ended, on success or failure, in `/run/egpuctl/state.json` (under State file): a failure through `output_fail()`'s hook (`output_on_fail()`), before the failure is printed, so the tray finds the record once the result is out. A run that stops in its checks changed nothing and leaves the record as it was: so a second run after a lock, which finds the driver loaded, doesn't hide the lock from status and the tray. A record that can't be written gives a warning, "Could not write the lock record /run/egpuctl/state.json: Is a directory", and the run's own result stands. A run killed by SIGKILL, or by Ctrl+C in step 5, writes none.

**The run lock (H7)**, as `runlock.c` takes it since step 13:

- `run`, `prepare` and `undo` take it right after v4's `preflight()`, root and lockdown, before anything else, udevadm settle included. `status` and the dry runs change nothing and take none, so they run alongside, as settled for status in step 9.
- It is an exclusive `flock()` on `/run/egpuctl/lock`, without waiting (`LOCK_NB`): one held already gives "Another egpuctl run, prepare or undo is running. Try again once it has finished." (`busy`), with nothing read or changed. It holds until egpuctl exits, however it exits, so it is never left behind, and no program egpuctl starts inherits it (`O_CLOEXEC`, and program.c closes the rest), not even one left running in the kernel.
- `/run/egpuctl` holds the lock and the lock record. egpuctl makes it if it isn't there, and every time makes it root's and 0755 (`fchown()`, `fchmod()`), whatever the umask or whoever made it, so the tray can read the record and only root can write in it. The lock file is root's and 0600. A link in the place of either is never followed (S6): "/run/egpuctl: Not a directory", then "Could not take the run lock /run/egpuctl/lock" (`file-write-failed`), as for any file egpuctl can't write.

**Files in /etc and /boot**, as `files.c` handles them since step 10 (S6):

- They are read for what they hold, as v4 read them: a link at the end of a path is followed, as v4's `[[ -f ]]`, grep and sed follow one, and only a regular file counts. A file read whole holds at most 64 KiB, of any bytes. Only root can write any of them (S2).
- A file is written whole: a temporary file next to the old one, `NAME.egpuctl-XXXXXX`, made by `mkostemp()`, which never follows a link; its data; its owner, group and permissions set (`fchown()`, `fchmod()`), never left to the umask; for a backup, the old file's times (`futimens()`); synced; renamed over the old name, which replaces a link there instead of following it; then the folder synced. A failure removes the temporary file and leaves the old file as it was. A crash leaves the old file, at worst with the temporary file beside it, a name that modprobe and grub-mkconfig pass over.
- A file egpuctl makes, the block file, is root's and readable by all (0644); an edited file keeps the old one's owner, group and permissions.
- A file is removed with `unlink()`, which removes a link itself.

**Output format**, as v4's: a step is a blank line and `== Title`; a message is `  text`; a warning is `  [!] text` on stderr; a failure is a blank line and `[X] text` on stderr. In the journal the same texts read `== Title`, `text`, `WARN: text` (warning level) and `FAIL: text` (error level). Messages that name a command name egpuctl's, so v4's `install` becomes `prepare`.

How `output.c` does it, since step 3:

- A numbered step prints as `== 1/5 Title`, as v4's titles did; a step without a number as `== Title`.
- The journal gets tag `egpuctl`, facility user, with the PID. Steps and messages go at notice, which was logger's default for v4.
- stdout is line-buffered and SIGPIPE is ignored, so a run finishes even when its reader is gone (R2). Write errors on stdout and stderr are ignored on purpose, since the journal keeps the record.
- A message is formatted into a 2048-byte buffer. A longer one is cut and ends with " [message cut]", so a cut is never silent (C2).
- A failure prints, logs, syncs the journal as v4's `flush_logs()` does, `journalctl --sync` then `sync` (since step 8), and exits with 1.
- Once the result is out, the result line or the failure on the terminal, any later message goes to the journal only, so the result line stays the last line. A warning from the journal's sync after a failure lands there.
- v4's closing texts, which it printed with `cat` outside its log (prepare's and undo's "== Done. …", and later run's "Ready"), go through `output_closing()` since step 10: on the terminal, after a blank line, before the result; never in the journal, and nothing with `--json`.

## Interface between the programs

The two programs share a command line, exit codes, JSON lines on stdout and one state file.

**Calling the helper**

- The tray runs `pkexec /usr/bin/egpuctl run 4 none --json`, with GEN and CLOCKS from its settings. Only those fixed words and digits are passed.
- pkexec asks for the password in Plasma's own dialog, every time (polkit's default for pkexec).
- pkexec resets the environment and passes stdout and stderr through to the tray.
- A second call while one is running is refused with `busy`, whether it comes from the tray or a terminal.

**Exit codes**

| Code | Meaning |
| --- | --- |
| 0 | Done |
| 1 | Failed, as in v4; with `--json`, the result line says why |
| 126 | From pkexec: the user closed the password dialog |
| 127 | From pkexec: not authorized, or pkexec itself failed |

The helper never exits with 126 or 127, so the tray can tell them apart.

**JSON output (`--json`)**

- One JSON object per line on stdout, and nothing else on stdout or stderr. The human-readable messages still go to the journal.
- The format was fixed in step 3 (`output.h`) and stays. Every object starts with `"v":1` (the interface version) and its `"event"`, then that event's members in this order:

```
{"v":1,"event":"step","n":1,"total":5,"title":"..."}
{"v":1,"event":"info","text":"..."}
{"v":1,"event":"warn","text":"..."}
{"v":1,"event":"result","ok":false,"code":"gen-too-high","text":"..."}
```

- In a step, `n` 0 means a step without a number, such as "Checks", and `total` 0 a command without numbered steps.
- `result` is always the last line, on success too: `"ok":true,"code":"done"`. Nothing follows it; a message after it goes to the journal only. A command that reports data adds its members to its result line. `version --json` prints `{"v":1,"event":"result","ok":true,"code":"done","text":"egpuctl 1.0.0-dev (interface 1)","version":"1.0.0-dev","interface":1}`, and `status --json` adds the fields below.
- With `--json`, even a wrong command line ends in a result line, as long as the command takes `--json`.
- `prepare --json` (since step 10) prints its messages, `update-grub`'s lines among them, then a result line without data: "Done. Reboot now.", or with `--dry-run` "Dry run: nothing was changed.".
- `run --dry-run --json` (since step 11) prints its messages, each planned write and program an info line, then the result line "Dry run: nothing was changed.", without data. Without `--dry-run` (whole since step 13), `run --json` prints its messages, then the result line "Setup finished: Gen4 lock, clocks=none", without data, or its failure; what the tray needs besides is in the lock record, written before the result line.
- Strings are escaped so every line is valid JSON in plain ASCII: control codes as `\u00XX`, and any byte outside ASCII as `\ufffd`. A line is built in a fixed 16 KB buffer that always holds a whole message, and a line that doesn't fit is never printed cut.
- The codes follow v4's stopping points (`output.h` quotes v4's message for each). A name never changes once released; new ones may be added.
    - The brief's list: `not-root`, `lockdown`, `busy`, `driver-already-loaded`, `no-gpu`, `several-gpus`, `gpu-bound`, `not-switch-port`, `gen-too-high`, `write-failed`, `gpu-lost-after-retrain`, `lock-not-taken`, `driver-load-failed`, `gpu-lost-after-load`.
    - Added in step 3: `done` (success), `bad-arguments`, `gpu-not-found` (a `--gpu` address that isn't on the bus), `no-gpu-path`, `no-port-above-gpu` and `port-unreadable` (v4's "Cannot read the PCIe capability").
    - For prepare and undo: `grub-file-missing`, `no-grub-cmdline`, `backup-failed`, `file-write-failed`, `file-remove-failed`, `no-grub-tool` and `grub-update-failed`.
    - Added in step 7: `pci-error`, libpci stopped with an error (out of memory).
    - Added in step 10: `file-read-failed`, a GRUB file that can't be read whole.
    - Added in step 12: `gpu-changed`, the GPU or the port above it changed between the checks and a write (H1); `interrupted`, a signal held during the lock stopped the run after it (R3).
    - Since step 13, `busy`, `driver-load-failed` and `gpu-lost-after-load` are in use; `gpu-lost-after-load` also when H1 finds, once the driver is loaded, that the GPU or the port above it changed, and `interrupted` also at the end of step 4. `not-written-yet`, which marked a command not written yet, is gone: every command is.

`status --json` prints its messages as JSON lines, as every command does, then one result line, `"text":"Status of the eGPU at 0000:03:00.0"`, with these members in this order (since step 9). A register that can't be read gives `null`.

| Member | Meaning |
| --- | --- |
| `lock` | The record from the state file, and whether it still applies: `state` is `none`, `unreadable`, `failed`, `applies` or `lost`; with a record, also its `ok`, `code`, `text`, `gen`, `clocks`, `time`, `uptime` and `gpu` (`null` if the run found none) |
| `conflicts` | Services that fight over the eGPU: `["supergfxd"]` or `[]` |
| `blocks` | `boot_blacklist` and `modprobe_block`: whether each is active |
| `driver_loaded` | Whether the nvidia module is loaded |
| `gpu` | `address`, and `answers`: whether it answers on the bus |
| `path` | PCI addresses from the GPU up to the root port |
| `link` | `speed` and `width` now; `gpu_max_speed` and `port_max_speed`. Speeds are generations, 4 for 16 GT/s |
| `ports` | For that port, then the GPU: `address`, `target_speed`, `autonomous` (true: autonomous speed changes on), `aspm` (ASPM Control, 0 to 3) and `l1ss` (the enable bits of L1 PM Substates Control 1; `null` without the capability) |
| `nvidia` | nvidia-smi's values as it printed them, units included: `link_gen`, `link_width`, `pstate`, `graphics_clock`, `memory_clock`, `power_draw`; `null` when it didn't run or printed anything but one GPU's line |

For this laptop, locked: `"lock":{"state":"applies","ok":true,"code":"done","text":"Setup finished: Gen4 lock, clocks=none","gen":4,"clocks":"none","time":1795432251,"uptime":754,"gpu":"0000:03:00.0"},"conflicts":[],"blocks":{"boot_blacklist":true,"modprobe_block":true},"driver_loaded":true,"gpu":{"address":"0000:03:00.0","answers":true},"path":["0000:03:00.0","0000:02:00.0","0000:01:00.0","0000:00:01.1"],"link":{"speed":4,"width":4,"gpu_max_speed":5,"port_max_speed":4},"ports":[{"address":"0000:02:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null},{"address":"0000:03:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null}],"nvidia":{"link_gen":"4","link_width":"4","pstate":"P8","graphics_clock":"210 MHz","memory_clock":"405 MHz","power_draw":"9.87 W"}`.

**State file** (the lock record; its format fixed in step 9, `record.h`)

- `/run/egpuctl/state.json`, owned by root and readable by everyone. `/run` is emptied at every boot, so nothing stays behind, and a record is always of this boot.
- `run` writes it at the end, on success or failure, in one piece (`files_write()`: a temporary file, synced, then a rename, so no reader sees half a file and a link in its place is replaced, never followed), while it holds the run lock; since step 13. Only a run that got to step 1 writes one: a run that stops in its checks changed nothing and leaves the record as it was, and a dry run writes none. `status` reads it since step 9.
- One JSON object on one line, as `json.c` writes it, members in this order:

```
{"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
 "text":"Setup finished: Gen4 lock, clocks=none","port_lnkctl2":36,"gpu_lnkctl2":36}
```

- `v` and `version`: the interface and program versions. `time`: when the run ended, Unix time, for the tray; `uptime`: the same in seconds since boot, which `status` shows. `gpu` and `inode`: the GPU and the inode number of its sysfs folder; `port`: the port above it. `gen` and `clocks`: the run's GEN and CLOCKS. `ok`, `code` and `text`: the run's result, as its result line gives it. `port_lnkctl2` and `gpu_lnkctl2`: Link Control 2 as the run wrote it.
- `gpu`, `inode` and `port` are there once the run has found the GPU, the two Link Control 2 values once it has written the lock on both; a run that succeeded has them all. `ok` is true exactly when `code` is `done`. Since a run records itself only from step 1 on, egpuctl writes the GPU's three in every record; the format still allows a record without them. The two Link Control 2 values are what the run last wrote there, the lock written again in step 4 included, with the bits outside the lock's mask as it found them: 0x0064 on this laptop's port, 0x0024 on its GPU. `inode` is the one the checks found.
- `status` reads it strictly: only a regular file, not a link, of at most one line as `json.c` writes it; every member there when it must be, of its type and in its range, each once, or the record can't be read. Members it doesn't know are passed over, so a later egpuctl with the same interface can add some. In the text it shows, any control code but the line break becomes `?`.
- The record applies only to the same GPU. A replug brings the GPU back with default registers and a new sysfs inode number, so a mismatch, or a GPU that has gone, means the lock is gone. The replug test on the user's machine confirms this. `status` also reads Link Control 2 of the port and the GPU: under the lock's mask, `002f`, it must hold what the run wrote, or the lock is lost too, after a reset say.

**What the tray reads without root:** the state file, a few world-readable sysfs files (whether the GPU is there, its current link speed and width, whether the driver is loaded), and nvidia-smi. Reading the lock registers needs root, so the full `status` stays a terminal command, or a password-protected "Full status" in the tray.

**Versioning:** `egpuctl version` prints `egpuctl 1.0.0-dev (interface 1)`, and `version --json` reports the same two values. The tray checks the interface number at start and refuses to run the helper on a mismatch. Both programs ship in one package, so a mismatch can only happen mid-update.

## Security and correctness requirements

Every requirement has an ID that code, tests and reviews point at. Most are checked by tests; the rest by review, the build, or on the user's machine.

| ID | Requirement | Checked by |
| --- | --- | --- |
| S1 | Installed as `/usr/bin/egpuctl`, owned by root and writable only by root | Package check |
| S2 | Its only inputs are its arguments and what the kernel reports in /sys and /proc: no environment variables, config files or user-writable files | Review, tests |
| S3 | Arguments must match a fixed grammar: the commands, GEN 1–4, CLOCKS, a PCI address, the listed options. Anything else exits before any action | Tests, fuzzing |
| S4 | Outside programs run by absolute path through posix_spawn, with a fixed minimal environment, never through a shell | Review, tests, harness |
| S5 | No build has test hooks: the tests mount their fakes over the real paths, and the program reads no environment variable (settled in step 5) | Test: no build imports getenv |
| S6 | Files are written whole (temporary file, sync, rename) with fixed permissions, and a symlink in the way is never followed | Tests |
| S7 | Built with stack protection, full RELRO, PIE and a non-executable stack | Build check |
| S8 | Does one job and exits: no daemon, no network, no channel besides stdout and the state file | Review |
| H1 | Before writing, it re-checks the target: the GPU's vendor ID, and that the port is the GPU's parent and a switch downstream port | Tests |
| H2 | Every register write changes only the bits in its mask, at v4's width: 16-bit Link Control and Link Control 2, 32-bit L1 PM Substates Control 1 | Harness |
| H3 | A register read of all ones means the device is gone: it stops writing and reports it | Tests |
| H4 | The order of steps and every wait match v4 | Harness, review |
| H5 | The driver loads only after the lock is verified; any earlier failure loads nothing | Tests |
| H6 | `--dry-run` reads what `run` reads, changes nothing, and prints each planned write with device, register, old value and new value | Tests |
| H7 | One run at a time, through an exclusive lock in /run/egpuctl; a second call gets `busy` | Tests |
| R1 | Every wait and every outside program has a time limit. A program that can't be killed, because it is stuck in the driver, is abandoned and reported | Tests with a hanging program |
| R2 | It ignores SIGPIPE: if the tray disappears mid-run, the run finishes and still logs to the journal | Tests |
| R3 | Ctrl+C and termination signals are held from the first Link Control 2 write until the GPU is checked after the retrain, and while the driver loads until it is checked (since step 13) | Tests |
| R4 | The journal is synced before the retrain, before loading the driver and at the end, so a reset still leaves a trace | Harness |
| R5 | Each message keeps v4's wording and goes to the terminal, the journal and, with `--json`, the JSON output | Harness |
| C1 | C23. Warnings are errors in test builds, but not in the PKGBUILD build, so a newer compiler can't break the install | Build |
| C2 | No variable-length arrays and no recursion. Every buffer has a fixed size, and a truncated string is an error | Review, analyzer |
| C3 | Every function that can fail returns a result the caller must use (`[[nodiscard]]`) | Compiler |
| C4 | Register offsets and masks are named constants in one header, each with its name from the PCIe specification | Review |
| C5 | Clean under GCC's analyzer, clang-tidy and the sanitizers in every test scenario; the text parsers survive fuzzing | Analyzers, fuzzing |
| C6 | Every text the program shows lives in texts.h, one named constant each; the code never spells out a message itself | Review; the compiler checks every placeholder |
| T1 | The tray refuses to run as root | Test |
| T2 | The tray starts the helper only through pkexec, by absolute path, with fixed arguments | Review |
| T3 | The tray writes only in the user's home folder: its settings and its autostart entry | Review |

R3 and the extra journal sync before the retrain in R4 are deliberate changes from v4; Feature parity lists them.

S6 and permissions (settled in step 10): "fixed permissions" means permissions egpuctl sets itself, never ones left to the umask or to whoever started it. A file egpuctl makes, the block file, is root's and 0644. A file it edits, the GRUB file, keeps its owner, group and permissions, as v4's `sed -i` left them, and the backup keeps them and the old file's times too, as v4's `cp -a`. The temporary file, which `mkostemp()` makes with 0600, gets them before the rename.

S2 and the libraries (found in step 7): egpuctl's own code reads no environment variable, but two of its libraries do. libpci's `pci_alloc()` reads `XDG_CACHE_HOME`, to name a cache egpuctl never uses (under "PCI registers"), and glibc's `syslog()` reads `TZ` for the time it writes into each message, as a run in the fake system showed (`TZ=UTC-14` moved it by 14 hours). Since step 15 `clearenv()` is the first thing `main()` does, so the environment is empty before any library looks at it; should it ever fail, which glibc's can't, egpuctl stops with "Could not clear the environment, so egpuctl stops here." The `hardening` test shows it: with `TZ=UTC-14`, the time in the journal is local time; without the call it moved by 12 hours.

S1 (step 16): pacman installs each file with the owner and mode the package gives it, so `check_package.py` checks them there: every entry root:root, `/usr/bin/egpuctl` 0755, nothing setuid, setgid or writable by others (under Packaging). On the laptop, once it is installed, `ls -l /usr/bin/egpuctl` and `pacman -Qkk egpuctl` show the same.

C5 and fuzzing (step 15): every parser and the register reader have a fuzz target in `tests/fuzz`, which checks each input's result against a naive version written another way (v4's own regular expressions through regex.h, where v4 used one) or by writing back what was read. The test `fuzz` replays them in every preset, the sanitize one included; `./tools/fuzz.sh` runs them with libFuzzer (under Testing and verification). Eleven deliberate faults, at least one per target, each made its target fail in the replay alone.

S1, S2, S7 and the release build (step 15): the `hardening` test runs on every build, the release one among them; since step 16 also on the package's own build, in its `check()`, and on the stripped program in the package (`check_package.py`). Since step 15 it also checks what a root program's libraries must be: no RPATH or RUNPATH, which could point the loader at a folder a user can write, no text relocations, and nothing but libc and libpci needed (and the sanitizers' runtimes in the sanitize build).

S2 and the files besides /sys and /proc (step 9): `status`, as v4's did, reads the block file in `/etc/modprobe.d` and, new, the lock record in `/run/egpuctl`. Only root can write either, and egpuctl checks them only for what they say about the system, never takes an instruction from them: a line that starts "install nvidia /bin/false", and a record read as strictly as under State file, whose text has its control codes replaced before it is shown.

S2 and the files prepare and undo change (step 10): as v4's did, they read `/etc/default/grub`, `/boot/grub/grub.cfg` and the block file, and look whether the boot service's files and v4's copy are there. Only root can write any of them. egpuctl edits or compares their bytes and takes no instruction from them: what a dry run shows of a GRUB line has every byte that isn't printable ASCII replaced. update-grub reads the GRUB file itself, as it always does.

S2 and the kernel log (step 11): run reads `/dev/kmsg`, what the kernel reports, as v4's dmesg did, and only looks in it for the driver's first message and its time. A record is a line `PRIORITY,SEQUENCE,MICROSECONDS,FLAGS;MESSAGE` (on some kernels more fields after the flags), followed by lines that start with a space, its dictionary. The real one gives one record per read(), with O_NONBLOCK an EAGAIN at its end, and an EPIPE when records were overwritten, after which reading goes on. `kmsg.c` reads it in 16 KiB pieces, enough for any record, and takes the log as a stream of lines, so the tests' fake, a regular file that a read may split anywhere, reads the same. A line longer than any record is passed over, only a character device or a regular file is read, and at most 4 million reads.

H3 and writes (step 11): every write starts by reading its register, as setpci's masked writes did, and a register that can't be read isn't written. v4's setpci wrote back whatever it had read, all ones too, with the change made. Since step 12 the run makes the writes, and a write the kernel refuses is reported too, which setpci never did.

H1 and the inode (step 12): H1 asks for the GPU's vendor ID, its parent and the port's type before writing. On this laptop the danger is a box that drops and comes back, which brings the same devices back at the same addresses, so those three would still match while the registers start out anew. So egpuctl also compares the inode of the GPU's sysfs folder with the one the checks found, as the lock record does. It checks before each step's writes and before the retrain (under "run").

R3 and R4 (step 12): "held" means blocked, and the window runs from the first Link Control 2 write to the end of step 3, after the GPU's check and `show_state()`; a signal that came stops the run there with `interrupted`. The sync "before the retrain" is right before the Retrain Link write, inside that window.

R3 (step 13): the window goes on through step 4, the driver's load and its checks, which follow the end of step 3 at once. A signal that came during the lock still stops the run at the end of step 3, before the driver loads; one that came while it loaded stops the run at the end of step 4, once the driver is checked, before the clocks. Without that, Ctrl+C during modprobe would end egpuctl and leave the driver loading on its own, without v4's checks after the load: Link Control 2 or ASPM changed by the driver would stay changed.

H7 (step 13): `run`, `prepare` and `undo` take the lock, `status` and the dry runs don't: they change nothing, and a dry run must leave `/run` as it found it (under "The run lock"). H1 (step 13): checked again before step 4's writes, once the driver is loaded, where a GPU that changed means the lock is lost. R1 (step 13): a module whose modprobe ran past its limit, or was left running, hasn't loaded, whatever `/sys/module` holds, as its load didn't end as it should.

H2, H4, R4 and R5 (step 14): the comparison harness checks them against v4 itself. Each write shows in its timeline as its register in setpci's notation, from the write's offset and width, so a write wider than v4's is another register (H2). Every message, program and write comes in v4's order, and after the retrain, a slow retrain, a link that keeps training and udev's settle, egpuctl waits at least as long as v4's sleeps make it, and not longer than v4 (H4). The journal's syncs come where v4's do, and one more right before the retrain (R4). Every message is v4's, in egpuctl's words where v4 named itself, on the terminal, in the journal and in the JSON lines (R5).

## egpuctl-tray, the C++23/Qt6 tray

egpuctl-tray sits in Plasma's system tray and shows the eGPU's state at a glance. When the user clicks Start, it runs the helper through pkexec. It runs as the user and holds no privileges. It comes second: its own step list starts once the helper has passed the week of cold boots.

**States**

| State | When | What the user sees |
| --- | --- | --- |
| No box | The GPU isn't on the PCI bus: box off, unplugged or not authorized | Quiet icon, folded into the tray's hidden items |
| Box starting | The GPU appeared, or the box reconnected, within the settle time | Waiting icon and a countdown in the tooltip |
| Ready | Box present and settled, driver not loaded | Icon asks for attention; Start is enabled |
| Locking | The helper is running | Progress from the helper's steps |
| Locked | The state file says the lock worked, for this same GPU, and the driver is loaded | Normal icon; Gen, temperature and power in the tooltip |
| Not responding | Locked, but nvidia-smi has stopped answering | Warning icon and a notification |
| Lock lost | The GPU disappeared or came back since the lock | Critical notification: don't use the eGPU, reboot |
| Driver loaded, no lock | The driver is loaded but no lock was recorded | Warning, with v4's explanation of which block is missing |
| Failed | The last run stopped with an error | The reason and the next step, from the result code |

The main path runs No box, Box starting, Ready, Locking, Locked. Closing the password dialog (exit 126) returns from Locking to Ready. Lock lost needs a reboot before the eGPU is used again.

Lock lost is the dangerous case. If the box reconnects while the driver is loaded, the driver can take the returning GPU without a lock, which is the setup that used to reset the laptop.

**Knowing when the box has settled.** The box drops and reconnects once or twice while it starts. So Ready means the GPU is present and no USB4 or PCI event has touched the eGPU path for the settle time: 20 s by default, adjustable. Events come from udev through libudev, which is part of systemd. At start-up the tray reads the current state from sysfs.

**GPU numbers.** Only once the driver is loaded, one long-running `nvidia-smi --query-gpu=… --loop=2` process reports every 2 s: P-state, clocks, power, temperature, utilization, memory use, and link speed and width. If it prints nothing for 10 s, the tray switches to Not responding and stops waiting for that process. Nothing NVIDIA is touched before the driver loads.

**Menu and window**

- Menu: Start eGPU, Details, Full status (asks for the password), Settings, Quit.
- Details window: box and GPU, the PCI path, link speed now, the lock record, live numbers, and the last run's steps and warnings.
- Settings: GEN and CLOCKS for Start (default 4 and none), the settle time, and Start at login.
- Notifications go through KDE's own system, so System Settings controls them: box ready, lock done, lock failed, lock lost, not responding.

**How it's written**

- One thread. QProcess for pkexec and nvidia-smi, QSocketNotifier for udev, QTimer, QFileSystemWatcher for the state file. No blocking calls: no `waitForFinished()`, no dialog `exec()`.
- The state logic is a plain class fed with events and a clock, so tests can replay a box start-up with drops, without hardware.
- KStatusNotifierItem for the tray icon and its Plasma states; KNotification for notifications. The tray must survive a Plasma restart.
- No exception leaves a slot; core logic returns `std::expected`. Qt types wherever code touches Qt, standard types inside the core.
- Each QObject has one owner: its Qt parent or a `std::unique_ptr`. Every signal connection to a lambda names a context object.
- Every text it shows lives in one file, as in the helper.
- Settings live in `~/.config`. Start at login writes or removes `~/.config/autostart/egpuctl-tray.desktop`.
- At start it checks `egpuctl version --json` for interface 1 and refuses to run the helper on a mismatch.
- The desktop runs at 200% scale, so icons are SVG.
- Release builds only ever start `/usr/bin/egpuctl` (T2). Test builds may point at a helper in the build folder.

## Repository and build

One CMake project builds both programs; the user's folder names, `egpuctl/` and `egpuctl-tray/`, replace the original design's `helper/` and `tray/`.

**Layout**

```
~/Projects/egpuctl/        the repository
  CLAUDE.md                points Claude Code at docs/DESIGN.md
  CMakeLists.txt  CMakePresets.json  .clangd  .clang-tidy  .editorconfig  .gitignore
  README.md  LICENSE  CHANGELOG.md
  docs/DESIGN.md           this brief
  egpuctl/                 the C23 helper
    CMakeLists.txt
    src/main.c             checks the arguments, then runs one command
    src/args.c, args.h     the command table and the argument grammar (S3)
    src/output.c, output.h v4's messages, the journal, the JSON lines, the result codes
    src/json.c, json.h     one JSON line, built in a fixed buffer, and the lock record read back
    src/kmsg.c, kmsg.h     the kernel log, /dev/kmsg as dmesg reads it: when the driver loaded
    src/sysfs.c, sysfs.h   small files from /sys and /proc, read safely; power/control written
    src/egpu.c, egpu.h     finding the eGPU: the GPU, its functions and its PCI path
    src/pcie.c, pcie.h     PCI registers read and written through libpci, and v4's words for them
    src/pcie_regs.h        the register offsets and field masks, by their PCIe names (C4)
    src/program.c, program.h  other programs: absolute paths, a fixed environment, time limits
    src/host.c, host.h     v4's checks of the laptop: preflight, the driver autoload blocks,
                           the driver, supergfxd
    src/files.c, files.h   files in /etc and /boot: read whole, searched, written whole (S6)
    src/grub.c, grub.h     the kernel parameters in /etc/default/grub, and the GRUB menu
    src/blocks.c, blocks.h the prepare and undo commands: the driver autoload blocks
    src/link.c, link.h     the eGPU's link as v4 shows and checks it: show_state(), check_alive()
    src/record.c, record.h the lock record, /run/egpuctl/state.json: read, and written
    src/runlock.c, runlock.h  the run lock (H7), /run/egpuctl/lock
    src/nvidia.c, nvidia.h nvidia-smi's numbers
    src/status.c, status.h the status command
    src/run.c, run.h       the run command: v4's checks, its five steps, the lock record of how
                           it ended, and the dry run's plan of each write
    src/exit_codes.h       the exit codes
    src/texts.h            every text egpuctl shows
  egpuctl-tray/            the C++23 tray
    src/
  tests/                   CTest: unit tests, checks of the program, the comparison harness
    unit/                  the unit tests in C, and small driver programs for the checks
    fuzz/                  the fuzz targets (fuzz_*.c, fuzz.h): one per parser or two, and
                           the register reader; replay.c, their main() without libFuzzer;
                           seeds.py, their seeds from the fake laptop; fake_device.py,
                           fuzz_pcie's fake system
    check_*.py             the checks of the program, such as check_status.py, and
                           check_harness.py, v4 and egpuctl compared; check_fuzz.py runs the
                           fuzz targets, replayed or with libFuzzer; check_package.py the
                           package file, which tools/package.sh runs
    fakesystem/            the fake system the tests run on: run.sh, fakesys.py, listener.py,
                           program.sh (every fake program), stuck.py (one stuck in the kernel),
                           hardware.py (the hardware simulator), v4tools.py (setpci, logger
                           and dmesg for v4), group.py (a process group of its own);
                           a fake /sys, /proc/cmdline, /run, /dev/kmsg, /etc, /usr/local, /boot
  tools/check.sh           every check a step must pass
  tools/fuzz.sh            every fuzz target with libFuzzer, for minutes (since step 15)
  tools/package.sh         the package built from master and checked, in build/package (since
                           step 16)
  packaging/               PKGBUILD (since step 16); egpuctl-tray.desktop and
                           egpuctl-tray.notifyrc come with the tray
  reference/               v4, its content never changed: never built or installed; executable,
                           so the user can run it from there
```

The helper builds to `build/<preset>/egpuctl/egpuctl`. During development the user runs it as `sudo ./build/dev/egpuctl/egpuctl run 4 none` from the project folder, the way they run v4 now.

**The top CMakeLists.txt** (written in step 1, grown in step 4)

- `cmake_minimum_required(VERSION 3.25)`, then `project(egpuctl VERSION 1.0.0 DESCRIPTION "Locks the eGPU's PCIe link speed before the NVIDIA driver loads" LANGUAGES C)`. CXX joins when the tray arrives.
- Exactly C23: `CMAKE_C_STANDARD 23`, `CMAKE_C_STANDARD_REQUIRED ON`, `CMAKE_C_EXTENSIONS OFF`, so strict ISO C23, not GCC 16's default gnu23. CMake 4.4 writes the flag as `-std=c2x`, GCC's older name for `-std=c23`. It's the same mode (`__STDC_VERSION__ 202311L` with `__STRICT_ANSI__`), and the build keeps CMake's spelling rather than override CMake's internal flag variable (step 1). The tray gets C++23 the same way. `CMAKE_EXPORT_COMPILE_COMMANDS ON` writes compile_commands.json.
- `option(EGPUCTL_WERROR "Treat compiler warnings as errors" OFF)`, off by default for package builds (C1).
- An INTERFACE library, `egpuctl_build_flags`, carries the flags; each program links it PRIVATE. Its compile options: `-Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wformat=2 -Wvla -Wmissing-prototypes -Wimplicit-fallthrough -Wundef -Wcast-qual -Wwrite-strings -fstack-protector-strong`, plus `$<$<BOOL:${EGPUCTL_WERROR}>:-Werror>`.
- Its link options: `-Wl,-z,relro,-z,now` and `-Wl,-z,noexecstack`. PIE comes from `include(CheckPIESupported)`, `check_pie_supported()` and `CMAKE_POSITION_INDEPENDENT_CODE ON`, set before the targets are created. If the linker can't make PIE executables, configuring stops. Together they meet S7. Check the result with `readelf -d` (BIND_NOW, `FLAGS_1: NOW PIE`) and `file` ("pie executable"); the `hardening` test does.
- `set(EGPUCTL_VERSION_SUFFIX "-dev")`, empty for a release, and `set(EGPUCTL_INTERFACE_VERSION 1)`.
- `option(EGPUCTL_ANALYZE … OFF)`, for the analyze preset: `-fanalyzer` in the flags target, and clang-tidy on every source through `CMAKE_C_CLANG_TIDY`, given GCC's command line minus `-fanalyzer`. Since step 15 the analyzer has room to follow each function's paths, `--param=analyzer-bb-explosion-factor=50 --param=analyzer-max-enodes-per-program-point=32` (`EGPUCTL_ANALYZER_FLAGS`, which clang-tidy's command line leaves out too): at its own limits it gave up early in 8 of egpuctl's 18 sources, with these in none, and found nothing more. It costs about 20 s more, mostly in two long unit tests.
- `option(EGPUCTL_FUZZ … OFF)`, for the fuzz preset (since step 15): the fuzz targets linked with libFuzzer (`-fsanitize=fuzzer`) instead of `tests/fuzz/replay.c`, and no test `fuzz`.
- `enable_testing()` and `add_subdirectory(tests)`.
- Since step 16, `include(GNUInstallDirs)` and the install rules, for `cmake --install` with the prefix `/usr`: README.md and CHANGELOG.md to `share/doc/egpuctl` (`CMAKE_INSTALL_DOCDIR`); the program's rule is in egpuctl/CMakeLists.txt. The PKGBUILD installs the license. Nothing else has a rule, so the tests and `reference/` are never installed.
- When the C++ tray links the same flags target, wrap the C-only flags, such as `-Wmissing-prototypes`, in `$<$<COMPILE_LANGUAGE:C>:…>`.

**egpuctl/CMakeLists.txt:** since step 4, everything but `main.c` is a static library, `egpuctl_core`, so the tests link the same code the program runs. It holds the sources and headers, `src/texts.h` included, links `egpuctl_build_flags` PRIVATE, and has the PUBLIC compile definitions `_GNU_SOURCE`, `EGPUCTL_VERSION="${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}"` and `EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}`. Then `add_executable(egpuctl src/main.c)`, linked with `egpuctl_core` and `egpuctl_build_flags`. Since step 7, libpci comes through pkg-config (`pkg_check_modules(LIBPCI REQUIRED IMPORTED_TARGET libpci)`), linked PRIVATE to `egpuctl_core` because only `pcie.c` includes its header; CMake still passes it on to the programs, as it does a static library's libraries. Since step 16, `install(TARGETS egpuctl ...)` puts the program in `bin`, its mode spelled out as 0755, which is CMake's default too (S1).

**CMakePresets.json** (version 6):

| Preset | Settings |
| --- | --- |
| `base` (hidden) | Generator Ninja; `binaryDir` = `${sourceDir}/build/${presetName}` |
| `dev` | Inherits base; `CMAKE_BUILD_TYPE` Debug, `EGPUCTL_WERROR` ON |
| `sanitize` | Inherits dev; `CMAKE_C_FLAGS` = `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined` |
| `analyze` | Inherits dev; `EGPUCTL_ANALYZE` ON: GCC's analyzer and clang-tidy, and any finding stops the build |
| `release` | Inherits base; `CMAKE_BUILD_TYPE` Release |
| `fuzz` | Inherits base; `CMAKE_C_COMPILER` clang, `CMAKE_BUILD_TYPE` RelWithDebInfo, `EGPUCTL_WERROR` and `EGPUCTL_FUZZ` ON, `CMAKE_C_FLAGS` = `-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined` (since step 15). It builds everything, so it is also clang's view of every source, warnings as errors |

- **Build presets** have the same names, so it's `cmake --preset dev` and then `cmake --build --preset dev`.
- **Test presets** dev, sanitize and release run CTest, as in `ctest --preset dev`; sanitize also sets `ASAN_OPTIONS` and `UBSAN_OPTIONS`.
- **Workflow presets** run configure, build and test in one command, as in `cmake --workflow --preset dev`; the analyze and fuzz workflows only build. `./tools/fuzz.sh` runs the fuzz workflow, then the fuzz targets.
- **Release builds** through makepkg also take makepkg's flags, which carry Manjaro's own hardening.
- **GCC's analyzer and clang-tidy** run in the analyze preset since step 4. `.clang-tidy` has the bug-finding checks (bugprone, cert, clang-analyzer, misc, performance, portability), minus three that don't fit this code, with the reasons in the file; `clang-analyzer-*` takes in the taint checkers too. Since step 15 also `android-cloexec-*`: every file egpuctl opens must say `O_CLOEXEC`, so none reaches a program it starts (S4); they found nothing. `tests/.clang-tidy` lets the tests ignore printf's result, open files as they please (program_driver leaves one open across exec on purpose), and, since step 15, leaves `clang-analyzer-security.ArrayBound` to egpuctl's own code: once `memcpy()` has filled a buffer the size of a fuzz input, the analyzer no longer knows where its NUL is, and AddressSanitizer checks those reads instead. clangd shows the same checks in the editor. clazy comes with the tray.
- **The last look in step 15**, besides the analyzer's limits: `concurrency-*` would only flag calls such as `exit()` and `strerror()`, which are safe in a program with one thread, so it stays out; and clang 23, building everything in the fuzz preset, found one thing GCC didn't, `lock_fd` in runlock.c, written and never read (`-Wunused-but-set-global`). The descriptor stays open until egpuctl exits anyway, as nothing closes it, so the variable went. The whole suite passed against a clang build of egpuctl too.

**.clangd** points the editor at `build/dev`: `CompileFlags:` with `CompilationDatabase: build/dev`. VS Code's clangd extension reads it.

**texts.h** (C6, S2)

- Every text is a `#define` string literal, so `-Wformat` checks each placeholder against the values printed with it. The texts are compiled in, never read from a file at run time: a program running as root takes no instructions from files (S2).
- Names: `TXT_HELP…` for help texts, `TXT_…` for the rest, grouped by command. An include guard, `EGPUCTL_TEXTS_H`.
- No text ends with a line break; the code that prints it adds one. A text over several lines ends each line with `\n`, and each line of the `#define` with `\`.
- Command names the program matches (`run`, `status`, …) aren't texts; they stay in the code.
- Nor is what a file holds that v4 compares byte for byte: the block file's text (`HOST_BLOCK_TEXT` in `host.h`) and the kernel parameters (`GRUB_PARAMS` in `grub.h`) stay with the code that writes them (since step 10).
- `TXT_VERSION` is `"egpuctl %s (interface %d)"`. The general help reads:

```
egpuctl - keeps the NVIDIA eGPU stable on this AMD laptop by locking its PCIe link
speed before the NVIDIA driver loads.

  sudo egpuctl run GEN CLOCKS   lock the link and load the driver
  sudo egpuctl status           show the driver blocks, the link state and the lock
  sudo egpuctl prepare          block automatic loading of the driver, then reboot
  sudo egpuctl undo             remove those blocks again (the resets come back!)
  egpuctl help [COMMAND]        show this, or what one command does
  egpuctl version               show the program and interface version
```

**Code conventions**

- Headers declare, `.c` files define; anything used in one file only is `static`. That includes a file-scope constant, written `static constexpr`. C23 already gives a `constexpr` internal linkage, but clang-tidy's misc-use-internal-linkage asks for `static`, and the check is worth keeping.
- Register offsets and masks are named constants in one header, with their PCIe names (C4).
- Every function that can fail is `[[nodiscard]]` and returns a result (C3). No VLAs, no recursion, fixed-size buffers, truncation is an error (C2).
- No test hooks (settled in step 5): the program has no test code, reads no environment variable and puts no fake root in front of its paths. The tests mount their fakes over the real paths instead (Testing and verification), so the build the user runs is the build that's tested (S2, S5).
- Writes to stdout and stderr ignore their result on purpose, cast to `(void)`: the journal keeps the record, and a run must finish without its reader (R2).
- Code and texts are plain ASCII. Lines are at most 100 columns, help texts at most 80.
- Comments say why, briefly. The user reads the code to review it.

**Dependencies:** pciutils (libpci), qt6-base, kstatusnotifieritem, knotifications, systemd-libs (libudev), nvidia-utils (nvidia-smi) and polkit (pkexec). All are already installed.

## Packaging

A PKGBUILD in `packaging/` makes both programs one pacman package, `egpuctl`. pacman then tracks every installed file, and `pacman -R egpuctl` removes them all. The first package (step 16) holds the helper alone; the tray's files, and its dependencies, join when the tray is done.

**The PKGBUILD** (`packaging/PKGBUILD`, since step 16):

- Its source is the repository it is in, through git, at the last commit of `master`: `git+file://` with the folder `git rev-parse --show-toplevel` finds from where makepkg runs it. Only what is committed goes into the package.
- Its version comes from `pkgver()`: the program's own, `1.0.0` and the suffix `-dev` from CMakeLists.txt, without the dash a package version can't have, then the commit, as `1.0.0dev.r21.g1a2b3c4`. A later commit sorts higher, and all of them below the release, `1.0.0` (`vercmp`). `check_package.py` checks it against the version the program gives.
- `build()`: CMake with makepkg's flags alone, `CMAKE_BUILD_TYPE=None` as Arch builds CMake packages; egpuctl has no `assert()`, so None and Release differ only in Release's `-O3`. `EGPUCTL_WERROR` is off (C1). On this machine makepkg's flags are `-O2 -pipe -fno-plt -fexceptions -Wp,-D_FORTIFY_SOURCE=3 -Wformat -Werror=format-security -fstack-clash-protection -fcf-protection` with frame pointers, LTO (`-flto=auto`), and `-z relro -z now -z pack-relative-relocs` when linking; then makepkg strips the program.
- `check()`: every test, the comparison harness included, on that build, one at a time as the test presets run them (`ctest --no-tests=error --timeout 300`). A package that fails them isn't built.
- `package()`: `cmake --install` into the package, then the license to `/usr/share/licenses/egpuctl`, where Arch keeps a package's MIT license.
- Dependencies, the helper's alone: glibc and pciutils, which it links; coreutils, kmod, systemd, nvidia-utils and grub, whose programs it runs (sync, modprobe, journalctl, udevadm and systemctl, nvidia-smi, grub-mkconfig); and update-grub, Manjaro's own package, as an optional one, since prepare and undo fall back to grub-mkconfig. To build it: cmake, ninja and git; to check it: python, as the tests need python3, bash and unprivileged user namespaces. All are installed here. qt6-base, kstatusnotifieritem, knotifications, systemd-libs and polkit join with the tray.
- No install script, and no file in `/etc`: the block file stays prepare's (settled in step 16, under Outside the package).

**tools/package.sh** (since step 16) builds the package and checks it. It installs nothing.

- It runs makepkg, without `-s`, `-r` or `-i` but with `--check`, on a copy of the PKGBUILD in `build/package`, emptied first. makepkg writes the version `pkgver()` gives into the PKGBUILD it runs, so the tracked one stays as it is. makepkg's clone of the repository, its work and the package stay there too, whatever makepkg.conf says (`BUILDDIR`, `PKGDEST`, `SRCDEST` and `PKGEXT=.pkg.tar.zst`).
- Then `tests/check_package.py` checks the package file, as pacman will install it (S1): every entry is root:root; `/usr/bin/egpuctl` is 0755, the documents 0644, the folders 0755, and nothing is setuid, setgid or writable by others; it holds exactly the files in the table below and makepkg's `.BUILDINFO`, `.MTREE` and `.PKGINFO`, no `.INSTALL`, so no test and nothing of `reference/`. `.PKGINFO` has the name, the architecture, the license, the dependencies as the PKGBUILD lists them and no `backup` entry. The program in the package, run on the fake system, gives the version the package's starts with. Last, the hardening test runs on that program, which makepkg has stripped.
- It takes about 3.5 minutes, most of it the tests. It prints one line per check, as `tools/check.sh`, with the logs in `build/logs/package.log` and `package-contents.log`, and says when the working tree has changes `master` hasn't, which aren't in the package. Its last line is the command the user runs to install the file it checked: `sudo pacman -U …/build/package/egpuctl-1.0.0dev.r21.g1a2b3c4-1-x86_64.pkg.tar.zst`.
- `makepkg -sri` in `packaging/`, as planned before step 16, would leave the PKGBUILD's version changed in git and makepkg's files in `packaging/`, and install a package nobody had checked.

**Installed files**

| Path | Purpose |
| --- | --- |
| `/usr/bin/egpuctl` | The helper, owned by root, mode 0755 (S1) |
| `/usr/share/doc/egpuctl/` | README.md and CHANGELOG.md |
| `/usr/share/licenses/egpuctl/LICENSE` | The MIT license (since step 16) |
| `/usr/bin/egpuctl-tray` | The tray (with the tray, as the next three) |
| `/usr/share/applications/egpuctl-tray.desktop` | Its entry in the app menu |
| `/usr/share/knotifications6/egpuctl-tray.notifyrc` | Its notification events, so System Settings can configure them |
| `/usr/share/icons/hicolor/scalable/apps/egpuctl-tray.svg` | The app icon; the state icons are built into the program |

**Outside the package**

- `/run/egpuctl/`: the state file and the run lock, gone at every reboot.
- `/etc/modprobe.d/egpu-linklock.conf` and the GRUB line: made by `prepare` (already on the system), removed by `undo`. The file keeps v4's name, so both versions see the same block.
- The package doesn't carry the block file (settled in step 16). Otherwise `pacman -R egpuctl` would remove the block that going back to v4 needs, and pacman would refuse to install over the file v4 wrote; prepare is needed anyway for the GRUB parameters, which no package can carry.
- `~/.config`: the tray's settings and, if the user turns it on, its autostart entry.

**Removing everything:** `sudo egpuctl undo` removes the driver blocks and kernel parameters, then `sudo pacman -R egpuctl` removes the programs. Settings in `~/.config` stay until the user deletes them.

## Testing and verification

Nothing reaches the real system before it passes every check in the build folder, and nothing replaces v4 before it passes the checks on the user's machine.

**Before each step is called done**

- **Unit tests:** register values and masks, every text parser (sysfs values, kernel log lines, nvidia-smi output, the GRUB line), the argument grammar. For the tray, its state logic replays event sequences: a box start-up with two drops, a replug while locked, nvidia-smi going quiet.
- **Comparison harness** (`check_harness.py`, since step 14). Each scenario builds this laptop in some state and runs v4 itself on one copy and egpuctl on another, then compares what each did: its exit code, stdout and stderr, its timeline, and every file of the fake system afterwards, the registers in the config files, power/control, /sys/module, /etc, /boot and /run among them. The rule: identical to v4, except for the deliberate changes under Feature parity, each named where a scenario relies on it; anything else that differs fails.
    - v4 runs unchanged, by its own path, as the user runs it with sudo: with a clean environment (`env -i`: the tests can start with `INVOCATION_ID` set, as under Claude Code here, and that makes v4 act as its boot service), `LC_ALL=C`, `TMPDIR` in the fake system for its `mktemp`, and a PATH of links to the programs it runs, ROOT/v4bin. The fake system stands in for a program that isn't installed with a file that can't be executed, over the real one, and bash's `command -v` reports such a file too, so v4's PATH leaves it out. Because the fakes sit at the real paths, v4 needs none of its `EGPU_*` variables. Each program runs in a process group of its own (`group.py`), as a terminal runs a job, so a Ctrl+C reaches v4's bash and the program it waits for, as a real one does.
    - v4's setpci, logger and dmesg are faked too (`v4tools.py`). setpci does what pciutils 3.15 and its libpci do through /sys/bus/pci, taken from their source: a bus scan, so a device that isn't there gives a warning and exit 0; the capability lists followed afresh; a masked write read first, then written at the register's width; a write that fails only a warning, and exit 0. logger sends the message to /dev/log as syslog() does; dmesg prints /dev/kmsg's records as `[%5d.%06d] message`. A fake asked for more than v4 uses fails the harness, as v4 hides much of what its tools print.
    - The simulator (`hardware.py`) plays the hardware's part. It serves the fake /sys/devices/pci0000:00 through FUSE, mounted over that path inside the namespace, so v4's setpci and egpuctl's libpci read and write the same registers, and power/control, through it; every other file there is served as the fake system has it. A register keeps only the bits software may change: Retrain Link reads 0, Link Status and the L1 PM Substates Capabilities register can't be written. Retrain Link on a root or downstream port retrains the link: both ends then show the lowest of the port's target and the two maximum speeds, or as the scenario says, the speed it had (a lock the hardware ignores), a link that keeps training, or one that goes down, the GPU no longer answering. The kernel can refuse a device's writes. The box can drop off the bus and come back: new inode numbers, registers as they start out. As the driver loads (the fake modprobe tells it), it can change registers, retrain the link or lose it. A **hazard**: the driver loading while Link Control 2 of the port or the GPU allows autonomous speed changes, which would reset the laptop once rendering starts, or the run ending like that. egpuctl must never cause one.
    - The **timeline** is everything a run did, in order: each message it logged, each program it ran, each write with its register in setpci's notation (from its offset and width), the value before, the value written and what reads back, and what the hardware did. The simulator sends each as a marker to /dev/log, between the program's own messages, so one stream holds them exactly in order. A write wider than v4's shows as another register, a 32-bit one at Link Control as `CAP_EXP+10.l` (H2).
    - What egpuctl must do is worked out from what v4 did. Always: v4's messages in egpuctl's words (the commands it names, its journal tag), without v4's setpci, with egpuctl's sync right before the retrain (R4), its run lock and its lock record: the members of how the run ended, the inode the simulator gave the GPU's folder, a time within the run. On the terminal both print their messages by the same rules, which the harness checks on v4's output too, apart from its closing texts and the programs that print to the terminal themselves. Each scenario adds the changes it shows. With `--json`, the lines must be v4's messages and the result code of v4's stopping point (R5). The dry run must plan exactly the writes and programs v4's run made on the same laptop (H6). A Ctrl+C held during the lock must finish the lock as v4 does without one (R3). H4: after the retrain, a slow retrain, a link that keeps training and udev's settle, egpuctl waits at least as long as v4's sleeps make it, and not longer than v4.
    - The scenarios, 39 of them: this laptop with every CLOCKS and GEN 3, ASPM on, power/control and power states, nvidia-smi and udevadm missing, two GPUs and `--gpu`, a root port and `--force`, the lock the hardware ignores, a link below GEN, the GPU dying at the retrain, a link that keeps training, a slow retrain, the driver undoing the lock and ASPM, retraining at Gen5 or losing the link, modules that don't load, the driver loaded already with each of v4's three explanations, v4's other checks, CLx and the block file, not root and lockdown, L1 PM Substates, a GPU function that doesn't answer, and v4's closing text on a terminal. Then egpuctl's new parts, each against v4: Ctrl+C during the lock and while the driver loads; the box coming back during the lock, and the kernel refusing the port's writes, where v4 loads the driver on an unlocked link (a hazard) and egpuctl stops; udevadm settle hanging; the run lock held. Then status, prepare, undo and uninstall, install, and the command line.
    - Everything runs inside `unshare --map-root-user --mount`: root's user ID without root's power, so a missing fake fails instead of touching the real system. Both work on this kernel; `unshare` was checked in step 3, the mounts in step 5 and FUSE inside them in step 8 (`stuck.py`). The scenarios run side by side, as most of their time is v4's sleeps and its programs starting: about 45 s in all.
- **The fake system** (`tests/fakesystem/`, since step 5):
    - `run.sh ROOT OUT COMMAND` runs COMMAND in its own user and mount namespace, with ROOT/sys mounted over /sys, ROOT/proc/cmdline over /proc/cmdline, ROOT/run over /run, ROOT/etc/modprobe.d over /etc/modprobe.d (both since step 9), ROOT/etc/default, ROOT/etc/systemd/system, ROOT/etc/udev/rules.d, ROOT/usr/local/sbin and ROOT/boot over theirs (since step 10), ROOT/dev/kmsg over /dev/kmsg (since step 11), and each fake program ROOT/usr/bin/NAME over /usr/bin/NAME. /dev/log leads to a test socket, whose messages land in OUT. On this machine /dev/log leads into /run, so /run goes first, and the fake /run has an empty file where the socket goes. The mounts leave one thing in the fake system: libmount's notes in ROOT/run/mount.
    - It checks, by device and inode, that each fake is really in place, and otherwise refuses to run anything (exit 125).
    - `fakesys.py` builds the trees: PCI devices with their /sys/devices folders, the /sys/bus/pci/devices links and the driver links, modules and their parameters, lockdown, the kernel command line. `laptop()` is the user's machine, below.
    - Since step 7 each fake device has a `config` file, its configuration space: the header, and for a PCI Express device power management, MSI and PCI Express capabilities, then AER and, if it has one, L1 PM Substates. `Pcie` describes a device's link registers; the tests can patch any byte, cut the file short or remove it.
    - Since step 8 every fake system has a fake for each program egpuctl runs: a small bash script that sources `program.sh`. It records each call in ROOT/calls (the path it was started as, its arguments, environment and folder, its open files, blocked and ignored signals, and its process, group and session IDs), then runs the test's own bash script for that program. A fake that isn't installed can't be executed, as if the real program were missing. A link in /usr/bin, such as `modprobe -> kmod`, is followed, so the fake stands in for its target too.
    - `stuck.py` is a program stuck in the kernel: it waits on a FUSE file system whose server, in a session of its own, never answers, so no signal ends it until the server lets go, once egpuctl has gone. It mounts FUSE only inside the test's namespace, and only if the kernel already has it (it does here); it never loads a module.
    - Since step 9 a fake system is prepared as v4 left the user's: v4's block file in its /etc/modprobe.d, the boot blacklist on its command line. Its systemctl answers `is-enabled` and `is-active` for the services a test names (`set_services()`), and fails for any other, as for a service that isn't installed. A test writes a lock record into its /run with `set_record()`, built by `record()`.
    - Since step 10 it has the rest of what prepare and undo change, as v4 left the laptop: a Manjaro GRUB file with v4's parameters in line 6, in single quotes as on the laptop (`grub_file()`), and a menu built from it; no backup, no boot service, an empty /usr/local/sbin. Its update-grub and grub-mkconfig build the menu from the GRUB file's `GRUB_CMDLINE_LINUX` lines (`menu()`), as the real ones would put them in, and print what the real ones print. `set_file()`, `set_link()` and `set_folder()` put anything at a real path, `set_boot_service()` adds v4's, and `snapshot()` gives every file in those folders, with its permissions.
    - Since step 11 it has a kernel log, ROOT/dev/kmsg: a regular file of /dev/kmsg's lines (`kernel_log()`), a few boot records with a dictionary, and with `laptop(driver=True)` the driver's first message at 9.5 s after boot. `set_pcie()` changes a device's link registers, ASPM or L1 PM Substates say, and makes its config file again, keeping its `Pcie` in `system.pcie`; `set_power_control()` changes or removes its power/control.
    - Since step 12 `register_at()` finds a register in a config file by following the capability lists, written from the specifications, so a test can tell what a write must leave there; `set_power_state()` sets a device's power_state. Without the simulator (step 14, below), a register keeps what is written to it, and the link never retrains, so in the `run` test a fake program stands in, inside the test's namespace, while egpuctl waits for it: the fake journalctl, which run starts right before the retrain (R4), can change config files, move or replace the GPU's folder, put a config file on a read-only mount, or send egpuctl a signal (R3). A bash prefix before egpuctl can put config files on read-only mounts before it starts, or set its signals.
    - Since step 14, for the comparison harness: with ROOT/hardware.json, which `simulate()` writes, run.sh starts `hardware.py`, the hardware simulator, once the fakes are mounted, and stops it once COMMAND has ended (under Comparison harness). Each fake program tells the simulator as it starts (program.sh, through a file the simulator serves, `/sys/devices/pci0000:00/.egpuctl-hardware`), so its call goes into the timeline; program.sh also gives the fakes `PATH=/usr/bin`, whatever their caller had. `add_v4_programs()` fakes what only v4 runs, setpci, logger and dmesg (`v4tools.py`), and makes ROOT/tmp, v4's TMPDIR; `add_v4_path()` makes ROOT/v4bin, v4's PATH; `group.py` starts a program in a process group of its own. When run.sh refuses to run, it now stops what it had started.
    - Every test that starts a program runs it there, on an empty fake system by default, so no test reads the real /sys, /run, /dev/kmsg or /etc/modprobe.d, writes to the real journal or runs a real system program. The unit tests in C run nothing outside themselves, so they run directly.
    - A test can run a program as a user other than root inside it, with `unshare --map-user=1000 --map-group=1000` in front: a user namespace inside the test's, which keeps its mounts (step 9, for "Please run with sudo.").
    - It grew with the steps: the fake /run, once planned for step 13, came in step 9; the rest of /etc, /usr/local and /boot in step 10; the kernel log in step 11; the simulator, and the fakes of what only v4 runs, in step 14.
- **The user's laptop**, as read from sysfs on Nov 22 (cached attributes only):
    - The eGPU path: root port 0000:00:01.1 (1022:150a), then the box's switch with upstream port 0000:01:00.0 and downstream ports 0000:02:00.0 to 0000:02:03.0 (8086:5786), then GPU 0000:03:00.0 (10de:2d04, class 0x030000) and its audio function 0000:03:00.1 (10de:22eb, class 0x040300).
    - The iGPU is 0000:63:00.0 (1002:150e). Its class is 0x038000, so v4's filter skips it.
    - The GPU's driver link is relative: `../../../../../../bus/pci/drivers/nvidia`.
    - Its registers, as v4 logged them (`journalctl -t egpu-linklock`, Nov 22): the link at 16GT/s (Gen4) x4, the GPU's max Gen5 and the port's Gen4; Link Control 2 on the port targets Gen4 and on the GPU Gen5, both with autonomous speed changes on, until the lock sets Gen4 with them off on both. ASPM is off everywhere, and no device on the path has L1 PM Substates. The fake laptop's widths, and the link from the root port to the box (a PCIe tunnel through USB4), are assumed.
    - Its raw registers, as step 11's dry run showed them (Nov 23, before the lock): Link Control is 0x0040 (Common Clock Configuration) on every device on the path and the GPU's audio function, but 0x0c40 on the port, where the kernel's PCIe bandwidth controller has set the two link bandwidth interrupt enables too. Link Control 2 is 0x0044 on the port, Selectable De-emphasis besides the Gen4 target, and 0x0005 on the GPU. So the lock writes 0x0064 on the port and 0x0024 on the GPU, and the retrain 0x0c60; the masks keep the other bits, as v4's setpci did. power/control is `on` for the GPU, which has no driver yet, and `auto` for the other devices. The fake laptop has 0x0040 and 0x0004 on the port, and `auto` everywhere.
    - Its boot files, as read without root on Nov 22 (`ls -l`, `grep`): `/etc/modprobe.d` holds only v4's block file, byte for byte v4's text, and belongs to kmod. `/etc/default/grub` has `GRUB_CMDLINE_LINUX_DEFAULT` in line 6, in single quotes, with v4's parameters first; there is no `grub.egpu-backup`, but an unmerged `grub.pacnew` of Oct 28 without the parameters, so merging it as it is would drop them, and prepare would add them back. `/boot/grub/grub.cfg` is root's alone (0600), 8.7 KB, built Nov 12; `/boot` is a folder on the root btrfs subvolume, and grub-btrfs is installed. No boot service is left, and `/usr/local/sbin` is empty. So prepare finds everything in place. The locale is en_US.UTF-8, so the `LC_ALL=C` that update-grub gets changes no text in the menu.
    - `sudo egpuctl status` next to v4's (Nov 22, locked by v4, the driver loaded): the same lines. supergfxd is neither enabled nor running. nvidia-smi answers v4's query as the fake does, a header `pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]`, then `4, 4, P8, 180 MHz, 405 MHz, 4.79 W`.
    - The package on the laptop (Nov 27, step 16): the user installed `egpuctl-1.0.0dev.r21.g46a9fd3-1`, the `step-16` commit, with `sudo pacman -U`. `pacman -Qi` shows the dependencies as listed and no install script, `pacman -Qkk egpuctl` 11 files and none altered, and `ls -l` `/usr/bin/egpuctl` root's and 0755, the documents and the license root's and 0644 (S1). Its `sudo egpuctl status`, next to v4's in the same boot (locked by v4, the driver loaded), gave the same lines but for the three known differences: "== Link lock" with "no lock recorded", where v4 has "== Automatic setup"; nvidia-smi's two lines indented; and the power draw read seconds apart, 4.77 W and 4.85 W. Its nvidia-smi ran, as Link Control 2 held the lock on the port and the GPU.
    - The package's dry run (Nov 27, after a reboot, the box settled and the driver not loaded): exactly the plan of Nov 23, v4's writes in v4's order. No warning in the checks. Before the lock, Link Control 2 targets Gen4 on the port and Gen5 on the GPU, both with autonomous speed changes on, as v4 logged on Nov 22. power/control on for the GPU and auto for the others; ASPM already off on both real links, so step 2's writes change nothing, and no L1 PM Substates writes; the lock 0044 -> 0064 on the port and 0005 -> 0024 on the GPU, the retrain 0c40 -> 0c60; then v4's four modules, udevadm settle, `nvidia-smi -pm 1` and the lock record.
    - The first real run (Nov 27, the same boot, 307 s after it): `sudo egpuctl run 4 none` from a terminal locked the link at Gen4 and loaded the driver, with v4's lines and no warning. Step 1 printed nothing, every device being in D0; step 2 reported both real links with ASPM off; after the lock and after the load, `show_state()` gave Gen4 x4 with Link Control 2 at Gen4 and autonomous speed changes off on the port and the GPU, so the driver changed neither; persistence mode came on; then "Setup finished: Gen4 lock, clocks=none" and v4's closing text. Step 3 took 0.42 s in the journal, v4's 0.1 s and 0.3 s and the sync before the retrain; step 4 took 3.4 s. The lock record: `"ok":true,"code":"done"`, the GPU 0000:03:00.0 with inode 10508, the port 0000:02:00.0, `port_lnkctl2` 100 and `gpu_lnkctl2` 36 (0x0064 and 0x0024, as predicted under State file), uptime 311; `/run/egpuctl` root's and 0755, its lock 0600, the record 0644. The journal held every line of the dry run and the run, and not the closing text. `sudo egpuctl status` after it: "In this boot: Setup finished: Gen4 lock, clocks=none (311 s after boot)" and "The lock still applies: the same GPU, and Link Control 2 still holds it", then v4's lines, and nvidia-smi `4, 4, P8, 180 MHz, 405 MHz, 4.47 W`. Then the user played several games for about an hour each without a problem, one on OpenGL and one on DirectX: Steam's through `prime-run`, while the Heroic Games Launcher picked the eGPU itself, without `prime-run` as its wrapper. Either way that works only once the lock has loaded the driver; before it, nothing can reach the eGPU.
- **The tests so far** (CTest):
    - `args`, `egpu`, `files`, `grub`, `host`, `json`, `kmsg`, `nvidia`, `pcie`, `record` and `sysfs`: unit tests in C. `pcie` also checks the register constants against libpci's, v4's words for every value of every field, and since step 11 masked writes and setpci's notation. `sysfs` since step 12 also `sysfs_write()`: the value replaces what was there whole; never through a link, into a folder or a FIFO, and never a new file; a write that stops partway, at a file size limit, fails. `kmsg` takes records' first lines apart, and feeds the scanner logs in pieces of every size and split at every byte: the first record with the text, in whole seconds; the text in a dictionary line, in a line that isn't a record or across two lines, which don't count; NUL bytes, a last line without its line break, and lines longer than any record. `json` covers nesting and the reader, which takes exactly what the writer writes and reads back every byte the writer can be given; `record` every member of the lock record, its type and range and what comes together, and since step 13 the writer: record.h's line byte for byte, and records with and without the GPU's members and the lock's read back as written, any byte of their text too, the longest text of escapes alike; `nvidia` nvidia-smi's output, and since step 15 the numbers run's clocks read, `nvidia_parse_number()`: v4's expressions, the first line without its spaces, rounding up, leading zeros, NVIDIA_NUMBER_MAX, a cut line; `host` v4's tests on the command line and the block file, and prepare's, as bash's `$(<)`. `files` reads, searches, writes and removes files in a scratch folder: every byte, the 64 KiB limit, a text across the 4 KiB chunks, links replaced and never followed, permissions whatever the umask, kept times, and failures that leave nothing behind. `grub` covers v4's grep, sed and awk on the GRUB file, with the results v4's own commands gave.
    - `output`: v4's messages on the terminal, as JSON and in the journal, compared byte for byte, and the journal's sync after a failure. Messages after the result, a failure even, go to the journal only. Since step 13 a failure's hook: it runs once, before the failure, its warning first and the failure's text left as it was; not once taken away, nor after the result.
    - `cli`: the program as the user and the tray see it, and the programs it runs: a failure syncs the journal, as in v4.
    - `fakesys`: sysfs.c reading the fake laptop through the real paths.
    - `discover`: egpu.c finding the eGPU on fake systems (no box, other devices, several GPUs, `--gpu`, other ways to connect a GPU, odd sysfs entries), with v4's messages on the terminal, as JSON and in the journal, and the journal's sync.
    - `registers`: pcie.c reading registers through libpci on fake systems, and v4's words for them. On the fake laptop the words, put into v4's lines, are exactly what v4 logged on the user's machine. Then every word v4 has, and configuration spaces that are short, missing or all ones, or whose capabilities loop or lie where none can be. libpci must print nothing, log nothing, run no program and leave no file open. Since step 12 writes too, through `pcie_driver --write`, with every config file compared byte for byte afterwards, and since step 13 the value each write left, which the lock record keeps. They cover v4's writes at both widths, and bits outside the mask kept whatever the value has there (H2). Registers that can't be read, or that egpuctl never writes, are left alone (H3). A config file on a read-only mount reads as ever but isn't written, so a read never opens one for writing.
    - `programs`: program.c running the fake programs. Every program egpuctl runs has a fake, and each runs from its path. What a program starts with, from a caller as awkward as can be (stdin closed, a file open across exec, signals ignored and blocked). Its output in each mode, cut, with NUL bytes and line breaks; exit codes, signals, a missing program, too many arguments, and what a program leaves running. Then the time limits: a program that ends at SIGTERM, one that ignores it, a stopped one, and one stuck in the kernel. It takes about 13 s, most of it the waits.
    - `status`: `egpuctl status` on fake systems, on the terminal and with `--json`, stdout, stderr, journal and programs called compared byte for byte, the result line's data too: not root, lockdown, this laptop ready to lock, locked by v4 and by egpuctl, the driver loaded without the lock, a GPU that reads as all ones and a port whose link is down, no box; the lock record in every state, and 13 records it can't read; supergfxd enabled or running, another service, no systemctl; the boot blacklist, and ten forms of the block file; what nvidia-smi prints (a failure, two GPUs, values it can't read, stderr between its lines, a short line, nothing, not installed); the run lock held by another egpuctl, which status doesn't take (since step 13); and R2. 123 checks, about 11 s.
    - `blocks`: `egpuctl prepare` and `undo` on fake systems, prepare on the terminal and with `--json`: stdout, stderr, journal, programs called and every file in the folders they change, with its permissions, compared byte for byte. What the GRUB file must become comes from v4's own sed and awk, taken from v4's script, which also gives the block file's text and the parameters. The scenarios: this laptop as v4 left it and a fresh one, with `--dry-run`; the backup's times, a second prepare, undo after prepare; the block file in ten forms; the GRUB file missing, a folder, a link, without its line, with either quote, with Windows line breaks and odd bytes, 64 KiB and a byte more, an edit that doesn't fit; the backup old, a link, a folder; the menu missing, stale, a link, long, update-grub missing, neither tool, update-grub failing; v4's boot service as files, links and odd things, and v4's copy kept; the parameters wherever awk removes them; a file that can't be written (a size limit) or removed (mounted onto itself); not root, lockdown; since step 13 the run lock: prepare and undo stop with `busy` while another egpuctl holds it, prepare's dry run doesn't take it, and a run started from the fake update-grub while prepare goes on stops with `busy`; R2. 143 checks, about 12 s.
    - `run`: `egpuctl run` on fake systems, with `--dry-run` and without, each on the terminal and with `--json`, each on a fresh system: stdout, stderr, journal, programs called and every file of the fake system afterwards compared byte for byte. v4's messages, step titles, writes in setpci's notation, waits, modules and modprobe's parameter come from v4's script, with egpuctl's commands where v4 named its own, and since step 13 its nvidia-smi calls, the patterns it reads their answers with and its awk program that rounds the power limit, which the test runs on each answer. The checks: the command line; not root and lockdown; udevadm missing or failing; the driver loaded, with each of v4's three explanations, and its time from the kernel log in eight forms (none, an empty log, the text in a dictionary line or in a line that isn't a record, two records, a caller field, no last line break, a FIFO); no box, several GPUs and `--gpu`; a GPU bound to a driver, with control codes in its name; the port all ones, or a root port, and `--force`; CLx and the block file; GEN above the link's speed; and H1 before the first write, a GPU whose config space doesn't say NVIDIA, which nothing is written to. Without `--dry-run`, steps 1 to 3 since step 12, and since step 13 steps 4 and 5, the run lock and the lock record. The fake modprobe loads nothing unless a case says so, so a case about steps 1 to 3 stops at step 4 with v4's `driver-load-failed`, without step 4's waits; where it loads the modules, their folders appear in `/sys/module`, and as nvidia loads it acts as the driver might. Each case's output, the programs it calls and the files it changes are worked out by v4's rules from the fake registers (`model_run()`); that model is checked against this laptop's run written out by hand: 3 bytes, 12 power/control writes, 13 programs called, the lines of steps 4 and 5, and the lock record. Every file of the fake system is compared after each run, the run lock's and the lock record's included; the record's time and uptime must lie within the run. The cases:
        - this laptop; GEN 3, where the lock doesn't take; a link below GEN; ASPM and L1 substates on; the lock in place; `power/control` on, missing, odd or a folder; power states other than D0; `--force` on a root port;
        - a link that keeps training: v4's two warnings, after 8.4 s of waits, timed;
        - registers that can't be read: a function, or the port's or the GPU's Link Control 2;
        - writes that fail: config files on read-only mounts, the port's from the sync on;
        - the link going down at the sync (`gpu-lost-after-retrain`);
        - H1 at the sync: the GPU coming back, or moving below another port, and the port turning into an upstream port;
        - R3: SIGINT and SIGTERM at the sync, held until the lock is done; SIGHUP ignored as under nohup; Ctrl+C before the lock, which ends egpuctl at once with nothing written but the run lock. These runs start with those signals at their defaults, whatever the tests were started with;
        - step 4 (since step 13): this laptop, the driver loaded; nvidia not loading, with modprobe's message; nvidia_uvm not loading, two lines of modprobe's as one warning; modprobe failing with the modules loaded; the driver changing Link Control 2, with power states other than D0; the driver turning ASPM on again, with L1 PM Substates; the GPU's Link Control 2 unreadable after the load; the link above GEN after it; the port's link going down as the driver loads (`gpu-lost-after-load`);
        - H1 once the driver is loaded: the GPU not answering, the GPU coming back, the port turning into an upstream port;
        - R3 while the driver loads: Ctrl+C from modprobe, held until step 4's checks are done; Ctrl+C in step 5, which ends egpuctl at once, the driver loaded and no record written;
        - step 5: `low` with the power limit rounded up, of whole watts after spaces and before another line, or not a number, and its settings failing; `p0` from 2000 MHz, below it, failing, or with a maximum it can't read; persistence mode failing; neither udevadm nor nvidia-smi installed;
        - H7: a run while another egpuctl holds the lock, `busy`; a dry run while it does, as ever; run, prepare and undo started from the fake udevadm while a run goes on, each `busy`;
        - the lock record: umask 077 and `/run/egpuctl` closed to others, both made right; the record a link, replaced; a folder where it goes, a warning and the run's own result; `/run/egpuctl` a link and the lock a link or a folder, which stop the run before anything; a record that a run stopping in its checks leaves as it was; status reading back a run's record, which applies, and a second run leaving it;
        - v4's closing text, on a terminal (a pty), and never in the journal;
        - R4: the config files copied at each sync, which show the lock written and the retrain not yet at the first, and the second right before nvidia's modprobe;
        - R2 for a run as for a dry run.

        Three deliberate faults, each in a scratch build (no hold, no sync before the retrain, no check before it), each failed the test; in step 13 four more (the hold ending with step 3, no record of a failure, no check of the target once the driver is loaded, no run lock), each failing the cases written for it. The dry run: this laptop with every kind of CLOCKS and four GENs, ASPM on everywhere, L1 PM Substates, the lock in place already, power/control on, missing or odd, nvidia-smi missing, a GPU function that doesn't answer or has no PCI Express capability, and the port's or the GPU's Link Control 2 unreadable. The plan it must show comes from a Python model of v4's rules over the fake registers, itself checked against this laptop's plan written out by hand. A dry run changes no file of the fake system, and a run that fails its checks none but the run lock's. 244 checks, about 115 s: 8.5 s of them for the link that keeps training, and 2 s for each run that loads the driver, v4's wait after udev has settled.
    - `harness`, the comparison harness (above): 39 scenarios, 128 checks, about 45 s. Every scenario of `run` that gets through the lock also checks the lock record, its inode the one the simulator gave the GPU's folder; the dry runs plan from v4's own writes; the hazards show where v4 loads the driver on an unlocked link and egpuctl doesn't. Ten deliberate faults, each in a scratch build, each failed it in the scenarios written for it: a message worded differently, a shorter wait after the retrain (H4), the port's ASPM write skipped, every write 32 bits wide (H2), no sync before the retrain (R4), no check of the target before it (H1), a refused write taken as made, no held Ctrl+C (R3), a dry run that doesn't plan in sequence (H6), and a lock record always `ok`.
    - `hardening`: S7, plus S2 and S5: no build imports getenv; and S4: programs start only through pidfd_spawn. Since step 15, on every build, the release one among them: no text relocations, no RPATH or RUNPATH, only libc and libpci needed (and the sanitizers' runtimes); `clearenv()` imported, and `TZ=UTC-14` in egpuctl's environment leaving the time in the journal at local time. 14 checks; a scratch build without `clearenv()` failed both of its checks.
    - `fuzz` (since step 15): every fuzz target of `tests/fuzz`, built with `replay.c`, on its 100 seeds and on a fixed series of 665,000 inputs made from them, side by side, `fuzz_pcie` on its fake system: about 3 s (under Fuzzing, below).
    - The package check, `check_package.py` (since step 16), isn't a CTest test, as it needs the package: `tools/package.sh` runs it on the package it built (under Packaging).
    - The Python checks run with `python3 -I -B`.
- **`./tools/check.sh`** runs every check a step must pass: the analyze build from clean, then the dev, sanitize and release workflows. Logs go to `build/logs/`, and it ends with one line per check.
- **Sanitizers:** every test also runs under AddressSanitizer and UBSan, through the `sanitize` preset.
- **Static analysis:** GCC's analyzer on the helper, with room to follow every function's paths since step 15, clang-tidy on both (the analyze preset), clazy on the tray; since step 15 also clang's warnings on every source, as errors, in the fuzz preset.
- **Fuzzing:** the argument grammar, every text parser and the register reader, by the fuzz targets in `tests/fuzz` since step 15; before, each step fuzzed its parsers with scratch targets (the last item). A step that changes a parser, or the register reader, also runs `./tools/fuzz.sh`.
    - The targets. Each checks what egpuctl's code makes of an input against a naive version written another way, or by writing back what was read. `fuzz_args`: the grammar written out a second time: a command line `args_parse()` takes rebuilds into exactly the arguments given, each option at most once; one it refuses names an argument it was given, or none, with a reason that fits that one; `--json` is seen even then; and `args_show()`, and naive `args_is_pci_address()` and `args_parse_clocks()`. `fuzz_sysfs`: the hex, Y/N and lockdown parsers, and `sysfs_read()` and `sysfs_link_name()` on a file and a link made from the input, into buffers of several sizes. `fuzz_egpu`: `egpu_parse_path()` against one that splits the whole path first, to more devices than any path has, and `egpu_join()`. `fuzz_json`: the reader, whose members the writer gives back byte for byte; the writer, given things to add, some where they can't go, against a model with escapes of its own, and a flat object it wrote read back. `fuzz_record`: `record_parse()` keeps every rule of the format or leaves the record empty; records as run fills them are written and read back as written. `fuzz_nvidia`: `nvidia_parse()` against a naive splitter, its values rebuilding the line; `nvidia_parse_number()` against v4's `head -n1 | tr -d ' '` and its expressions through regex.h. `fuzz_host`: the tests on the command line and the block file against naive versions of v4's grep and bash's `$(<)`. `fuzz_grub`: v4's `grep -F`, `grep -E`, sed and awk, its expression through regex.h, each edit into buffers with room, just enough and a byte short, and undo after prepare giving the file back; and the menu's search, `files_contains()`, on the input as a file, which reads it 4 KiB at a time: the parameters found wherever they are, and every 8 bytes that straddle the end of a chunk found there. `fuzz_kmsg`: `kmsg_parse_line()` against a parser that finds the commas first, and the scanner, fed whole and in pieces of random sizes, against a naive search of the whole log. `fuzz_pcie`: the register reader on the input as the fake device's config file, against a model of libpci 3.15's capability walk (as v4tools.py has it) and pcie.c's rules, with v4's words for each register; then masked writes of the three registers egpuctl writes, and of Link Status, which it never writes, with the config file compared byte for byte after each (H2, H3). `fuzz_pcie` runs only on the fake system, through `fake_device.py`, and refuses to start where `/sys` isn't the fake one: a marker file, and not sysfs.
    - Two builds. In the dev, sanitize and release presets `replay.c` gives each target a `main()`, and the test `fuzz` (`check_fuzz.py`) runs it on its seeds and on a fixed series of inputs made from them: bits flipped, bytes changed, put in or taken out, a part repeated, the input cut short, another seed spliced in, each input in a buffer of its own size. A target that fails shows the input it failed on, and `--save` writes it to a file; it leaves no core dump. In the fuzz preset each target is a libFuzzer program: `./tools/fuzz.sh [SECONDS]` runs them all side by side for SECONDS, 60 by default, each from its seeds and the corpus earlier runs kept in `build/fuzz/corpus/NAME`; their logs go to `build/logs/fuzz-NAME.log`, the inputs they fail on to `build/fuzz/crashes`.
    - The seeds come from the fake laptop (`seeds.py`): its command lines, sysfs values and paths, lock records, nvidia-smi's answers, `/proc/cmdline`, the block file, the GRUB file and menu, the kernel log and the eGPU path's configuration spaces; and a few at the limits egpuctl keeps (C2): the longest argument shown, 316 devices on a path, the longest string the JSON reader keeps, a kernel log line of `KMSG_LINE_SIZE` bytes and one longer, and a GRUB file over three of the menu search's chunks, in lines that don't repeat, so what straddles the end of a chunk is found there or nowhere.
    - Step 15's results. Writing the models found two latent flaws, both fixed: `nvidia_parse_number()` took a fraction that rounded up past 999999999, and `pcie_write()`'s written value could keep bits of VALUE and MASK past a 16-bit register's width. Neither could happen with what nvidia-smi prints or what egpuctl passes. Eleven deliberate faults, at least one per target, each in a scratch build without sanitizers, each failed its own target in the replay alone (the JSON one fuzz_record too): an option given twice taken, a path keeping one device more than it has room for, sed's last line given a line break, the block file's NUL bytes kept, DEL written unescaped, the longest record line taken as too long, the rounding decided by the fraction's last digit, every register write 32 bits wide (H2), ok taken whatever the code, a value one byte too long cut instead of refused, and the menu's search keeping nothing of the chunk before. With libFuzzer, `./tools/fuzz.sh 300` twice, all ten targets side by side for five minutes, the second on the final code and from the corpus the first had kept: 151 million inputs, then 165 million; no finding.
    - Before step 15, by scratch targets: the grammar, the JSON writer, the sysfs parsers, the PCI path parser, and the register reader: 10,000 random and hostile configuration spaces through the sanitize build, compared register by register with a model of libpci's capability walk and pcie.c's rules. Step 8 added no parser: what egpuctl reads from a program's output comes with the commands that read it. Step 9's, with libFuzzer (clang's `-fsanitize=fuzzer`) and ASan and UBSan, 32 million inputs in four minutes: the JSON reader against the writer (whatever it takes, the writer writes back byte for byte), `record_parse()` (a record it takes keeps every rule of the format, one it refuses leaves nothing behind), `nvidia_parse()` (the values it keeps rebuild nvidia-smi's line) and the tests on the command line and the block file, against naive ones. Step 10's, the same way, 6.5 million inputs in three minutes: `grub_add_params()`, `grub_remove_params()`, `grub_has_cmdline()` and `host_block_text_in_place()` against naive versions written another way, and undo after prepare giving the text back. Then 3,175 inputs, 3,000 random GRUB-like texts and the 175 the fuzzer kept, through v4's own sed, awk and grep: no difference, apart from grep -E where a NUL byte makes grep read the file as binary. Step 11's, the same way, 12 million inputs in seven minutes: `kmsg_parse_line()` against a naive parser written another way, and the kernel log scanner, fed each input whole and in pieces of random sizes up to two lines' worth, against a naive search of the whole log. No difference, no finding. Step 12 added no parser: what it reads, it reads through the parsers and the register reader fuzzed before. Step 13's, the same way, 98 million inputs in two runs of three minutes: run.c's `parse_number()`, which reads nvidia-smi's numbers in step 5, against a naive version on v4's own regular expressions through regex.h (87 million), and `record_format()`, the lock record's writer, against `record_parse()`, where any record run can write reads back as written (11 million). No difference, no finding.
- **Release build:** the `hardening` test on it, as on every build: the hardening flags (S7), its libraries from the system's folders alone (S1, S2), `clearenv()` and no environment reads (S2, S5). The release preset is CMake's plain Release. The package's build (since step 16) has makepkg's own flags instead (on this machine `-O2 -D_FORTIFY_SOURCE=3 -fstack-clash-protection -fcf-protection`, LTO and stripping, under Packaging); its `check()` runs every test on that build, and `check_package.py` checks the file owners and modes in the package (S1) and runs the hardening test on the stripped program in it.

Most of the tray, its state logic included, can be tested without a desktop. The tray icon and notifications are checked on the user's desktop.

**On the user's machine, in this order (the user runs each command)**

1. `./tools/package.sh` builds the package and checks it; its `check()` runs the tests again with makepkg's flags (Claude Code may run it, as it installs nothing). The user installs that file with the `sudo pacman -U …` it gives, then `pacman -Qi egpuctl`, `pacman -Qkk egpuctl` and `ls -l /usr/bin/egpuctl` show what pacman installed.
2. Compare `sudo egpuctl status` with v4's `status`: the same facts, read-only.
3. After the box has settled, the user runs `sudo egpuctl run 4 none --dry-run` and pastes the output. Check every planned write against v4's rules.

Items 1 to 3 were done with the package on Nov 27, and item 4 the same day, the first real run, `status` and an evening of games (under "The user's laptop"). Item 5, the week of cold boots, is next.
4. First real run, at a quiet moment: a fresh Timeshift snapshot, nothing unsaved, from a terminal. Then `status` and a short game.
5. A week of normal use with cold boots, locking from the terminal first, then from the tray.
6. One replug with the driver not loaded: the tray must wait for the box to settle, and the GPU's sysfs inode number must change.

v4 stays at hand the whole time. Never replug while the driver is loaded.

**Done when**

- [x] The harness shows v4's results in every scenario, apart from the listed changes (step 14)
- [ ] All tests pass under the sanitizers; the analyzers and clazy report nothing
- [x] Fuzzing finds no crash (step 15)
- [x] The dry run on the user's machine plans exactly v4's writes (Nov 23 with the dev build, Nov 27 with the package)
- [x] The first real run locks at Gen 4, loads the driver, and a game runs (Nov 27)
- [ ] Five cold boots, each locked from the tray without a problem
- [ ] The replug test passes
- [ ] The tray starts at login and survives a Plasma restart

## Development plan

The helper comes first, in 16 small steps; steps 1 to 16 are done, and the checks on the user's machine follow. Each step ends with something that builds and runs, and nothing before step 9 needs root. One commit per step, tagged `step-01` to `step-16`.

**Foundations: nothing touches the system**

- [x] **1. Project setup:** CMake, presets, warnings and hardening, `texts.h`, `help` and `version`, git. Done Nov 21 (`step-01`). The CMake files and `.gitignore` didn't exist yet and were written from this brief.
    - The user's README is theirs: add to it only with their OK.
- [x] **2. Command skeleton:** the command table, the argument grammar (S3), the help texts (general, and one per command, written from v4's header comment and usage text), exit codes. Done Nov 21 (`step-02`); the grammar is under "The command line".
- [x] **3. Messages and errors:** v4's log, step, warn and fail output, the journal through `syslog()`, JSON lines, result codes. Done Nov 21 (`step-03`); the JSON format is under Interface.
- [x] **4. Tests:** CTest, unit tests for the grammar and the messages, the sanitizer preset. Done Nov 22 (`step-04`), together with the analyze preset (GCC's analyzer and clang-tidy) and the workflow presets.

**Reading the system: read-only, safe on the user's machine**

- [x] **5. Reading sysfs:** small files read safely, numbers parsed, the fake sysfs folder for tests (S5). Start the harness's fake system here and grow it with each step. Done Nov 22 (`step-05`), with the fake system mounted over the real paths and no test hooks (Testing and verification).
- [x] **6. Finding the eGPU:** the GPU, its functions, and the PCI path up to the root port. Done Nov 22 (`step-06`); how it works is under "Finding the eGPU".
- [x] **7. PCI registers through libpci:** capabilities, reading and decoding registers, named constants (C4). Done Nov 22 (`step-07`); how it works is under "PCI registers".
- [x] **8. Running other programs:** absolute paths, a clean environment, time limits, abandoning a stuck program (R1). Done Nov 22 (`step-08`); how it works is under "Running other programs". The journal's sync after a failure is its first user, and the fake system fakes every program egpuctl runs.
- [x] **9. `status`:** the first complete command. The user runs it with sudo and compares it with v4's. Done Nov 22 (`step-09`); how it works is under "status", and the lock record's format, fixed for it, under State file. The user ran it with sudo next to v4's status the same day, the link locked by v4 and the driver loaded: the same lines, apart from the lock record's and nvidia-smi's indent.

**Changing the system: carefully**

- [x] **10. `prepare` and `undo`:** files written whole, backups, the GRUB line, all tested on a fake root. Done Nov 22 (`step-10`); how they work is under "prepare and undo" and "Files in /etc and /boot". undo leaves v4's copy in /usr/local/sbin and says so, which settled an open question. On the laptop, everything is in place already: the block file has v4's exact text and the GRUB file v4's parameters.
- [x] **11. `run`, planning:** every check and `--dry-run` (H6), then the dry run on the user's machine, run by the user. Done Nov 22 (`step-11`); how run works is under "run". The user ran the dry run on the laptop on Nov 23, the box settled and the driver not loaded: exactly v4's writes, in v4's order, with the port's other bits kept by v4's masks (under "The user's laptop"). The user agreed to the four decisions it took: run without `--dry-run` stops after its checks until steps 12 and 13; the dry run's plan in setpci's notation, in sequence; a register that can't be read isn't written (H3); the kernel log from `/dev/kmsg`.
- [x] **12. `run`, the lock:** keep awake, ASPM and L1 substates off, lock, retrain and verify, held signals (R3), journal syncs (R4). Done Nov 23 (`step-12`); how it works is under "run" and "PCI registers". Tested on the fake system only, where a fake program plays the hardware's part (step 14's simulator does in the harness); on the laptop, run keeps waiting for the gates under Rollout. The user agreed to the five decisions it took: H1 checked before each step's writes and before the retrain, with the GPU's sysfs inode; R3's window to the end of step 3, then `interrupted`; R4's sync right before Retrain Link; a write that fails reported, and only v4's three registers writable; the writes silent, as v4's.
- [x] **13. `run`, the driver:** module loading, the checks after it, clocks, the state file, the run lock (H7), which prepare and undo take too (proposed in step 10). Done Nov 24 (`step-13`); how it works is under "run", "The run lock" and State file. Tested on the fake system only, where the fake modprobe and nvidia-smi play the driver's part; on the laptop, run keeps waiting for the gates under Rollout. The user agreed to the five decisions it took: R3's hold through step 4, a held signal then stopping the run before the clocks; the lock record written by a run that got to step 1, so one that stops in its checks leaves it as it was; the run lock taken by run, prepare and undo, not by status or a dry run; H1 checked again before step 4's writes, a change then meaning the lock is lost (`gpu-lost-after-load`); a module loaded only when modprobe ended within its limit.
- [x] **14. Comparison harness:** v4's scenarios against the C program, every difference fixed or listed. Done Nov 25 (`step-14`); how it works is under Testing and verification. It runs v4 itself, on the fake system only, with a simulator in the hardware's place. egpuctl did what v4 does in every scenario, apart from the listed changes; the harness found three more, all listed now under Feature parity rather than changed in egpuctl: bash's own error before v4's warning when power/control can't be written, v4's warning in setpci's words where egpuctl gives its own (H3), and bash's `command -v` taking a file v4 can't execute for an installed program. The user agreed to the five decisions it took: the simulator a FUSE server over `/sys/devices/pci0000:00` with the hardware's register rules, in the harness only; v4 run unchanged, as with sudo, its setpci, logger and dmesg faked from pciutils' and util-linux's behaviour; the comparison by timeline, egpuctl's expected run worked out from v4's with each deliberate change named, the dry run against v4's own writes, and no hazard allowed; the three differences found listed, not changed; the harness in all three presets and in the package's `check()`, about 45 s each.
- [x] **15. Hardening pass:** fuzz targets for the grammar, every parser and the register reader in `tests/`, `clearenv()` first thing in `main()` (S2), a last look at the analyzer and clang-tidy (in the analyze preset since step 4), release-build checks (S5, S7). Done Nov 26 (`step-15`). Ten fuzz targets in `tests/fuzz`, each against a naive version or a round trip, replayed by the test `fuzz` in every preset and run with libFuzzer by `./tools/fuzz.sh`; `fuzz_pcie` on the fake system only. run.c's number parser moved to nvidia.c, so its target reaches it. The targets' models found two latent flaws, fixed: a fraction rounded up past 999999999 was taken, and `pcie_write()`'s written value could keep bits past a 16-bit register's width; neither could happen with what egpuctl passes or nvidia-smi prints. `clearenv()` first in `main()`. The last look: GCC's analyzer with room for every function's paths, `android-cloexec-*` in clang-tidy, clang's warnings on every source in the fuzz preset, which found an unused variable in runlock.c. The `hardening` test checks a root program's libraries too, on every build, the release one among them. The user agreed to the six decisions it took: the fuzz targets, replayed in every check and run with libFuzzer by `./tools/fuzz.sh`, apart from `check.sh`; `fuzz_pcie` on the fake system only; the number parser in nvidia.c, with the two fixes; `clearenv()` first, egpuctl stopping should it fail; the analyzers' last look; makepkg's own flags tested with the package in step 16, the release preset staying CMake's Release.
- [x] **16. Package:** the PKGBUILD, then the checks on the user's machine from Testing and verification. Done Nov 27 (`step-16`); how it works is under Packaging. The PKGBUILD builds the last commit of `master` with makepkg's flags, its `check()` runs every test, and `tools/package.sh` runs makepkg on a copy in `build/package`, installing nothing, then `tests/check_package.py` on the package: S1, its files and metadata, the program's version and the hardening test on the stripped program. CMake's install rules, README.md and CHANGELOG.md came with it. Before the commit, the whole flow ran on a scratch clone with this step committed in it: makepkg built the package with LTO and no warning, `check()` passed all 23 tests in 207 s, and `check_package.py` passed its 12 checks, about 3.5 minutes in all; the clone's tracked PKGBUILD stayed as it was. The user agreed to the decisions it took: the block file stays prepare's, which settled an open question; `tools/package.sh` and `sudo pacman -U` instead of `makepkg -sri`; the version from `pkgver()`; makepkg's flags alone with `CMAKE_BUILD_TYPE=None`; the helper's dependencies alone; the README drafted for their review. The checks on the user's machine come next: the package installed, `status` next to v4's, the dry run, the first real run.

**The tray** gets its own list once the helper has passed the week of cold boots. A draft order, to agree with the user then:

1. CMake for C++23, Qt 6, KF6 and libudev; the state logic as a plain class, with replay tests.
2. Watching: the udev monitor, the sysfs reads at start, the state file, the settle timer.
3. The tray icon and menu for every state; the texts file.
4. Start: the pkexec runner, JSON line parsing, exit codes 126 and 127, the interface check.
5. The nvidia-smi monitor and Not responding.
6. The details window, Full status, Settings and Start at login.
7. Notifications, the package files, and the checks for login and a Plasma restart.

## Feature parity with v4

egpuctl keeps everything v4 does, except the boot service and what existed only for it. The rows marked Changed are the deliberate differences the comparison harness allows.

| v4 feature | In egpuctl | Notes |
| --- | --- | --- |
| `run GEN CLOCKS`: checks, five steps, messages, waits | Kept | Same register writes and order |
| Journal sync before loading the driver and at the end | Changed | Also right before the retrain, after the Link Control 2 writes (R4, since step 12) |
| Outside programs: no time limit, the script's environment, the terminal's session | Changed | Each has a time limit: then SIGTERM, then SIGKILL, and one stuck in the kernel is left running and reported (R1). A fixed environment and a session of its own (S4) |
| Ctrl+C stops a run anywhere | Changed | Held during the lock, from the first Link Control 2 write to the end of step 3, with SIGTERM, SIGHUP and SIGQUIT; then it stops the run there, before the driver loads: `interrupted` (R3, since step 12). Held while the driver loads too, to the end of step 4; then it stops the run there, before the clocks (since step 13) |
| — | New | `--dry-run`, `--json`, the state file, `busy`, `version` |
| — | New | The target checked again before each step's writes and before the retrain: the GPU's sysfs inode, its vendor ID, the port above it and its type (H1, since step 12): `gpu-changed`. Since step 13 also before step 4's writes, once the driver is loaded: the lock is lost then, `gpu-lost-after-load`; a GPU that doesn't answer gets v4's message there, before the writes v4 made first |
| `load_mod`: a module loaded when `/sys/module/NAME` is there, however long modprobe took | Changed | Also only when modprobe ended within its limit, 60 s (R1); one stopped at its limit, or left running in the kernel, hasn't loaded (since step 13) |
| `set_clocks`: nvidia-smi's numbers in bash, of any length, a clock with a leading zero read as octal | Changed | Decimal, up to 999999999, also once rounded up (since step 15); a query that ran past its limit counts as one it can't read (since step 13). nvidia-smi writes neither, so nothing changes here |
| `wr` through setpci, which ignored a write the kernel refused | Changed | A write that fails gives a warning, "...: the write failed"; ASPM and L1 substates go on, and the lock and the retrain stop, as after v4's failed `wr` (since step 12) |
| `echo on > power/control`, through a link at its end; a write that fails gives bash's own error, "…: line 360: …/power/control: Is a directory", then v4's warning | Changed | Only into a regular file that is there, never through a link; a failure gives v4's warning alone (the shell's error found by the harness in step 14) |
| `status` | Kept | The boot-service lines become the lock record: v4's "Automatic setup" step, and its last line, which started the service |
| `status`: nvidia-smi whenever the driver is loaded | Changed | Only when the GPU answers and Link Control 2 of the port and the GPU holds a lock (autonomous speed changes off on both); otherwise a warning says why. Waking a GPU whose link isn't locked can reset the laptop |
| `status`: nvidia-smi's table printed as it came, outside the journal; `status` exited with nvidia-smi's exit code | Changed | Each line it prints is a message: indented, in the journal and in the JSON. `status` exits with 0 once it has shown the state |
| `status` and `run`: the boot blacklist and the block file found anywhere in their files, however long | Changed | Read whole up to 64 KiB (C2), enough for any kernel command line; a longer file holds no block |
| `prepare`, with a GRUB rebuild only when needed and a backup of the GRUB file | Kept | |
| `prepare` and `uninstall`: files written in place (`printf >`, `cat >`, `cp -a`), a link in the way followed, except by `sed -i` | Changed | Every file written whole (S6): a temporary file, synced, then renamed; a link in the way replaced, never followed. A folder where the backup goes stops prepare ("Could not back up …"); v4's `cp` put the backup inside it |
| `prepare`: `mkdir -p /etc/modprobe.d` | Changed | No folder is made: it comes with kmod, which modprobe needs anyway. Without it, "Could not write …" |
| `prepare`: the GRUB file read however long, and checked after sed ("…; the original is at …") | Changed | Read whole up to 64 KiB (C2), or "Could not read …: it is longer than 64 KiB" (`file-read-failed`) before anything changes. The edit is made in memory and written whole, so it can't come out without the parameters; v4's check after it, and its message, are gone |
| `update-grub` or `grub-mkconfig` printing to the terminal as it goes, outside the journal; `daemon-reload`'s stdout the same | Changed | Each line is a message, in the journal and the JSON, once the program has finished; "Updating the GRUB menu with …" says first what takes the time |
| A tool's own error on stderr (bash, `cp`, `sed`) before v4's failure message | Changed | A warning with the reason in the C library's words, then v4's message, both in the journal |
| `prepare`'s closing text, ending "To have that happen automatically instead: … install" | Changed | Without that line, gone with `install` |
| `uninstall` / `undo` | Changed | Removes the blocks, the kernel parameters and leftovers of v3 and v4; pacman removes the program. v4's copy in `/usr/local/sbin` stays, and undo says so in its first step (settled in step 10); v4 deleted it as its last step |
| `install [GEN]`: blocks, copy to /usr/local, boot service, udev rule | Dropped | Prints why and exits with 1. Blocks: `prepare`. Program: the package |
| Output for systemd (`<4>` and `<3>` prefixes) | Dropped | Only the boot service used it |
| `help`, `-h`, `--help` | Changed | Adds `help COMMAND`; no command exits with 0, and an unknown one prints the help to stderr (v4: stdout, exit 1); texts in texts.h |
| `EGPU_GPU`, `EGPU_FORCE` | Changed | Now `--gpu ADDRESS` and `--force`; "Several NVIDIA GPUs found" names `--gpu` |
| An NVIDIA GPU whose address doesn't fit v4's pattern (a PCI domain above ffff) | Changed | Not counted. v4 counted it, then stopped at it with "GPU address '…' not found" |
| `EGPU_GPU` with a malformed address: "GPU address '…' not found", after the root and lockdown checks | Changed | Stops at the grammar, before any action: "--gpu needs a full PCI address, such as 0000:03:00.0". v4's message stays for a valid address that isn't on the bus |
| Extra arguments after a command: ignored (`run 4 none extra` ran the lock) | Changed | Rejected before any action (S3) |
| A wrong GEN or CLOCKS: the usage on stdout, then `[X]` on stderr | Changed | The command's help on stderr, then `[X]`; with `--json` only the result line |
| `EGPU_SYSFS` and the other test variables | Dropped | No build has test hooks; the tests mount their fakes over the real paths (S5) |
| Check that setpci exists | Dropped | libpci is linked in |
| L1 substates through `ECAP_L1PM+04.l`, the read-only L1 PM Substates Capabilities register: shown as on when supported, and a write that changed nothing | Changed | L1 PM Substates Control 1, `ECAP_L1PM+08.l`: status shows whether they are enabled, and run turns the enable bits off. No device on this laptop's eGPU path has the capability, so nothing changes here |
| A register that reads all ones, or one in a capability where none can be (in the header, or past the end of its part): shown as a value, such as "unknown (15) x63" | Changed | Unreadable (H3), with v4's words for a register it couldn't read |
| `wr`, setpci's masked write, on a register that reads all ones: written back with the change, the other bits all ones | Changed | Not written (H3). A warning says why; then, as after v4's `wr` failed, ASPM and L1 substates go on and the lock stops with v4's message (since step 11, in the dry run) |
| `wr`'s warning when setpci failed: "setpci -s DEV REG=VALUE:MASK failed: " and setpci's own error, such as "setpci: 0000:03:00.1: Instance #0 of Capability 0010 not found - there are no capabilities with that id." for a function that doesn't answer | Changed | egpuctl's own words for why the register isn't written: "Cannot write DEV REG=VALUE:MASK: it doesn't answer", "...: it doesn't have that register" or "...: the write failed" (H3; the wording found by the harness in step 14) |
| `command -v` for nvidia-smi, update-grub and grub-mkconfig, which also reports a file v4 can't execute, when it finds no other: v4 then runs it and fails | Changed | Only a regular file egpuctl may execute is installed (`program_installed()`); otherwise "nvidia-smi not found; clocks untouched", or grub-mkconfig in place of update-grub (found by the harness in step 14) |
| Kernel lockdown check, CLx and supergfxd warnings, "driver already loaded" explanations | Kept | |
| Journal tag `egpu-linklock`, in the reset hints after a run and in the search that "The NVIDIA driver is already loaded" asks for | Changed | Now `egpuctl`, like the program; the hint's "(how far this script got)" reads "(how far egpuctl got)" |
| Program name egpu-linklock | Changed | Now egpuctl; the tray is egpuctl-tray |
| Commands named inside messages ("run '… install'") | Changed | egpuctl's own commands; `install` becomes `prepare` |
| Messages written inside the script's code | Changed | Every text in texts.h (C6) |

## Rollout and rollback

v4 stays the user's working tool until egpuctl has passed four gates, and going back is always one command. A stage starts only when the gate before it is passed. A failed gate means a fix and a repeat of that stage, with v4 still in use.

1. **Build:** the C23 helper, tests, harness and analyzers, all against fakes. Gate: the harness matches v4 and every check is clean.
2. **The user's machine:** `status`, the dry run, the first real run. Gate: the dry run plans exactly v4's writes, and the first run locks at Gen 4. Passed Nov 27, with the package.
3. **Daily use:** locking from the terminal through cold boots, with v4 as the fallback. Gate: a week of cold boots without a problem.
4. **Tray:** build it, test it on Plasma, lock from the tray. Gate: every Done-when box ticked.
5. **v4 retired**, kept as an archive.

**Going back to v4**

- Both versions use the same driver blocks and kernel parameters, so switching changes no setup. The user just runs `sudo ./egpu-linklock.sh run 4 none` instead.
- Running both in one boot is safe: whichever runs second finds the driver loaded and stops.
- To remove the new programs: `sudo pacman -R egpuctl`. Skip `undo` when going back to v4, since v4 needs the same blocks.
- After a reset during testing, `sudo journalctl -b -1 -t egpuctl` shows how far the run got. The Timeshift snapshot from the first real run covers anything else.
- The user keeps v4 where it is until the tray gate is passed, and after that as an archive.

## Open questions and settled decisions

Two questions are still open; ask the user when the step that needs the answer comes up.

- [ ] The repository already has a remote, `origin` on the user's GitHub (github.com/ydze/egpuctl). Should each step be pushed there, to review it as a commit? Nothing is pushed until they say so.
- [ ] Later: should the tray offer "lock when the box is ready"? It would still ask for the password. Skipping the password needs a polkit rule (one more system file), and then memory safety in argument handling becomes a security matter (S3, C5).

**Settled**

| Decision | Settled on |
| --- | --- |
| Claude Code writes all the code; the user reviews and runs the hardware steps | Nov 21 |
| C23 with CMake's `-std=c2x`, the same mode as `-std=c23` | Nov 21 |
| The command line: options after the command, any order, each once; `COMMAND --help`; grammar errors as in v4, the help then `[X]` (under "The command line") | Nov 21 |
| `install` prints why it's gone and exits with 1 | Nov 21 |
| The JSON line format and the result codes (under Interface) | Nov 21 |
| Write errors on stdout and stderr are ignored (R2); a message that's too long is cut and marked | Nov 21 |
| The `egpuctl_core` library, CTest, test and workflow presets, and the analyze preset | Nov 22 |
| No test hooks: the tests mount their fakes over the real paths, and the harness's simulator replaces a test register layer | Nov 22 |
| Every check runs as `./tools/check.sh`; builds and checks run as plain single commands | Nov 22 |
| How egpuctl finds the eGPU (under "Finding the eGPU") | Nov 22 |
| L1 substates through Control 1 (`ECAP_L1PM+08.l`), not v4's Capabilities register (`+04.l`) | Nov 22 |
| How egpuctl reads PCI registers (under "PCI registers"), and the code `pci-error` | Nov 22 |
| `clearenv()` first thing in `main()`, in step 15, so no library reads the environment (S2) | Nov 22 |
| How egpuctl runs other programs (under "Running other programs"), `sync` among them as in v4 | Nov 22 |
| Once the result is out, later messages go to the journal only | Nov 22 |
| The lock record's format (under State file), fixed in step 9 so `status` reads it; `run` writes it in step 13 | Nov 22 |
| `status` runs nvidia-smi only when the GPU answers and the link is locked | Nov 22 |
| How `status` works (under "status"), and its JSON (under Interface); it only reads, so it takes no run lock | Nov 22 |
| v4's copy in `reference/` is executable, so the user can run it from there; its content never changes | Nov 22 |
| `undo` leaves the copy that v3 and v4 installed in `/usr/local/sbin`, the user's fallback, and says so; v4's `uninstall` deleted it | Nov 22 |
| How prepare and undo work (under "prepare and undo"), files written whole (under "Files in /etc and /boot"), and the code `file-read-failed` | Nov 22 |
| prepare writes v4's exact block text, so v4 and egpuctl each find the other's block in place | Nov 22 |
| S6's fixed permissions: set by egpuctl, never by the umask; root's and 0644 for a new file, the old file's own for an edited one, and its times too for the backup (under the requirements) | Nov 22 |
| update-grub's lines become messages once it has finished, after a line that says it runs; a failure's reason comes first, as a warning before v4's message | Nov 22 |
| prepare makes no folder in /etc (kmod has /etc/modprobe.d), and edits a GRUB file of up to 64 KiB (C2) | Nov 22 |
| How run's checks and its dry run work (under "run"); without `--dry-run`, run stops after its checks with `not-written-yet` until steps 12 and 13 | Nov 22 |
| A dry run shows each write in v4's setpci notation, with what is there and what the write would leave, in sequence, and the programs the run would start | Nov 22 |
| A register that can't be read isn't written (H3): a warning, then ASPM and L1 substates go on and the lock stops, as after v4's `wr` failed | Nov 22 |
| When the driver loaded comes from `/dev/kmsg` (`kmsg.c`), which the tests fake as a regular file | Nov 22 |
| H1: the target checked again before each step's writes and before the retrain, the GPU's sysfs inode among the checks; the code `gpu-changed` | Nov 23 |
| R3: SIGINT, SIGTERM, SIGHUP and SIGQUIT held from the first Link Control 2 write to the end of step 3, then a held one stops the run there with `interrupted`; outside the lock, Ctrl+C ends egpuctl at once, as in v4, and a program it waits for runs on to its own end | Nov 23 |
| R4: the journal synced right before the Retrain Link write, inside R3's window | Nov 23 |
| pcie.c writes only the three registers v4 writes, opening a config file read-write only for a write; a write libpci reports failed is a warning, and stops the lock as v4's failed `wr` | Nov 23 |
| run's writes are silent, as v4's were; the report lines and `show_state()` after them show what they did | Nov 23 |
| R3 holds the signals through step 4 too: one that came while the driver loaded stops the run once the driver is checked, before the clocks (`interrupted`); step 5 isn't held | Nov 24 |
| The lock record is written from step 1 on, success or failure, through `output_fail()`'s hook before the failure is printed; a run that stops in its checks leaves the record as it was; a record that can't be written is a warning | Nov 24 |
| The run lock (H7) is a `flock()` on `/run/egpuctl/lock`, taken after the preflight by run, prepare and undo, not by status or a dry run; `/run/egpuctl` root's and 0755 whatever the umask | Nov 24 |
| H1 is checked again before step 4's writes; a change found then means the lock is lost: `gpu-lost-after-load`, reboot | Nov 24 |
| A module is loaded when modprobe ended within its limit and its folder is in `/sys/module`; modprobe's output is one warning, as v4's | Nov 24 |
| The code `not-written-yet` is gone, as every command is written | Nov 24 |
| The comparison harness's simulator is a FUSE server over `/sys/devices/pci0000:00` with the hardware's register rules, in the harness only; the other tests keep plain config files | Nov 25 |
| The harness runs v4 unchanged, as with sudo: a clean environment, `LC_ALL=C`, `TMPDIR` and a PATH of links in the fake system; v4's setpci, logger and dmesg are faked | Nov 25 |
| v4 and egpuctl are compared by their timelines: egpuctl's run worked out from v4's with each deliberate change named, the dry run from v4's own writes, and no hazard allowed | Nov 25 |
| The three differences the harness found are listed under Feature parity, not changed in egpuctl | Nov 25 |
| The harness runs in the dev, sanitize and release presets, and in the package's `check()` | Nov 25 |
| The fuzz targets in `tests/fuzz`, each against a naive version or a round trip; replayed by the test `fuzz` in every preset, and run with libFuzzer in the fuzz preset by `./tools/fuzz.sh`, apart from `check.sh`, by a step that changes a parser | Nov 26 |
| `fuzz_pcie` writes only the fake device's config file: it runs on the fake system alone and refuses to start anywhere else | Nov 26 |
| run.c's number parser in nvidia.c, `nvidia_parse_number()`; a fraction rounded up past 999999999 refused, and `pcie_write()`'s written value kept to the register's width | Nov 26 |
| `clearenv()` first thing in `main()`; should it fail, a message and exit 1 | Nov 26 |
| GCC's analyzer with room for every function's paths; `android-cloexec-*` in clang-tidy, the tests excepted, and `clang-analyzer-security.ArrayBound` left to egpuctl's own code; clang's warnings on every source in the fuzz preset | Nov 26 |
| The release preset stays CMake's Release; the `hardening` test checks a root program's libraries on every build, and makepkg's own flags are tested with the package in step 16 | Nov 26 |
| The package doesn't carry the modprobe.d block: `prepare` keeps writing it, so `pacman -R egpuctl` leaves the block v4 needs (under Outside the package) | Nov 27 |
| `tools/package.sh` builds the package from master's last commit and checks it, installing nothing; the user installs the checked file with `sudo pacman -U` (planned before: `makepkg -sri`) | Nov 27 |
| The package's version from `pkgver()`: the program's without its dash, then the commit, `1.0.0dev.r21.g1a2b3c4`; built with makepkg's flags alone (`CMAKE_BUILD_TYPE=None`), and `check()` runs every test | Nov 27 |
| The first package depends on what the helper links and runs; the tray's dependencies join with the tray | Nov 27 |
| Claude Code drafts the README for the user's review (step 16) | Nov 27 |
| Folder names `egpuctl/` and `egpuctl-tray/` in the repository | Nov 14 |
| Program names egpuctl and egpuctl-tray, renamed from egpu-linklock and egpu-tray | Oct 23 |
| Every text in texts.h, as `#define` literals the compiler checks, compiled in | Oct 23 |
| Start uses Gen 4 with clocks `none`, as the user runs it now | Oct 2026 |
| The box counts as settled after 20 s without a USB4 or PCI event, adjustable | Oct 2026 |
| Manual mode: no boot service, no lock at boot | Oct 18 |
| No NVML: its header comes with CUDA, not the driver; GPU numbers come from nvidia-smi | Oct 2026 |
| A root helper started by pkexec, not a daemon, D-Bus service or KAuth helper | Oct 2026 |
| KStatusNotifierItem and KNotification for the tray | Oct 2026 |
| One pacman package through a PKGBUILD | Oct 2026 |
