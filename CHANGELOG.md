# Changelog

## 1.0.0-dev, not released yet

The first version of egpuctl, a C23 program that replaces the bash script egpu-linklock v4. It
keeps v4's commands, checks, register writes, waits and messages; a comparison harness runs v4
itself next to egpuctl on a simulated laptop and allows only these differences.

New:

- `--dry-run` for `run` and `prepare`: every write and program planned, each register with its
  value now and after the write, and nothing changed.
- `--json` for `run`, `status`, `prepare` and `version`: one JSON object per line, for the tray.
- The lock record, `/run/egpuctl/state.json`: how the last run of this boot ended. `status`
  shows it, and whether the lock still applies.
- One run at a time: `run`, `prepare` and `undo` take a lock in `/run/egpuctl`, and a second one
  stops with "Another egpuctl run, prepare or undo is running".
- Before each step's writes and before the retrain, the GPU is checked again: the same device
  (its sysfs inode), NVIDIA's vendor ID and the same switch port above it.
- `help COMMAND`, `version`, and `--gpu ADDRESS` and `--force` in place of `EGPU_GPU` and
  `EGPU_FORCE`.
- `prepare` also writes `/etc/modprobe.d/egpuctl-softdep.conf`, and `undo` removes it. modprobe
  skips a module's `install` line when the module has a softdep, as the NVIDIA driver 620 has;
  this file's empty softdeps come first, so the block for apps works again.
- `status` and `run` check that the block works, with `modprobe --show-depends` for each of the
  four modules, where v4 only looked for the block file's line. `run` warns where it doesn't,
  and gives a fourth reason when the driver is loaded already.

Changed:

- Ctrl+C and the termination signals are held from the first Link Control 2 write until the
  driver is loaded and checked; one that came stops the run once the step it came in is checked.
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
- `undo` (also `uninstall`) keeps v4's copy in /usr/local/sbin, and says so.

Dropped:

- `install` and the boot service: the lock runs by hand once the box has settled. `install` says
  so and points to `prepare`.
- The `EGPU_*` environment variables: egpuctl reads no environment at all.
