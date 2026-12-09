# Feature parity with v4

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

egpuctl keeps everything v4 does, except the boot service and what existed only for it. The rows marked Changed are the deliberate differences the comparison harness allowed until step 26; since then the harness's expected files hold them.

| v4 feature | In egpuctl | Notes |
| --- | --- | --- |
| `run GEN none`: checks, five steps, messages, waits | Kept | As `link --lock GEN`. Same register writes and order |
| `run GEN low` and `run GEN p0`: the graphics clocks limited and the power limit at its minimum, or the clocks pinned high | Dropped | At the user's request; `clock --lock low` locks the lowest clocks from the driver's own list instead, without a power limit, and `clock --unlock` puts them back |
| The commands `run`, `prepare`, `uninstall` (or `undo`) and `install`, and `--dry-run` | Changed | `link --lock`, `system --prepare` and `system --restore`, and `--plan` with the action it plans; the old names, `install` among them, are unknown commands: the overview on stderr, exit 1 |
| Journal sync before loading the driver and at the end | Changed | Also right before the retrain, after the Link Control 2 writes (R4) |
| Outside programs: no time limit, the script's environment, the terminal's session | Changed | Each has a time limit: then SIGTERM, then SIGKILL, and one stuck in the kernel is left running and reported (R1). A fixed environment and a session of its own (S4) |
| Ctrl+C stops a run anywhere | Changed | Held during the lock, from the first Link Control 2 write to the end of step 3, with SIGTERM, SIGHUP and SIGQUIT; then it stops the run there, before the driver loads: `interrupted` (R3). Held while the driver loads too, to the end of step 4; then it stops the run there, before the clocks. Also held from the first change to the end of `clock` and `link --unlock`, which then finish and warn |
| — | New | The plans (`--plan`), `--json`, the state file, `busy`, `version`; `clock`, its plans and the clock record; `link --unlock`, its plan and the unlock's record |
| — | New | The target checked again before each step's writes and before the retrain: the GPU's sysfs inode, its vendor ID, the port above it and its type (H1): `gpu-changed`. Also before step 4's writes, once the driver is loaded: the lock is lost then, `gpu-lost-after-load`; a GPU that doesn't answer gets v4's message there, before the writes v4 made first |
| `load_mod`: a module loaded when `/sys/module/NAME` is there, however long modprobe took | Changed | Also only when modprobe ended within its limit, 60 s (R1); one stopped at its limit, or left running in the kernel, hasn't loaded |
| `set_clocks`: nvidia-smi's numbers in bash, of any length, a clock with a leading zero read as octal | Changed | The lock reads no number: its step 5 only runs `-pm 1`. `clock` reads the driver's list as decimal clocks from 1 to 999999999, leading zeros allowed |
| `wr` through setpci, which ignored a write the kernel refused | Changed | A write that fails gives a warning, "...: the write failed"; ASPM and L1 substates go on, and the lock and the retrain stop, as after v4's failed `wr` |
| `echo on > power/control`, through a link at its end; a write that fails gives bash's own error, "…: line 360: …/power/control: Is a directory", then v4's warning | Changed | Only into a regular file that is there, never through a link; a failure gives v4's warning alone |
| `status` | Kept | The boot-service lines become the lock record: v4's "Automatic setup" step, and its last line, which started the service |
| `status`: nvidia-smi whenever the driver is loaded | Changed | Only when the GPU answers and Link Control 2 of the port and the GPU holds a lock (autonomous speed changes off on both); otherwise a warning says why. Waking a GPU whose link isn't locked can reset the laptop |
| `status`: nvidia-smi's table printed as it came, outside the journal; `status` exited with nvidia-smi's exit code | Changed | Each line it prints is a message: indented, in the journal and in the JSON. `status` exits with 0 once it has shown the state |
| `status` and `run`: the boot blacklist and the block file found anywhere in their files, however long | Changed | In `status` and the lock, read whole up to 64 KiB (C2), enough for any kernel command line; a longer file holds no block |
| `prepare`, with a GRUB rebuild only when needed and a backup of the GRUB file | Kept | As `system --prepare` |
| `status` and `run`: the block for apps in place when its file has the line (`modconf_active`), though modprobe skips it for a module with a softdep | New | `status` and the lock ask `modprobe --show-depends` too whether a load would get past it: `status` says the block works, or warns, as the lock does in its checks; with the driver loaded, the lock has a fourth explanation |
| `prepare` and `uninstall`: the block file and the kernel parameters | Changed | Also the softdep file, `/etc/modprobe.d/egpuctl-softdep.conf`, which makes modprobe run the block's install lines; restore says nothing where it isn't |
| `prepare` and `uninstall`: files written in place (`printf >`, `cat >`, `cp -a`), a link in the way followed, except by `sed -i` | Changed | Every file written whole (S6): a temporary file, synced, then renamed; a link in the way replaced, never followed. A folder where the backup goes stops prepare ("Could not back up …"); v4's `cp` put the backup inside it |
| `prepare`: `mkdir -p /etc/modprobe.d` | Changed | No folder is made: it comes with kmod, which modprobe needs anyway. Without it, "Could not write …" |
| `prepare`: the GRUB file read however long, and checked after sed ("…; the original is at …") | Changed | Read whole up to 64 KiB (C2), or "Could not read …: it is longer than 64 KiB" (`file-read-failed`) before anything changes. The edit is made in memory and written whole, so it can't come out without the parameters; v4's check after it, and its message, are gone |
| `update-grub` or `grub-mkconfig` printing to the terminal as it goes, outside the journal; `daemon-reload`'s stdout the same | Changed | Each line is a message, in the journal and the JSON, once the program has finished; "Updating the GRUB menu with …" says first what takes the time |
| A tool's own error on stderr (bash, `cp`, `sed`) before v4's failure message | Changed | A warning with the reason in the C library's words, then v4's message, both in the journal |
| `prepare`'s closing text, ending "To have that happen automatically instead: … install" | Changed | Without that line, gone with `install` |
| `uninstall` / `undo` | Changed | As `system --restore`, with `--json` and a plan. Removes the blocks, the kernel parameters and leftovers of v3 and v4; pacman removes the program. v4's copy in `/usr/local/sbin` stays, and restore says so in its first step; v4 deleted it as its last step |
| `install [GEN]`: blocks, copy to /usr/local, boot service, udev rule | Dropped | An unknown command: the overview on stderr, exit 1. Blocks: `system --prepare`. Program: the package |
| Output for systemd (`<4>` and `<3>` prefixes) | Dropped | Only the boot service used it |
| `help`, `-h`, `--help` | Changed | Adds `COMMAND help`; no command exits with 0, and an unknown one prints the help to stderr (v4: stdout, exit 1); texts in texts.h |
| `EGPU_GPU`, `EGPU_FORCE` | Changed | Now `--gpu ADDRESS` and `--force`; "Several NVIDIA GPUs found" names `--gpu` |
| An NVIDIA GPU whose address doesn't fit v4's pattern (a PCI domain above ffff) | Changed | Not counted. v4 counted it, then stopped at it with "GPU address '…' not found" |
| `EGPU_GPU` with a malformed address: "GPU address '…' not found", after the root and lockdown checks | Changed | Stops at the grammar, before any action: "--gpu needs a full PCI address, such as 0000:03:00.0". v4's message stays for a valid address that isn't on the bus |
| Extra arguments after a command: ignored (`run 4 none extra` ran the lock) | Changed | Rejected before any action (S3) |
| A wrong GEN: the usage on stdout, then `[X]` on stderr | Changed | The command's help on stderr, then `[X]`; with `--json` only the result line |
| `EGPU_SYSFS` and the other test variables | Dropped | No build has test hooks; the tests mount their fakes over the real paths (S5) |
| Check that setpci exists | Dropped | libpci is linked in |
| L1 substates through `ECAP_L1PM+04.l`, the read-only L1 PM Substates Capabilities register: shown as on when supported, and a write that changed nothing | Changed | L1 PM Substates Control 1, `ECAP_L1PM+08.l`: status shows whether they are enabled, and the lock turns the enable bits off. No device on this laptop's eGPU path has the capability, so nothing changes here |
| A register that reads all ones, or one in a capability where none can be (in the header, or past the end of its part): shown as a value, such as "unknown (15) x63" | Changed | Unreadable (H3), with v4's words for a register it couldn't read |
| `wr`, setpci's masked write, on a register that reads all ones: written back with the change, the other bits all ones | Changed | Not written (H3). A warning says why; then, as after v4's `wr` failed, ASPM and L1 substates go on and the lock stops with v4's message, in the dry run too |
| `wr`'s warning when setpci failed: "setpci -s DEV REG=VALUE:MASK failed: " and setpci's own error, such as "setpci: 0000:03:00.1: Instance #0 of Capability 0010 not found - there are no capabilities with that id." for a function that doesn't answer | Changed | egpuctl's own words for why the register isn't written: "Cannot write DEV REG=VALUE:MASK: it doesn't answer", "...: it doesn't have that register" or "...: the write failed" (H3) |
| `command -v` for nvidia-smi, update-grub and grub-mkconfig, which also reports a file v4 can't execute, when it finds no other: v4 then runs it and fails | Changed | Only a regular file egpuctl may execute is installed (`program_installed()`); otherwise "nvidia-smi not found; clocks untouched", or grub-mkconfig in place of update-grub |
| Kernel lockdown check, CLx and supergfxd warnings, "driver already loaded" explanations | Kept | |
| Journal tag `egpu-linklock`, in the reset hints after a run and in the search that "The NVIDIA driver is already loaded" asks for | Changed | Now `egpuctl`, like the program; the hint's "(how far this script got)" reads "(how far egpuctl got)" |
| Program name egpu-linklock | Changed | Now egpuctl; the tray is egpuctl-tray |
| Commands named inside messages ("run '… install'") | Changed | egpuctl's own commands: `install` becomes `system --prepare` and `run 4 none` `link --lock 4` |
| Messages written inside the script's code | Changed | Every text in texts.h (C6) |
