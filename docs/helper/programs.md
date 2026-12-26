# Running other programs

How `program.c` runs the programs egpuctl needs (S4, R1).

## Which programs

- Only the programs in one table, each by its absolute path in `/usr/bin` (on Manjaro `/bin`, `/sbin` and `/usr/sbin` lead there): `journalctl`, `sync`, `modprobe`, `udevadm`, `nvidia-smi`, `systemctl`, `update-grub` and `grub-mkconfig`.
- The first argument is the program's name, as a shell passes it: `/usr/bin/modprobe` is a link to kmod, which acts by that name.
- `program_installed()` tells whether one is there: a regular file egpuctl may execute. One it can't execute counts as missing, so egpuctl never tries to start a program that can't run: it gives `TXT_LOCK_SMI_MISSING`, for example, or runs grub-mkconfig in place of update-grub.
- `sync` is a program here, not a call to `sync()`: a sync that hangs on a disk then has a time limit like everything else (R1), and the tests never flush the real disks.
- The journal's sync is `journalctl --sync` (10 s) then `sync` (60 s); each command's other programs have their limits in its file under `docs/commands/`.

## How one starts

- Through glibc's `pidfd_spawn()`, `posix_spawn()` that returns a file descriptor for the new process (a pidfd) instead of its number: egpuctl waits for the process and signals it through that descriptor, which can never reach another process that got the number later.
- Never through a shell, never by a PATH search; the `hardening` test checks that egpuctl imports nothing else that starts programs (S4).
- Every program starts the same way, whatever egpuctl was started with: exactly the arguments it's given; the environment `PATH=/usr/bin` and `LC_ALL=C`, nothing else (PATH for the scripts: update-grub runs grub-mkconfig, which runs many more); the folder `/`; stdin `/dev/null`; no signal blocked or ignored (egpuctl itself ignores SIGPIPE, R2); no other file open; and a session of its own, so it has no terminal, and egpuctl can stop it together with whatever it starts.
- A program gets at most 8 arguments, 1 KiB in all.
- SIGCHLD is set back to its default first: had whoever started egpuctl ignored it, the kernel would reap each program at once, and egpuctl couldn't learn how it ended.

## Its output

- As the caller asks: discarded, stdout alone, or stdout and stderr in the order written.
- egpuctl keeps up to 64 KiB, as bash's `$(...)` gives it: NUL bytes dropped, trailing line breaks removed; the longest it needs, the driver's list of clocks, is 18 KB on the user's computer.
- More is read to the end and dropped, and the result says it was cut (C2).
- `program_show_output()` shows each line a program printed as a message, so it reaches the journal and the JSON too: status's and clock's nvidia-smi, prepare's and restore's update-grub; a last line that was cut says so (C2).
- `program_would_run()` gives a plan's `TXT_PROGRAM_WOULD_RUN`, for the lock's plan, restore's and clock's.

## Its time limit

- Every run has a time limit in seconds, set by the caller (R1).
- At the limit, the program's process group gets SIGTERM, and SIGCONT so that a stopped program can act on it; 2 s later SIGKILL.
- A program still there 2 s after that is waiting in the kernel, where no signal reaches it, as modprobe does when a driver hangs while loading: egpuctl stops waiting for it, leaves it running and goes on.
- When a program ends, whatever it left running in its group is killed, so nothing runs on without a limit and egpuctl never waits for it.
- `program_run()` warns of a program that couldn't start, `TXT_PROGRAM_NOT_STARTED`, ran past its limit and was stopped, `TXT_PROGRAM_TIMED_OUT`, or couldn't be stopped, `TXT_PROGRAM_ABANDONED`.
- How a program ended by itself, its exit code or a signal, is for the caller to judge; `program_run()` never stops egpuctl, so `output_fail()` can use it.

## Ctrl+C

- In a session of its own, a program doesn't get Ctrl+C from the terminal: Ctrl+C stops egpuctl, and the program it was waiting for runs on without it, to its own end.
- Outside a hold, Ctrl+C ends egpuctl at once; the holds (R3) are in `docs/commands/lock-signals.md`, `docs/commands/unlock.md` and `docs/commands/clock.md`.
