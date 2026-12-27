# What egpuctl reads (S2)

What egpuctl reads besides its arguments and what the kernel reports in /sys and /proc, and why none of it can steer it (S2, `docs/requirements/security.md`).

## The environment

- egpuctl's own code reads no environment variable (S5), but two of its libraries do: libpci's `pci_alloc()` reads `XDG_CACHE_HOME` (`docs/helper/pcie.md`), and glibc's `syslog()` reads `TZ` for the time it writes into each message, as a run in the fake system showed (`TZ=UTC-14` moved it by 14 hours).
- So `clearenv()` is the first thing `main()` does, and the environment is empty before any library looks at it (the `hardening` test, `docs/testing/hardening.md`).
- Should it ever fail, which glibc's can't, egpuctl stops with `TXT_ENVIRONMENT_NOT_CLEARED`.

## Files root writes

Only root can write any of them; egpuctl reads them only for what they say about the system, and never takes an instruction from them.

- `status` and the lock read the block file in `/etc/modprobe.d` for a line that starts "install nvidia /bin/false".
- `status` reads the lock record and the clock record in `/run/egpuctl` strictly (`docs/interface/lock-record.md`), their text's control codes replaced before it is shown.
- Both judge each line `modprobe --show-depends` prints, which kmod works out from root's configuration; where modprobe gets past the block, they compare the block file and the softdep file with what prepare writes, to say what would fix it (`docs/commands/block-check.md`).
- prepare and restore read and edit `/etc/default/grub`; prepare also searches `/boot/grub/grub.cfg` for its parameters, and compares the block file and the softdep file with its own texts (`docs/commands/prepare.md`); update-grub reads the GRUB file itself, as it always does.

## The kernel log

The lock reads `/dev/kmsg`, what the kernel reports, and only looks in it for the driver's first message and its time (`docs/commands/lock.md`).

- A record is a line `PRIORITY,SEQUENCE,MICROSECONDS,FLAGS;MESSAGE`, on some kernels with more fields after the flags, followed by lines that start with a space, its dictionary.
- In the message, the kernel writes every byte that isn't printable, and a backslash too, as a backslash, an x and two hexadecimal digits.
- The real one gives one record per read(), with O_NONBLOCK an EAGAIN at its end, and an EPIPE when records were overwritten, after which reading goes on.
- `kmsg.c` reads it in 16 KiB pieces, enough for any record, and takes the log as a stream of lines, so the tests' fake, a regular file that a read may split anywhere, reads the same.
- A line longer than any record is passed over, only a character device or a regular file is read, and at most 4 million reads are made.

## Programs' output

- Every program's output is read through `program.c`, at most 64 KiB (`docs/helper/programs.md`).
- `clock` takes the driver's list of clocks from nvidia-smi only as lines of two numbers, or stops before any change (`docs/commands/clock.md`).
