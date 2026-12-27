# The status test

`tests/check_status.py`, CTest's `status`: `egpuctl status` on fake systems, on the terminal and with `--json`; stdout, stderr, journal and programs called compared byte for byte, the result line's data too.
223 checks, about 4.5 s, its cases side by side (`docs/testing/parallel.md`), most of it the fake modprobe's Python starting.

## Its cases

- Not root, lockdown.
- The reference ready to lock, locked without a lock record and by egpuctl, the driver loaded without the lock, a GPU that reads as all ones and a port whose link is down, no box.
- The lock record in every state, and 14 records it can't read.
- supergfxd enabled or running, another service, no systemctl.
- The boot blacklist, and ten forms of the block file.
- What nvidia-smi prints: a failure, two GPUs, values it can't read, stderr between its lines, a short line, nothing, not installed.
- The run lock held by another egpuctl, which status doesn't take; and R2.

## The block's check

In every case where the block file has its line, and in its own cases:

- The driver 620's two softdeps, together and each alone; the softdep file; a softdep in a file read first with both of prepare's files in place; an install line read first that loads nvidia.
- The block file with only nvidia's line (nvidia_modeset counts as loaded), and with Windows line breaks (an install line it can't judge).
- modprobe not installed, failing, ended by a signal, printing nothing, a line kmod doesn't print with a control code in it, more than egpuctl reads, and a warning on stderr, which isn't read.
- The boot of Nov 28, the driver loaded past the block (`docs/hardware/program-readings.md`).

## The other records

- The clock record: `low` and `none` that apply, one that failed, one whose GPU came back with a new sysfs inode, one with a member it doesn't know, one with control codes in its text, 14 records it can't read and a link to a good one, each with the member `clock` of the JSON.
- The unlock's record: the reference unlocked, the GPU come back since, locked since without a record, the driver loaded since (no nvidia-smi), the GPU gone; eight more records it can't read, wrong in their `action` or in what comes with it; and a lock's record with `"action":"lock"`.
