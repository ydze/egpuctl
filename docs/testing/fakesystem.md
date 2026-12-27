# The fake system

`tests/fakesystem/`: fake hosts, built in scratch folders and mounted over the real paths, so egpuctl reads and changes them as it would the real system.
Its fake programs are in `docs/testing/fake-programs.md`, and the hardware simulator the harness adds in `docs/testing/simulator.md`.

## What runs on it

- Every test that runs egpuctl, or a driver program of `tests/unit` with a part of it, runs it there, on an empty fake system by default, so no test reads the real /sys, /run, /dev/kmsg or /etc/modprobe.d, writes to the real journal or runs a real system program.
- A test can run a program as a user other than root inside it, with `unshare --map-user=1000 --map-group=1000` in front: a user namespace inside the test's, which keeps its mounts (for `TXT_PREFLIGHT_NOT_ROOT`).
- Its scratch folders follow `.claude/rules/tests.md`, in `$TMPDIR` for the Python checks and run.sh: the fake systems, run.sh's own folder for the journal's socket, the C tests' and the fuzz targets' folders.
- /tmp is a tmpfs on the user's computer, without `noexec`, so the fake programs run from it.

## run.sh

- `run.sh ROOT OUT COMMAND` runs COMMAND in its own user and mount namespace, with ROOT/sys mounted over /sys, ROOT/proc/cmdline over /proc/cmdline, ROOT/run over /run, ROOT/etc/modprobe.d over /etc/modprobe.d, ROOT/etc/default and ROOT/boot over theirs, ROOT/dev/kmsg over /dev/kmsg, and each fake program ROOT/usr/bin/NAME over /usr/bin/NAME.
- /dev/log leads to a test socket, whose messages land in OUT.
- On the user's computer /dev/log leads into /run, so /run goes first, and the fake /run has an empty file where the socket goes.
- The mounts leave one thing in the fake system: libmount's notes in ROOT/run/mount.
- It checks, by device and inode, that each fake is really in place, and otherwise refuses to run anything (exit 125); when it refuses, it stops what it had started.

## fakesys.py

- It builds the trees: PCI devices with their /sys/devices folders, the /sys/bus/pci/devices links and the driver links, modules and their parameters, lockdown, the kernel command line.
- `reference()` builds the reference, the user's computer as `docs/hardware/egpu-readings.md` has it.
- Each fake device has a `config` file, its configuration space: the header, and for a PCI Express device power management, MSI and PCI Express capabilities, then AER and, if it has one, L1 PM Substates.
- `Pcie` describes a device's link registers; the tests can patch any byte, cut the file short or remove it.
- `set_pcie()` changes a device's link registers, such as ASPM or L1 PM Substates, and makes its config file again, keeping its `Pcie` in `system.pcie`; `set_power_control()` changes or removes its power/control; `set_power_state()` sets a device's power_state.
- `register_at()` finds a register in a config file by following the capability lists, written from the specifications, so a test can tell what a write must leave there.

## What a fake system holds

- The block file in its /etc/modprobe.d, as prepare writes it, and the boot blacklist on its command line, without the softdep file, which `set_softdep_file()` puts there.
- The rest of what prepare and restore change, as on the user's computer: a Manjaro GRUB file with the parameters in line 6, in single quotes (`grub_file()`), and a menu built from it; no backup.
- `set_file()`, `set_link()` and `set_folder()` put anything at a real path, and `snapshot()` gives every file in the folders prepare and restore change, with its permissions.
- No records in its /run, unless a test writes them: the lock's or the unlock's with `set_record()`, built by `record()` or `unlock_record()`, and the clock record with `set_clock_record()`, built by `clock_record()`.
- A kernel log, ROOT/dev/kmsg: a regular file of /dev/kmsg's lines (`kernel_log()`), a few boot records, one with a dictionary, and with `reference(driver=True)` the driver's first message at 9.5 s after boot.
