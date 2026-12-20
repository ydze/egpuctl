# Calling the helper

How the tray runs egpuctl, the exit codes it gets back, and what it reads without root.

- As root, through pkexec, it runs `pkexec /usr/bin/egpuctl link --lock GEN --json` and `clock --lock CLOCKS --json`, with GEN and CLOCKS from its settings, `clock --unlock --json`, and `status --json` for Full status (T2).
- As the user, without pkexec, it runs `/usr/bin/egpuctl version --json`, as `version` needs no root.
- `link --unlock`, `system` and the plans stay terminal commands.
- Only those fixed words and digits are passed.
- pkexec asks for the password in Plasma's own dialog, every time (polkit's default for pkexec).
- pkexec resets the environment and passes stdout and stderr through to the tray.
- A call that changes something while another egpuctl does is refused with `busy`, whether it comes from the tray or a terminal (`docs/helper/runlock.md`).

## Exit codes

| Code | Name in `exit_codes.h` | Meaning |
| --- | --- | --- |
| 0 | `EXIT_DONE` | Done |
| 1 | `EXIT_FAILED` | Failed; with `--json`, the result line says why |
| 126 | | From pkexec: the user closed the password dialog |
| 127 | | From pkexec: not authorized, or pkexec itself failed |

egpuctl never exits with 126 or 127, so the tray can tell them apart.

## Without root

- The sysfs files the tray reads without root tell whether the GPU is there, its current link speed and width, and whether the driver is loaded; the rest it watches is in `docs/architecture.md`.
- Reading the lock registers needs root, so the full `status` stays a terminal command, or Full status in the tray, behind the password.
