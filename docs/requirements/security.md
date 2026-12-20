# Security requirements (S)

S1 to S8: what egpuctl, a root program, may take in, run and leave behind, and what checks each.

| ID | Requirement | Checked by |
| --- | --- | --- |
| S1 | Installed as `/usr/bin/egpuctl`, owned by root and writable only by root | Package check |
| S2 | Its only inputs are its arguments and what the kernel reports in /sys and /proc: no environment variables, config files or user-writable files | Review, tests |
| S3 | Arguments must match a fixed grammar: the commands, their actions, GEN 1–4, CLOCKS `low` or `none`, a PCI address, the listed options. Anything else exits before any action | Tests, fuzzing |
| S4 | Outside programs run by absolute path through `pidfd_spawn()`, glibc's posix_spawn with a pidfd, with a fixed minimal environment, never through a shell | Review, tests, harness |
| S5 | No build has test hooks: the tests mount their fakes over the real paths, and the program reads no environment variable | Test: no build imports getenv |
| S6 | Files are written whole (temporary file, sync, rename) with fixed permissions, and a symlink in the way is never followed | Tests |
| S7 | Built with stack protection, full RELRO, PIE and a non-executable stack | Build check |
| S8 | Does one job and exits: no daemon, no network, no channel besides stdout and the state files | Review |

## How they are met

- S1: pacman installs each file with the owner and mode the package gives it, so `check_package.py` checks them in the package (`docs/build.md`); on the user's computer, once it is installed, `ls -l /usr/bin/egpuctl` and `pacman -Qkk egpuctl` show the same.
- S2: what egpuctl reads besides its arguments, and why none of it steers it, is in `docs/requirements/inputs.md`.
- S6: "fixed permissions" means permissions egpuctl sets itself, never ones left to the umask or to whoever started it; which ones each file gets is in `docs/helper/files.md`.
- S1, S2 and S7: the `hardening` test runs on every build, the release one among them, on the package's own build, in its `check()`, and on the stripped program in the package (`check_package.py`).
- It also checks what a root program's libraries must be: no RPATH or RUNPATH, which could point the loader at a folder a user can write, no text relocations, and nothing but libc and libpci needed (and the sanitizers' runtimes in the sanitize build).
