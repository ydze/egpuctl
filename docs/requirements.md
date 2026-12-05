# Security and correctness requirements

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

Every requirement has an ID that code, tests and reviews point at. Most are checked by tests; the rest by review, the build, or on the user's machine.

| ID | Requirement | Checked by |
| --- | --- | --- |
| S1 | Installed as `/usr/bin/egpuctl`, owned by root and writable only by root | Package check |
| S2 | Its only inputs are its arguments and what the kernel reports in /sys and /proc: no environment variables, config files or user-writable files | Review, tests |
| S3 | Arguments must match a fixed grammar: the commands, their actions, GEN 1–4, CLOCKS `low` or `none` (since step 19), a PCI address, the listed options. Anything else exits before any action | Tests, fuzzing |
| S4 | Outside programs run by absolute path through posix_spawn, with a fixed minimal environment, never through a shell | Review, tests, harness |
| S5 | No build has test hooks: the tests mount their fakes over the real paths, and the program reads no environment variable (settled in step 5) | Test: no build imports getenv |
| S6 | Files are written whole (temporary file, sync, rename) with fixed permissions, and a symlink in the way is never followed | Tests |
| S7 | Built with stack protection, full RELRO, PIE and a non-executable stack | Build check |
| S8 | Does one job and exits: no daemon, no network, no channel besides stdout and the state files | Review |
| H1 | Before writing, it re-checks the target: the GPU's vendor ID, and that the port is the GPU's parent and a switch downstream port | Tests |
| H2 | Every register write changes only the bits in its mask, at v4's width: 16-bit Link Control and Link Control 2, 32-bit L1 PM Substates Control 1 | Harness |
| H3 | A register read of all ones means the device is gone: it stops writing and reports it | Tests |
| H4 | The order of steps and every wait match v4 | Harness, review |
| H5 | The driver loads only after the lock is verified; any earlier failure loads nothing | Tests |
| H6 | `link --plan lock GEN` (`run --dry-run` until step 18) reads what `link --lock` reads, changes nothing, and prints each planned write with device, register, old value and new value; since step 19 `clock --plan` reads what `clock` reads, changes nothing, and prints each nvidia-smi call it would make; since step 20 `link --plan unlock` the same for `link --unlock`'s two writes | Tests |
| H7 | One run at a time, through an exclusive lock in /run/egpuctl; a second call gets `busy` | Tests |
| R1 | Every wait and every outside program has a time limit. A program that can't be killed, because it is stuck in the driver, is abandoned and reported | Tests with a hanging program |
| R2 | It ignores SIGPIPE: if the tray disappears mid-run, the run finishes and still logs to the journal | Tests |
| R3 | Ctrl+C and termination signals are held from the first Link Control 2 write until the GPU is checked after the retrain, and while the driver loads until it is checked (since step 13); since step 20 from the first change to the end of `clock` and `link --unlock` | Tests |
| R4 | The journal is synced before the retrain, before loading the driver and at the end, so a reset still leaves a trace | Harness |
| R5 | Each message keeps v4's wording and goes to the terminal, the journal and, with `--json`, the JSON output | Harness |
| C1 | C23. Warnings are errors in test builds, but not in the PKGBUILD build, so a newer compiler can't break the install | Build |
| C2 | No variable-length arrays and no recursion. Every buffer has a fixed size, and a truncated string is an error | Review, analyzer |
| C3 | Every function that can fail returns a result the caller must use (`[[nodiscard]]`) | Compiler |
| C4 | Register offsets and masks are named constants in one header, each with its name from the PCIe specification | Review |
| C5 | Clean under GCC's analyzer, clang-tidy and the sanitizers in every test scenario; the text parsers survive fuzzing | Analyzers, fuzzing |
| C6 | Every text the program shows lives in texts.h, one named constant each; the code never spells out a message itself | Review; the compiler checks every placeholder |
| T1 | The tray refuses to run as root | Test |
| T2 | The tray starts the helper only through pkexec, by absolute path, with fixed arguments | Review |
| T3 | The tray writes only in the user's home folder: its settings and its autostart entry | Review |

R3 and the extra journal sync before the retrain in R4 are deliberate changes from v4; Feature parity lists them.

S6 and permissions (settled in step 10): "fixed permissions" means permissions egpuctl sets itself, never ones left to the umask or to whoever started it. A file egpuctl makes, the block file, is root's and 0644. A file it edits, the GRUB file, keeps its owner, group and permissions, as v4's `sed -i` left them, and the backup keeps them and the old file's times too, as v4's `cp -a`. The temporary file, which `mkostemp()` makes with 0600, gets them before the rename.

S2 and the libraries (found in step 7): egpuctl's own code reads no environment variable, but two of its libraries do. libpci's `pci_alloc()` reads `XDG_CACHE_HOME`, to name a cache egpuctl never uses (under "PCI registers"), and glibc's `syslog()` reads `TZ` for the time it writes into each message, as a run in the fake system showed (`TZ=UTC-14` moved it by 14 hours). Since step 15 `clearenv()` is the first thing `main()` does, so the environment is empty before any library looks at it; should it ever fail, which glibc's can't, egpuctl stops with "Could not clear the environment, so egpuctl stops here." The `hardening` test shows it: with `TZ=UTC-14`, the time in the journal is local time; without the call it moved by 12 hours.

S1 (step 16): pacman installs each file with the owner and mode the package gives it, so `check_package.py` checks them there: every entry root:root, `/usr/bin/egpuctl` 0755, nothing setuid, setgid or writable by others (under Packaging). On the laptop, once it is installed, `ls -l /usr/bin/egpuctl` and `pacman -Qkk egpuctl` show the same.

C5 and fuzzing (step 15): every parser and the register reader have a fuzz target in `tests/fuzz`, which checks each input's result against a naive version written another way (v4's own regular expressions through regex.h, where v4 used one) or by writing back what was read. The test `fuzz` replays them in every preset, the sanitize one included; `./tools/fuzz.sh` runs them with libFuzzer (under Testing and verification). Eleven deliberate faults, at least one per target, each made its target fail in the replay alone.

S1, S2, S7 and the release build (step 15): the `hardening` test runs on every build, the release one among them; since step 16 also on the package's own build, in its `check()`, and on the stripped program in the package (`check_package.py`). Since step 15 it also checks what a root program's libraries must be: no RPATH or RUNPATH, which could point the loader at a folder a user can write, no text relocations, and nothing but libc and libpci needed (and the sanitizers' runtimes in the sanitize build).

S2 and the files besides /sys and /proc (step 9): `status`, as v4's did, reads the block file in `/etc/modprobe.d` and, new, the lock record in `/run/egpuctl`. Only root can write either, and egpuctl checks them only for what they say about the system, never takes an instruction from them: a line that starts "install nvidia /bin/false", and a record read as strictly as under State file, whose text has its control codes replaced before it is shown.

S2 and the block's check (step 17): `status` and the lock read the softdep file, which only root can write, as prepare compares it, and what `modprobe --show-depends` prints, which kmod works out from root's configuration. egpuctl only judges each line, as under "status"; a line it shows in a warning has its control codes replaced and is cut after 40 characters (`args_show()`). The output is read through `program.c` as any program's, at most 64 KiB (8 KB until step 19), and a longer one can't be judged (C2).

S2 and the files prepare and restore change (step 10): as v4's did, they read `/etc/default/grub`, `/boot/grub/grub.cfg` and the block file, and look whether the boot service's files and v4's copy are there. Only root can write any of them. egpuctl edits or compares their bytes and takes no instruction from them: what a dry run shows of a GRUB line has every byte that isn't printable ASCII replaced. update-grub reads the GRUB file itself, as it always does.

S2 and the kernel log (step 11): the lock reads `/dev/kmsg`, what the kernel reports, as v4's dmesg did, and only looks in it for the driver's first message and its time. A record is a line `PRIORITY,SEQUENCE,MICROSECONDS,FLAGS;MESSAGE` (on some kernels more fields after the flags), followed by lines that start with a space, its dictionary. The real one gives one record per read(), with O_NONBLOCK an EAGAIN at its end, and an EPIPE when records were overwritten, after which reading goes on. `kmsg.c` reads it in 16 KiB pieces, enough for any record, and takes the log as a stream of lines, so the tests' fake, a regular file that a read may split anywhere, reads the same. A line longer than any record is passed over, only a character device or a regular file is read, and at most 4 million reads.

H3 and writes (step 11): every write starts by reading its register, as setpci's masked writes did, and a register that can't be read isn't written. v4's setpci wrote back whatever it had read, all ones too, with the change made. Since step 12 the run makes the writes, and a write the kernel refuses is reported too, which setpci never did.

H1 and the inode (step 12): H1 asks for the GPU's vendor ID, its parent and the port's type before writing. On this laptop the danger is a box that drops and comes back, which brings the same devices back at the same addresses, so those three would still match while the registers start out anew. So egpuctl also compares the inode of the GPU's sysfs folder with the one the checks found, as the lock record does. It checks before each step's writes and before the retrain (under "link --lock").

R3 and R4 (step 12): "held" means blocked, and the window runs from the first Link Control 2 write to the end of step 3, after the GPU's check and `show_state()`; a signal that came stops the run there with `interrupted`. The sync "before the retrain" is right before the Retrain Link write, inside that window.

R3 (step 13): the window goes on through step 4, the driver's load and its checks, which follow the end of step 3 at once. A signal that came during the lock still stops the run at the end of step 3, before the driver loads; one that came while it loaded stops the run at the end of step 4, once the driver is checked, before the clocks. Without that, Ctrl+C during modprobe would end egpuctl and leave the driver loading on its own, without v4's checks after the load: Link Control 2 or ASPM changed by the driver would stay changed.

H7 (step 13): the lock, prepare and restore (`run`, `prepare` and `undo` then) take the run lock, `status` and the dry runs don't: they change nothing, and a dry run must leave `/run` as it found it (under "The run lock"). H1 (step 13): checked again before step 4's writes, once the driver is loaded, where a GPU that changed means the lock is lost. R1 (step 13): a module whose modprobe ran past its limit, or was left running, hasn't loaded, whatever `/sys/module` holds, as its load didn't end as it should.

S2, H7, R4 and the clocks (step 19): `clock` reads what nvidia-smi prints, the driver's list of the clocks it supports, through `program.c` as any program's output, at most 64 KiB; every line must be two numbers, or the command stops before any change, and a line it shows has its control codes replaced and is cut after 40 characters. nvidia-smi's own lines show as status shows them. The clock record, which only root can write, is read as strictly as the lock record. `clock --lock` and `clock --unlock` take the run lock, their plans don't, as for the other commands (H7). The journal is synced before the first nvidia-smi call that changes a clock and at the end (R4).

R3, H1, H7 and R4 for the unlock, and R3 for the clocks (step 20): the unlock and `clock` both change two things that must change together, both clocks, or both ends of the link. So both hold Ctrl+C and the termination signals from right before their first change to the end, `signals.c` shared with the lock; one that came is a warning, and the command finishes as it would have, its record written and exit 0, since stopping halfway is the one way to break the rule (the user's choice, Dec 4). The lock still stops at the end of a step instead, as a run stopped after the lock with the driver not loaded is a state of its own. The unlock checks the target again after its sync, right before the writes (H1), takes the run lock, which its plan doesn't (H7), and syncs the journal before the writes and at the end (R4). Both ends or neither: where the GPU's write fails, the port gets its old value back.

H2, H4, R4 and R5 (step 14): the comparison harness checks them against v4 itself. Each write shows in its timeline as its register in setpci's notation, from the write's offset and width, so a write wider than v4's is another register (H2). Every message, program and write comes in v4's order, and after the retrain, a slow retrain, a link that keeps training and udev's settle, egpuctl waits at least as long as v4's sleeps make it, and not longer than v4 (H4). The journal's syncs come where v4's do, and one more right before the retrain (R4). Every message is v4's, in egpuctl's words where v4 named itself, on the terminal, in the journal and in the JSON lines (R5).
