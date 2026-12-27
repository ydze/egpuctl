# The run lock (H7)

How `runlock.c` keeps two commands that change something from running at once.

- `link --lock`, `link --unlock`, `clock --lock`, `clock --unlock`, `system --prepare` and `system --restore` take it right after the preflight (root and lockdown) and before anything else, udevadm settle included.
- `status` and the plans change nothing and take none, so they run alongside, and a plan leaves `/run` as it found it.
- It is an exclusive `flock()` on `/run/egpuctl/lock`, without waiting (`LOCK_NB`): one held already gives `TXT_RUNLOCK_BUSY` (`busy`), with nothing read after the preflight, and nothing changed.
- It holds until egpuctl exits, however it exits, so it is never left behind, and no program egpuctl starts inherits it (`O_CLOEXEC`, and `program.c` has every file but stdin, stdout and stderr closed in the program), not even one left running in the kernel.

## /run/egpuctl

- It holds the lock, the lock record and the clock record.
- egpuctl makes it if it isn't there, and every time makes it root's and 0755 (`fchown()`, `fchmod()`), whatever the umask or whoever made it, so the tray can read the records and only root can write in it.
- The lock file is root's and 0600.
- A link in the place of either is never followed (S6): the warning `TXT_FILES_ERROR`, such as "/run/egpuctl: Not a directory", then `TXT_RUNLOCK_FAILED` (`file-write-failed`), as for any file egpuctl can't write.
