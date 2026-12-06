# egpuctl, the C23 helper

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

egpuctl is one C23 program with v4's commands, messages and register writes, minus the boot service. It runs as root, does one job per call and exits. Every text it shows lives in `texts.h`.

**Commands**

| Command | What it does | Change from v4 |
| --- | --- | --- |
| `link --lock GEN` | Locks the GPU link at GEN (1–4), then loads the driver; persistence mode on, the clocks and the power left at the driver's defaults | v4's `run GEN none`. Writes the state file; new `--json`. v4's other CLOCKS, `low` and `p0`, are gone: `clock` sets the clocks |
| `link --plan lock GEN` | Every check of `--lock`, then each write and program it would make, without changing anything (H6) | New |
| `link --unlock` | Puts Link Control 2 of the port and the GPU back at the PCIe defaults while no driver is at work on the GPU; refuses once the driver is loaded, when only a reboot unlocks it | New |
| `link --plan unlock` | Every check of `--unlock`, then the two writes it would make, without changing anything | New |
| `clock --lock CLOCKS` | Locks the GPU's memory and graphics clocks from the driver's own list: `low` the lowest memory clock it lists and the lowest graphics clock it lists with that one; `none` the driver's defaults, as `--unlock` | New. v4's `run GEN low` and `run GEN p0` set clocks of their own choosing, and `low` the power limit too |
| `clock --unlock` | Puts both clocks back to the driver's defaults | New |
| `clock --plan lock CLOCKS`, `clock --plan unlock` | Every check of `clock`, the driver's list for `low`, then the nvidia-smi calls it would make, without changing anything | New |
| `status` | Driver blocks, driver, conflicting software, link state of the path, nvidia-smi numbers | The boot-service lines become the lock record from the state file; new `--json`; new: whether modprobe runs the block |
| `system --prepare` | Adds the modprobe.d block, the softdep file and the kernel parameters; rebuilds the GRUB menu only if needed | v4's `prepare`. New `--json`; files written whole (S6); the softdep file, new |
| `system --restore` | Removes the driver blocks and kernel parameters, plus the boot-service files of v3 and v4 if still present | v4's `uninstall` (or `undo`). v4's copy in `/usr/local/sbin` stays, and restore says so; pacman removes egpuctl itself; the softdep file goes too; new `--json` |
| `system --plan prepare`, `system --plan restore` | What `--prepare` or `--restore` would change, without changing anything | New |
| `help`, `COMMAND help`, `version` | Built-in help; the program version and interface number | `version` and help for one command are new |

Two options replace v4's environment variables: `--gpu ADDRESS` (was `EGPU_GPU`) picks the GPU when there are several, and `--force` (was `EGPU_FORCE`) skips the switch-port check. ADDRESS is a full PCI address such as `0000:03:00.0`, matched by v4's pattern. `-h` and `--help` mean `help`, and `COMMAND help` explains one command, written from v4's header comment and usage text. With no command it shows the help and exits with 0, and an unknown command prints the help to stderr and exits with 1. v4 printed the help to stdout and exited with 1 in both cases; Feature parity lists the change.

**The command line** (`args.c`, `args.h`):

```
egpuctl [help]                       -h and --help mean help
egpuctl COMMAND help                 that command's help; -h and --help do the same
egpuctl version [--json]
egpuctl status [--json] [--gpu ADDRESS]
egpuctl link ACTION [--json] [--gpu ADDRESS] [--force]
    ACTION   --lock GEN, --unlock, --plan lock GEN or --plan unlock
egpuctl clock ACTION [--json] [--gpu ADDRESS]
    ACTION   --lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock
    CLOCKS   low or none
egpuctl system ACTION [--json]
    ACTION   --prepare, --restore, --plan prepare or --plan restore
```

- The command comes first; `-h` and `--help` there mean `help`, and so does no command at all. `link`, `clock` and `system` take exactly one action. The action and the options follow the command in any order, each at most once: `--lock` takes GEN (link's) or CLOCKS (clock's) as the next argument, `--plan` the action to plan without its dashes and then that action's own argument, `--gpu` its ADDRESS; there is no `--gpu=ADDRESS` or `--lock=4`. `help`, `-h` or `--help` anywhere after a command shows that command's help instead, whatever else is there.
- Each command takes only its own options: `link` takes `--json`, `--gpu` and `--force`; `clock` and `status` `--json` and `--gpu`; `system` and `version` `--json`; `help` nothing.
- Anything else is an error before any action (S3). An unknown command prints the overview to stderr (v4: stdout), exits with 1 and logs nothing, as in v4; so do v4's and egpuctl's old commands, `run`, `prepare`, `undo`, `uninstall` and `install`, so a script that still calls one notices. Any other mistake is a failure like any other: on the terminal the command's help, then `[X]` and the reason, on stderr; with `--json` only the result line, code `bad-arguments`. The journal gets the `FAIL:` line either way.
- A wrong or missing GEN keeps v4's message, "GEN must be 1, 2, 3 or 4", and a wrong or missing CLOCKS gets "CLOCKS must be low or none". The others are new: "--gpu needs a full PCI address, such as 0000:03:00.0", "egpuctl status doesn't take '--force'" (for `help link` too: "egpuctl help doesn't take 'link'"), "--json is given twice", "egpuctl link needs --lock GEN, --unlock, --plan lock GEN or --plan unlock", "egpuctl clock needs --lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock", "egpuctl system needs --prepare, --restore, --plan prepare or --plan restore", "egpuctl system takes one action at a time, not both --prepare and --restore", and "--plan needs what to plan after it: lock or unlock" for `link` and `clock`, "…: prepare or restore" for `system`. v4's `p0` isn't one of `clock`'s CLOCKS. An argument shown in a message has its control codes replaced by `?` and is cut after 40 characters.
- In this doc, "the lock", "the unlock", "prepare" and "restore" are short for `link --lock`, `link --unlock`, `system --prepare` and `system --restore`, "clock" for `clock --lock` or `clock --unlock`, and "the dry run" or "the plan" for their `--plan`; "a run" is one of them, from start to end.
- The exit codes are named in `exit_codes.h`: `EXIT_DONE` (0) and `EXIT_FAILED` (1).
- Every text that names a command names the new ones, the softdep file's text excepted (under "prepare and restore").

**What `link --lock` does, v4's `run` with CLOCKS `none`, in v4's order and with v4's messages**

Checks first. It validates the arguments, requires root, stops under kernel lockdown (`[integrity]` or `[confidentiality]` in `/sys/kernel/security/lockdown`), takes the run lock (H7), then waits up to 10 s for udev to settle.

- It stops if the driver is already loaded (`/sys/module/nvidia` exists). It explains which block is missing and when the driver loaded, from the `NVRM: loading NVIDIA` line in the kernel log.
- It finds exactly one NVIDIA display device (vendor `0x10de`, class `0x0300xx` or `0x0302xx`), unless `--gpu` names it. Then it finds the PCI path from the GPU up to the root port: the PCI addresses in its resolved sysfs path. The port right above the GPU is the second entry.
- It stops if the GPU is bound to a driver, if that port isn't a switch downstream port (PCIe port type 6), or if GEN is above the maximum link speed of the port or the GPU.
- It warns if USB4 low-power states are on (`/sys/module/thunderbolt/parameters/clx` is `Y`), if the modprobe.d block is missing, or if modprobe wouldn't run the block.
- "Before" prints the state: the link's speed and width, then for the port and the GPU the Link Control 2 target, autonomous speed changes, ASPM and L1 substates.

Then the five steps:

1. **Keep the path awake.** `power/control` = `on` for every device on the path and every GPU function; a warning if a port's `power_state` isn't D0.
2. **ASPM and L1 substates off** on every real link of the path, meaning links below a root port or downstream port. First the ASPM bits of Link Control (mask `0x0003`) on every function of the device side, then on the port. Then the enable bits of L1 PM Substates Control 1 (`ECAP_L1PM+08.l`, mask `0x0000000f`), in the same order; v4 used `ECAP_L1PM+04.l` (Feature parity). Each link is reported.
3. **Lock the link.** Link Control 2 gets `0x20 | GEN` under mask `0x002f`, on the port, then the GPU. It waits for training to end: the Link Training bit (`0x0800` of Link Status), polled every 0.1 s for up to 4 s. Then it sets Retrain Link (`0x0020` of Link Control) on the port, waits 0.1 s, waits for training again and waits 0.3 s. The GPU must answer (vendor ID `0x10de`, plus Data Link Layer Link Active where the port reports it), and the speed must be at most GEN. Above GEN means the lock didn't take; below GEN is a warning.
4. **Load the driver.** It syncs the journal, then runs `modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00`, then `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`; a failure of these three is only a warning. After udev settles (30 s at most) and 2 s more, it keeps the path awake again and restores Link Control 2 if the driver changed it. It turns ASPM off again if it came back, checks that the GPU still answers, and warns if the link is now above GEN.
5. **Clocks.** Persistence mode on; the clocks and the power limit stay at the driver's defaults, as v4's `none`.

Finally it records the result in the state file and syncs the journal. When stdout is a terminal, it prints v4's closing "Ready" text. Any stop prints the reason to stderr, logs it at `err`, syncs the journal and exits with 1; from step 1 on, it records the failure in the state file first. Nothing after a failed check loads the driver (H5).

**The other commands, as v4 does them**

- **status**, in v4's order: v4's "Automatic setup" section becomes the lock record from the state file, and whether it still applies, then the clock record where there is one. Then come the supergfxd warning, "Driver autoload blocks" (the boot blacklist in `/proc/cmdline`, the block file, the driver) and "eGPU link state" (the path, the state lines, whether the GPU answers). When the driver is loaded and the link locked, it adds `nvidia-smi` numbers: link gen and width, P-state, clocks, power.
- **system --prepare**, v4's `prepare`: it writes `/etc/modprobe.d/egpu-linklock.conf` unless the file already has v4's exact text, and, new, `/etc/modprobe.d/egpuctl-softdep.conf` the same way. It adds the parameters to `GRUB_CMDLINE_LINUX_DEFAULT` unless they're there, after a backup to `/etc/default/grub.egpu-backup`. It rebuilds the menu (`update-grub`, else `grub-mkconfig -o /boot/grub/grub.cfg`) only when `grub.cfg` lacks the parameters.
- **system --restore**, v4's `uninstall`: it removes `/etc/systemd/system/egpu-linklock.service` and `/etc/udev/rules.d/99-egpu-linklock.rules` if present, then reloads systemd and udev. It removes the modprobe.d file, the softdep file and the parameters from the GRUB file, rebuilds the menu, and prints v4's warning that the resets come back. v4 also deleted its installed copy here; egpuctl leaves it and says so.

**How each part is built**

| In v4 | In egpuctl |
| --- | --- |
| `setpci` reads and masked writes | libpci, the library setpci uses: it finds the PCIe and L1 PM Substates capabilities, then reads, masks and writes the same registers at the same widths |
| sysfs files (vendor, class, power, module) | Read and written directly (`sysfs.c`). A value is read whole into a fixed buffer, and one that doesn't fit is an error, never a cut value. Only regular files are read, a link at the end of a path isn't followed, and a FIFO can't make a read hang. The parsers accept exactly what the kernel writes, such as `0x10de` in lowercase hex; lockdown uses v4's test, `[integrity]` or `[confidentiality]` anywhere in the file. `power/control` gets what v4's echo wrote, `on` and a line break, only into a regular file that is there, never through a link (`sysfs_write()`) |
| `modprobe`, `udevadm`, `nvidia-smi`, `update-grub`, `systemctl`, `journalctl --sync`, `sync` | Run by absolute path, through posix_spawn (glibc's `pidfd_spawn`), with a fixed environment and a time limit (S4, R1), as under "Running other programs" |
| `dmesg`, to tell when the driver loaded | Reads the kernel log directly, `/dev/kmsg` as dmesg reads it (`kmsg.c`) |
| `logger` with priorities | `syslog()` with the tag `egpuctl` and the same priorities |
| Edits to the GRUB file and the modprobe.d file | Backup first, then the new file written whole: a temporary file, sync, then a rename (S6), in `files.c` |
| Help text and every message, inside the script | `texts.h`, compiled into the program; the code uses each text by name (C6) |

**Finding the eGPU**, as `egpu.c` does it (v4's `discover()`):

- `egpu_find()` returns a result (C3) and fills a `struct egpu`: the GPU, the port above it, the GPU's functions and the PCI path, v4's `GPU`, `DSP`, `GPU_FUNCS` and `CHAIN`. `egpu_fail()` stops with v4's message for a failure, with the code `no-gpu`, `several-gpus`, `gpu-not-found`, `no-gpu-path` or `no-port-above-gpu`.
- The search reads `vendor` and `class` of every entry in `/sys/bus/pci/devices` whose name is a full PCI address in v4's pattern, and counts vendor `0x10de` with class `0x0300xx` or `0x0302xx`. A device whose vendor or class can't be read doesn't count, and a folder that can't be read to its end counts as no GPU. The GPUs found are sorted by address, as v4's glob sorted them. "Several NVIDIA GPUs found" lists the first 16, then " ...", and names `--gpu`: "Choose one: sudo egpuctl ... --gpu <address>".
- `--gpu` skips the search, as v4's `EGPU_GPU` did, so it takes any device on the bus; its entry only has to lead to a device folder.
- The functions are the eight addresses that differ from the GPU's in the function number only, where they are on the bus: the same addresses, in the same order, as v4's glob `DDDD:BB:DD.*`.
- The path comes from `realpath()` of the GPU's entry, read from its end while each part is a full PCI address. It must end with the GPU itself, since a device's folder is named by its address, and it needs the GPU and at least the port above it. It holds up to `PATH_MAX / 13` devices, as many as any resolved path can, so no path is ever cut.

**PCI registers**, as `pcie.c` reads and writes them:

- libpci reads each device's configuration space from `/sys/bus/pci/devices/ADDRESS/config`, through its sysfs method only. Left to choose, libpci could fall back to I/O ports or `/dev/mem`, past the kernel. A read opens the config file read-only; only a write has libpci open it read-write, for that write alone, as libpci's `writeable` stays 0. strace in the fake system shows it (`O_RDONLY` for every read; for a write, the read `O_RDONLY`, then `O_RDWR` and one `pwrite64` of the register's width), and the `registers` test reads every register through a read-only mount. So status and a plan never open one for writing.
- Writes: `pcie_write()` does setpci's masked write `REG=VALUE:MASK`. It finds the capability afresh, reads the register (H3: one that can't be read isn't written: `absent` or `unreadable`), then writes `(old & ~MASK) | (VALUE & MASK)` at the register's width (H2), through `pci_write_word()` or `pci_write_long()`. Bits of VALUE and MASK past the width don't count (v4's masks never have any), so the value written, which the lock record keeps, is what the register holds. A write libpci reports failed gives the status `PCIE_WRITE_FAILED`; setpci ignored it, so v4 never noticed a refused write. Only the three registers v4 writes can be written: Link Control, Link Control 2 and L1 PM Substates Control 1; any other is refused untouched, Link Status among them, whose status bits a write would clear.
- The seven registers v4 reads are an enum, each with its capability, offset, width (v4's `.w` or `.l`, H2) and setpci's name, such as `CAP_EXP+30.w`, which egpuctl shows as it is. The offsets and field masks are named constants with the PCIe specification's names in `pcie_regs.h` (C4); `test_pcie` checks each against libpci's own `header.h` at compile time. The lock's own mask is one too, `PCIE_LINK_CONTROL_2_LOCK` (v4's `002f`).
- Each read starts afresh, as v4 ran setpci for each: libpci looks for the capability again, then reads the register. The result is a value, `absent` (the device answers but hasn't the capability) or `unreadable`: the read failed or gave all ones (H3), or the capability lies where none can be. A standard capability must lie between 0x40 and 0xff, an extended one between 0x100 and 0xfff, and the register within that part, so a malformed device can't point a read, or later a write, into the header.
- v4's words for values: `gen_name`, `type_name`, `link_line`, `lnkctl2_line`, `aspm_line` and `l1ss_line`, with v4's words when a register can't be read ("unreadable", "LnkCtl2 unreadable", "ASPM ?", "no L1 substates"), and `port_type`, `max_gen` and `cur_gen`, which give 0 then, as v4's did. The lines built from them (`show_state`, `report_link`) come with the commands that print them.
- libpci's warnings are dropped: a failed read already shows as all ones, and stderr stays clean for `--json`. Its errors, in practice only running out of memory, fail with the code `pci-error`.
- libpci and the environment: `pci_alloc()` reads `XDG_CACHE_HOME`, only to name the cache file for DNS lookups of device names, and libpci uses libudev only for name lookups too. egpuctl never looks up names, so neither touches what it does; S2 under the requirements has the rest.

**Running other programs**, as `program.c` does it:

- egpuctl runs only the programs in one table, each by its absolute path in `/usr/bin` (on Manjaro `/bin`, `/sbin` and `/usr/sbin` lead there): `journalctl`, `sync`, `modprobe`, `udevadm`, `nvidia-smi`, `systemctl`, `update-grub` and `grub-mkconfig`. The first argument is the program's name, as a shell passes it: `/usr/bin/modprobe` is a link to kmod, which acts by that name. `program_installed()` tells whether one is there, as v4's `command -v` did: a regular file egpuctl may execute. bash's `command -v` also reports one it can't execute, when it finds no other (Feature parity).
- `sync` is a program here, as in v4's `flush_logs()`, not a call to `sync()`: a sync that hangs on a disk then has a time limit like everything else (R1), and the tests never flush the real disks.
- They start through glibc's `pidfd_spawn()`, `posix_spawn()` that returns a file descriptor for the new process (a pidfd) instead of its number. egpuctl waits for the process and signals it through that descriptor, which can never reach another process that got the number later. Never through a shell, never by a PATH search; the `hardening` test checks that egpuctl imports nothing else that starts programs (S4).
- Every program starts the same way, whatever egpuctl was started with: exactly the arguments it's given; the environment `PATH=/usr/bin` and `LC_ALL=C`, nothing else (PATH for the scripts: update-grub runs grub-mkconfig, which runs many more); the folder `/`; stdin `/dev/null`; no signal blocked or ignored (egpuctl itself ignores SIGPIPE, R2); no other file open; and a session of its own, so it has no terminal, and egpuctl can stop it together with whatever it starts.
- Output, as v4 redirected it: discarded (`>/dev/null 2>&1`), stdout alone (`$(cmd 2>/dev/null)`), or stdout and stderr in the order written (`$(cmd 2>&1)`). egpuctl keeps up to 64 KiB (the driver's list of clocks is 18 KB on the laptop; every result is static), as bash's `$(...)` gives it: NUL bytes dropped, trailing line breaks removed. More is read to the end and dropped, and the result says it was cut (C2). A program gets at most 8 arguments, 1 KiB in all.
- Every run has a time limit in seconds, set by the caller (R1). At the limit, the program's process group gets SIGTERM, and SIGCONT so that a stopped program can act on it; 2 s later SIGKILL. A program still there 2 s after that is waiting in the kernel, where no signal reaches it, as modprobe does when a driver hangs while loading: egpuctl stops waiting for it, leaves it running and goes on. When a program ends, whatever it left running in its group is killed, so nothing runs on without a limit and egpuctl never waits for it.
- `program_run()` reports as a warning a program that couldn't start, ran past its limit and was stopped, or couldn't be stopped: "modprobe did not finish within 60 s and could not be stopped: it is waiting in the kernel, so it was left running". How a program ended by itself, its exit code or a signal, is for the caller to judge. It never stops egpuctl, so `output_fail()` can use it.
- It sets SIGCHLD back to its default first: had whoever started egpuctl ignored it, the kernel would reap each program at once, and egpuctl couldn't learn how it ended.
- In a session of its own, a program doesn't get Ctrl+C from the terminal: Ctrl+C stops egpuctl, and the program it was waiting for runs on without it, to its own end. v4's Ctrl+C reached both. Outside a hold, Ctrl+C ends egpuctl at once, as in v4. R3 holds it during the lock, the journal's sync before the retrain included, and while the driver loads, through step 4's checks, so a modprobe it would have left loading on its own is always followed by them; step 5, the clocks, isn't held. It holds it during `clock`'s nvidia-smi calls too, from the first change on, and during the unlock, from its sync (under "link --lock", "link --unlock" and "clock").
- The journal's sync is `journalctl --sync` (10 s) then `sync` (60 s). The other calls each have their own limit: in the lock, `udevadm settle` 15 s before the checks and 35 s after the driver's load, `modprobe` 60 s, `nvidia-smi` 60 s; in `status` and the lock, `modprobe --show-depends` 10 s; in `clock`, `nvidia-smi` 60 s.
- `program_show_output()` shows each line a program printed as a message, where v4 let the program print to the terminal: status's and clock's nvidia-smi, prepare's and restore's update-grub, restore's systemctl and udevadm. `program_would_run()` gives a plan's "Would run modprobe --ignore-install nvidia …", for the lock's plan, restore's and clock's. A last line that was cut says so (C2).

**The run lock (H7)**, as `runlock.c` takes it:

- `link --lock`, `link --unlock`, `clock --lock`, `clock --unlock`, `system --prepare` and `system --restore` take it right after v4's `preflight()`, root and lockdown, before anything else, udevadm settle included. `status` and the plans change nothing and take none, so they run alongside.
- It is an exclusive `flock()` on `/run/egpuctl/lock`, without waiting (`LOCK_NB`): one held already gives "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished." (`busy`), with nothing read or changed. It holds until egpuctl exits, however it exits, so it is never left behind, and no program egpuctl starts inherits it (`O_CLOEXEC`, and program.c closes the rest), not even one left running in the kernel.
- `/run/egpuctl` holds the lock, the lock record and the clock record. egpuctl makes it if it isn't there, and every time makes it root's and 0755 (`fchown()`, `fchmod()`), whatever the umask or whoever made it, so the tray can read the records and only root can write in it. The lock file is root's and 0600. A link in the place of either is never followed (S6): "/run/egpuctl: Not a directory", then "Could not take the run lock /run/egpuctl/lock" (`file-write-failed`), as for any file egpuctl can't write.

**Files in /etc and /boot**, as `files.c` handles them (S6):

- They are read for what they hold, as v4 read them: a link at the end of a path is followed, as v4's `[[ -f ]]`, grep and sed follow one, and only a regular file counts. A file read whole holds at most 64 KiB, of any bytes. Only root can write any of them (S2).
- A file is written whole: a temporary file next to the old one, `NAME.egpuctl-XXXXXX`, made by `mkostemp()`, which never follows a link; its data; its owner, group and permissions set (`fchown()`, `fchmod()`), never left to the umask; for a backup, the old file's times (`futimens()`); synced; renamed over the old name, which replaces a link there instead of following it; then the folder synced. A failure removes the temporary file and leaves the old file as it was. A crash leaves the old file, at worst with the temporary file beside it, a name that modprobe and grub-mkconfig pass over.
- A file egpuctl makes, the block file or the softdep file, is root's and readable by all (0644); an edited file keeps the old one's owner, group and permissions.
- A file is removed with `unlink()`, which removes a link itself.

**Output format**, as v4's: a step is a blank line and `== Title`; a message is `  text`; a warning is `  [!] text` on stderr; a failure is a blank line and `[X] text` on stderr. In the journal the same texts read `== Title`, `text`, `WARN: text` (warning level) and `FAIL: text` (error level). Messages that name a command name egpuctl's, so v4's `install` becomes `system --prepare` and its `run 4 none` `link --lock 4`.

How `output.c` does it:

- A numbered step prints as `== 1/5 Title`, as v4's titles did; a step without a number as `== Title`.
- The journal gets tag `egpuctl`, facility user, with the PID. Steps and messages go at notice, which was logger's default for v4.
- stdout is line-buffered and SIGPIPE is ignored, so a run finishes even when its reader is gone (R2). Write errors on stdout and stderr are ignored on purpose, since the journal keeps the record.
- A message is formatted into a 2048-byte buffer. A longer one is cut and ends with " [message cut]", so a cut is never silent (C2).
- A failure prints, logs, syncs the journal as v4's `flush_logs()` does, `journalctl --sync` then `sync`, and exits with 1.
- Once the result is out, the result line or the failure on the terminal, any later message goes to the journal only, so the result line stays the last line. A warning from the journal's sync after a failure lands there.
- v4's closing texts, which it printed with `cat` outside its log (prepare's and restore's "== Done. …", and the lock's "Ready"), go through `output_closing()`: on the terminal, after a blank line, before the result; never in the journal, and nothing with `--json`.
