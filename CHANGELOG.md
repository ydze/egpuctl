# Changelog

## 1.0.0-dev, not released yet

The first version of egpuctl, a C23 program that replaces the bash script egpu-linklock v4. It
keeps v4's checks, register writes, waits and messages; a comparison harness runs v4 itself next
to egpuctl on a simulated laptop and allows only these differences.

New:

- A command line of its own: `link --lock GEN` locks the link and loads the driver, as v4's
  `run GEN none`; `system --prepare` and `system --restore` put the driver blocks in place and
  remove them, as v4's `prepare` and `uninstall`; `status`, `help`, `COMMAND help` and
  `version`. v4's command names are unknown commands, which print the overview and exit with 1.
- `clock --lock low` locks the GPU's memory clock and graphics clock at the lowest the driver
  lists (`nvidia-smi --query-supported-clocks`), and `clock --unlock`, or `clock --lock none`,
  puts both back to the driver's defaults. It locks both or neither: if either can't be locked,
  both go back to the driver's defaults. It runs only where the driver is loaded and the link
  locked, never touches the power limit, and records what it set in `/run/egpuctl/clocks.json`,
  which `status` shows.
- `link --unlock` puts Link Control 2 of the port and the GPU back at the PCIe defaults, each at
  its own top speed with autonomous speed changes allowed, both or neither, without retraining
  the link. It refuses while the driver is loaded or the GPU is bound to a driver, as the link
  could then change speed, which resets the laptop. It records the unlock in place of the lock,
  and `status` shows it.
- `--plan`: `link --plan lock GEN`, `link --plan unlock`, `system --plan prepare` and
  `system --plan restore` show every write and program planned, each register with its value
  now and after the write, and change nothing; `clock --plan lock CLOCKS` and
  `clock --plan unlock` show the nvidia-smi calls.
- `--json` for `link`, `clock`, `status`, `system` and `version`: one JSON object per line, for
  the tray.
- The lock record, `/run/egpuctl/state.json`: how the last lock of this boot ended, or that the
  link was unlocked. `status` shows it, and whether the lock still applies.
- One at a time: `link --lock`, `link --unlock`, `clock --lock`, `clock --unlock`,
  `system --prepare` and `system --restore` take a lock in `/run/egpuctl`, and a second one
  stops with "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system
  --prepare or system --restore is running".
- Before each step's writes and before the retrain, the GPU is checked again: the same device
  (its sysfs inode), NVIDIA's vendor ID and the same switch port above it.
- `--gpu ADDRESS` and `--force` in place of `EGPU_GPU` and `EGPU_FORCE`.
- `system --prepare` also writes `/etc/modprobe.d/egpuctl-softdep.conf`, and `system --restore`
  removes it. modprobe skips a module's `install` line when the module has a softdep, as the
  NVIDIA driver 620 has; this file's empty softdeps come first, so the block file's install
  lines work again.
- `status` and `link --lock` check that the block works, with `modprobe --show-depends` for each
  of the four modules, where v4 only looked for the block file's line. The lock warns where it
  doesn't, and when the driver is loaded already, says that it may have got past the block.

Changed:

- Ctrl+C and the termination signals are held from the first Link Control 2 write until the
  driver is loaded and checked; one that arrives then stops the run once the step it arrived in
  is checked. `clock` and `link --unlock` hold them from their first change to their end, so
  both clocks, or both ends of the link, change together; one that arrives then is only a
  warning.
- The journal is also synced right before the link retrains.
- Every program egpuctl runs has a time limit, a fixed environment and a session of its own. One
  stuck in the kernel is left running and reported.
- L1 PM Substates are read and turned off in their Control 1 register, where v4 read the
  Capabilities register.
- A register that reads all ones isn't written, and a write the kernel refuses is reported.
- `status` runs nvidia-smi only when the link is locked and the GPU answers.
- Files in /etc are written whole, a temporary file and then a rename, and a link in the way is
  replaced, never followed.
- Wrong arguments stop egpuctl before it does anything.
- `system --restore` keeps v4's copy in /usr/local/sbin, and says so.

Dropped:

- `install` and the boot service: the lock runs by hand once the box has settled.
- v4's clocks `low` and `p0`: the lock leaves the clocks at the driver's defaults, as v4's
  `none`, and `clock --lock low` sets the lowest the driver lists instead, without a power
  limit.
- The `EGPU_*` environment variables: egpuctl reads no environment at all.
