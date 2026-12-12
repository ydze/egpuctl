# Open questions and settled decisions

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

One question is still open; ask the user when the step that needs the answer comes up.

- [ ] Later: should the tray offer "lock when the box is ready"? It would still ask for the password. Skipping the password needs a polkit rule (one more system file), and then memory safety in argument handling becomes a security matter (S3, C5).

**Settled**

| Decision | Settled on |
| --- | --- |
| Claude Code writes all the code; the user reviews and runs the hardware steps | Nov 21 |
| C23 with CMake's `-std=c2x`, the same mode as `-std=c23` | Nov 21 |
| The command line: options after the command, any order, each once; `COMMAND --help`; a grammar error shows the help, then `[X]` (under "The command line") | Nov 21 |
| `install` prints why it's gone and exits with 1 (until step 18; since then an unknown command, which exits with 1 too) | Nov 21 |
| The JSON line format and the result codes (under Interface) | Nov 21 |
| Write errors on stdout and stderr are ignored (R2); a message that's too long is cut and marked | Nov 21 |
| The `egpuctl_core` library, CTest, test and workflow presets, and the analyze preset | Nov 22 |
| No test hooks: the tests mount their fakes over the real paths, and the harness's simulator replaces a test register layer | Nov 22 |
| Every check runs as `./tools/check.sh`; builds and checks run as plain single commands | Nov 22 |
| How egpuctl finds the eGPU (under "Finding the eGPU") | Nov 22 |
| L1 substates through Control 1 (`ECAP_L1PM+08.l`), not the read-only Capabilities register (`+04.l`) | Nov 22 |
| How egpuctl reads PCI registers (under "PCI registers"), and the code `pci-error` | Nov 22 |
| `clearenv()` first thing in `main()`, in step 15, so no library reads the environment (S2) | Nov 22 |
| How egpuctl runs other programs (under "Running other programs"), `sync` among them | Nov 22 |
| Once the result is out, later messages go to the journal only | Nov 22 |
| The lock record's format (under State file), fixed in step 9 so `status` reads it; `run` writes it in step 13 | Nov 22 |
| `status` runs nvidia-smi only when the GPU answers and the link is locked | Nov 22 |
| How `status` works (under "status"), and its JSON (under Interface); it only reads, so it takes no run lock | Nov 22 |
| `undo` leaves the old script's copy in `/usr/local/sbin`, and says so (until step 28, which drops the note with the boot service's cleanup) | Nov 22 |
| How prepare and undo work (under "prepare and restore"), files written whole (under "Files in /etc and /boot"), and the code `file-read-failed` | Nov 22 |
| prepare writes the block text the laptop already had, byte for byte, so it finds that file in place (until step 31, which gives the file a name and a text of egpuctl's own) | Nov 22 |
| S6's fixed permissions: set by egpuctl, never by the umask; root's and 0644 for a new file, the old file's own for an edited one, and its times too for the backup (under the requirements) | Nov 22 |
| update-grub's lines become messages once it has finished, after a line that says it runs; a failure's reason comes first, as a warning before the failure | Nov 22 |
| prepare makes no folder in /etc (kmod has /etc/modprobe.d), and edits a GRUB file of up to 64 KiB (C2) | Nov 22 |
| How run's checks and its dry run work (under "link --lock"); without `--dry-run`, run stops after its checks with `not-written-yet` until steps 12 and 13 | Nov 22 |
| A dry run shows each write in setpci's notation, with what is there and what the write would leave, in sequence, and the programs the run would start | Nov 22 |
| A register that can't be read isn't written (H3): a warning, then ASPM and L1 substates go on and the lock stops | Nov 22 |
| When the driver loaded comes from `/dev/kmsg` (`kmsg.c`), which the tests fake as a regular file | Nov 22 |
| H1: the target checked again before each step's writes and before the retrain, the GPU's sysfs inode among the checks; the code `gpu-changed` | Nov 23 |
| R3: SIGINT, SIGTERM, SIGHUP and SIGQUIT held from the first Link Control 2 write to the end of step 3, then a held one stops the run there with `interrupted`; outside the lock, Ctrl+C ends egpuctl at once, and a program it waits for runs on to its own end | Nov 23 |
| R4: the journal synced right before the Retrain Link write, inside R3's window | Nov 23 |
| pcie.c writes only the three registers the lock needs, opening a config file read-write only for a write; a write libpci reports failed is a warning, and stops the lock | Nov 23 |
| run's writes are silent; the report lines and `show_state()` after them show what they did | Nov 23 |
| R3 holds the signals through step 4 too: one that came while the driver loaded stops the run once the driver is checked, before the clocks (`interrupted`); step 5 isn't held | Nov 24 |
| The lock record is written from step 1 on, success or failure, through `output_fail()`'s hook before the failure is printed; a run that stops in its checks leaves the record as it was; a record that can't be written is a warning | Nov 24 |
| The run lock (H7) is a `flock()` on `/run/egpuctl/lock`, taken after the preflight by run, prepare and undo, not by status or a dry run; `/run/egpuctl` root's and 0755 whatever the umask | Nov 24 |
| H1 is checked again before step 4's writes; a change found then means the lock is lost: `gpu-lost-after-load`, reboot | Nov 24 |
| A module is loaded when modprobe ended within its limit and its folder is in `/sys/module`; modprobe's output is one warning | Nov 24 |
| The code `not-written-yet` is gone, as every command is written | Nov 24 |
| The comparison harness's simulator is a FUSE server over `/sys/devices/pci0000:00` with the hardware's register rules, in the harness only; the other tests keep plain config files | Nov 25 |
| The harness runs egpuctl as with sudo: a clean environment, `LC_ALL=C` and `PATH=/usr/bin` | Nov 25 |
| The harness judges a run by its timeline, and allows no hazard | Nov 25 |
| The harness runs in the dev, sanitize and release presets, and in the package's `check()` | Nov 25 |
| The fuzz targets in `tests/fuzz`, each against a naive version or a round trip; replayed by the test `fuzz` in every preset, and run with libFuzzer in the fuzz preset by `./tools/fuzz.sh`, apart from `check.sh`, by a step that changes a parser | Nov 26 |
| `fuzz_pcie` writes only the fake device's config file: it runs on the fake system alone and refuses to start anywhere else | Nov 26 |
| run.c's number parser in nvidia.c, `nvidia_parse_number()`; a fraction rounded up past 999999999 refused, and `pcie_write()`'s written value kept to the register's width | Nov 26 |
| `clearenv()` first thing in `main()`; should it fail, a message and exit 1 | Nov 26 |
| GCC's analyzer with room for every function's paths; `android-cloexec-*` in clang-tidy, the tests excepted, and `clang-analyzer-security.ArrayBound` left to egpuctl's own code; clang's warnings on every source in the fuzz preset | Nov 26 |
| The release preset stays CMake's Release; the `hardening` test checks a root program's libraries on every build, and makepkg's own flags are tested with the package in step 16 | Nov 26 |
| The package doesn't carry the modprobe.d block: `prepare` keeps writing it, so `pacman -R egpuctl` leaves it in place (under Outside the package) | Nov 27 |
| `tools/package.sh` builds the package from master's last commit and checks it, installing nothing; the user installs the checked file with `sudo pacman -U` (planned before: `makepkg -sri`) | Nov 27 |
| The package's version from `pkgver()`: the program's without its dash, then the commit, `1.0.0dev.r21.g1a2b3c4`; built with makepkg's flags alone (`CMAKE_BUILD_TYPE=None`), and `check()` runs every test | Nov 27 |
| The first package depends on what the helper links and runs; the tray's dependencies join with the tray | Nov 27 |
| Claude Code drafts the README for the user's review (step 16) | Nov 27 |
| The softdep file, `/etc/modprobe.d/egpuctl-softdep.conf`: empty softdeps for the four modules, in a file whose name sorts before `modules.softdep`, with the text the user put there by hand; written by prepare, removed by undo; the block file unchanged | Nov 28 |
| The block's check in `status` and `run`: `modprobe --show-depends` for each of the four modules, no line loading one of them, every install line `/bin/false`; status says it works, run only warns; a fourth explanation when the driver is loaded | Nov 28 |
| No copy of nvidia-utils.conf in /etc without its softdep, and no warning when the packaged one changes, as first proposed: nvidia.ko's own softdep comes first, and the softdep file comes before both | Nov 28 |
| The refactoring's command line (under "The command line"), in three steps: 18 the new names with today's behaviour, 19 `clock`, 20 `link --unlock` | Dec 2 |
| `link --unlock` refuses while the driver is loaded, a reboot being the way back, and puts Link Control 2 back only while it isn't (step 20; since then also while the GPU is bound to any driver) | Dec 2 |
| Persistence mode stays in `link --lock`, so `link --lock 4` is the old `run 4 none`; `run`'s `low` and `p0` go | Dec 2 |
| `clock --lock low` sets the clocks only, the lowest memory clock and the lowest graphics clock the driver lists for it, without a power limit; `clock --unlock` resets both clocks; `clock --lock none` is `clock --unlock` (step 19) | Dec 2 |
| The lock's dry run is `link --plan lock GEN`, as prepare's and restore's are `system --plan prepare` and `--plan restore` | Dec 2 |
| The softdep file's text stays as it is, naming `prepare`, `undo` and `run`: prepare compares it byte for byte, and a new text would rewrite the file on the laptop (until step 31, which gives it a text that names the commands of today) | Dec 3 |
| The interface stays 1 through step 18's command line, as no tray uses it yet | Dec 3 |
| `install`, like the other old commands, is an unknown command; `help COMMAND` gives way to `COMMAND help` | Dec 3 |
| `nvidia_parse_number()` stays, with its tests and fuzz target, for step 19 (step 19 removed it) | Dec 3 |
| program.c keeps up to 64 KiB of a program's output, 8 KB before, as the driver's list of clocks is 18 KB | Dec 4 |
| The clock record, `/run/egpuctl/clocks.json`, is a file of its own; `status` shows it only where there is one, and in its JSON as `clock` | Dec 4 |
| `clock --plan lock CLOCKS` and `clock --plan unlock` read the driver's list and change nothing; they take no run lock | Dec 4 |
| `clock` gives nvidia-smi the GPU with `-i ADDRESS`, the GPU it found or `--gpu`'s | Dec 4 |
| `clock --lock low` locks the memory clock, then the graphics clock, both or neither: where either fails, both go back to the driver's defaults (`-rmc`, `-rgc`), then the command fails | Dec 4 |
| `clock --unlock` tries both resets, whatever came of the other, and fails if either failed | Dec 4 |
| nvidia-smi's lines show always, success too; `clock` judges its calls by the exit code alone | Dec 4 |
| `clock --lock` and `clock --unlock` take the run lock and sync the journal before the first change and at the end; Ctrl+C isn't held (held since step 20, below) | Dec 4 |
| `nvidia_parse_number()` is removed; the driver's list is read by `nvidia_lowest_clocks()` | Dec 4 |
| Six result codes for `clock`, `driver-not-loaded`, `no-nvidia-smi`, `gpu-not-answering`, `link-not-locked`, `clocks-unreadable` and `clocks-not-set`; the interface stays 1 | Dec 4 |
| `clock` holds Ctrl+C and the termination signals from its first change to its end, so both clocks or neither holds (the user's request after step 19) | Dec 4 |
| `link --unlock` writes the PCIe defaults under the lock's mask: each device's own Max Link Speed as its target, autonomous speed changes allowed; no record of the old values is needed | Dec 4 |
| `link --unlock` doesn't retrain the link, which keeps its speed until it next trains | Dec 4 |
| `link --unlock` records itself in the lock record, `"action":"unlock"`, which `status` shows, `unlocked` in its JSON; an unlock that fails leaves the record as it was | Dec 4 |
| A signal held by `clock` or `link --unlock` is a warning: the command finishes, records its result and exits as it would have | Dec 4 |
| `link --unlock` changes both ends or neither: where the GPU's write fails, the port gets its old value back | Dec 5 |
| `link --unlock` holds the signals from right before its sync to its end, and checks the target again after the sync (H1) | Dec 5 |
| `link --unlock` also refuses a GPU bound to any driver; it takes `--force` and `--gpu` as the lock does, without udevadm settle, the block's check or the lock's two training warnings | Dec 5 |
| A Max Link Speed that can't be read stops `link --unlock` before any change (`write-failed`) | Dec 5 |
| `link --unlock` has no result codes of its own, and reuses the lock's H1 texts | Dec 5 |
| The unlock's record has `"action":"unlock"`; `"lock"` is read but not written; the interface stays 1 | Dec 5 |
| `status` doesn't check the unlock's record; the link's lines show Link Control 2 | Dec 5 |
| The line that the link stays at its speed comes in the real unlock only, not in its plan | Dec 5 |
| The busy message names `link --unlock` | Dec 5 |
| `clock`'s hold starts right after its first sync, so Ctrl+C during the driver's list ends it at once; it covers `--unlock` and `none` too | Dec 5 |
| README.md and CHANGELOG.md brought up to date for step 20 | Dec 5 |
| `clock --lock` is to get more CLOCKS later; for now it stays `low` and `none`, and the tray keeps CLOCKS as a setting for Lock clocks | Dec 6 |
| The tray runs nvidia-smi only in Locked, as `status` runs it only on a locked link; it trusts the lock record, as it can't read Link Control 2 without root | Dec 6 |
| A record the tray can't read counts as no lock: shown as unreadable, no Locked state and no nvidia-smi | Dec 6 |
| The tray's Start, Lock clocks, Unlock clocks and Full status run one at a time; `busy` returns it to Ready, its state as it was | Dec 6 |
| The docs and the harness's expected files define egpuctl's behaviour and texts; the texts and the files prepare writes may change (steps 26 to 31 in plan.md) | Dec 8 |
| The harness compares each run with its expected file in `tests/expected/`; `--update` takes a change of texts alone, `--update-all` any change, and either writes only once every check passes | Dec 8 |
| `system --restore` drops the old boot service's cleanup: its step, the reloads of systemd and udev, and the note about `/usr/local/sbin` (step 28), as the laptop has neither | Dec 8 |
| Rollout's stage 3 passed, in the user's judgement: egpuctl works as intended | Dec 11 |
| The tray is locked: none of its steps starts until the user gives the go-ahead | Dec 11 |
| The user pushes to `origin` (github.com/ydze/egpuctl) themselves, from time to time; Claude Code pushes nothing | Dec 11 |
| The tests keep their own copy of every text they compare, `tests/texts.py`; a text changes there and in `texts.h` | Dec 11 |
| How a text looks (conventions.md, Texts): `• ` for a step's title and a closing text, the one character outside ASCII, written `\u2022` in the sources; `[!]`, `[X]`, `WARN:` and `FAIL:` stay; each line at column 1 or indented by two per level; a help option's description on the line below it | Dec 11 |
| The block file is `/etc/modprobe.d/egpuctl-block.conf`, beside `egpuctl-softdep.conf`; the two files stay apart, not one `egpuctl.conf` | Dec 12 |
| The texts of prepare's two files name `system --prepare`, `system --restore` and `link --lock`, each line within 80 columns | Dec 12 |
| The GRUB file's backup is `/etc/default/grub.egpuctl-backup` | Dec 12 |
| prepare compares each of its files with its text byte for byte, not as bash's `$(<)` read it; a file with a NUL byte or a line break more is written anew | Dec 12 |
| prepare says "Replaced …" ("Would replace …" in a plan) where it writes over a file with another text, and "Created …" where there was none | Dec 12 |
| No migration code: on the laptop the user runs step 31's `system --prepare`, then removes the old block file by hand, so a block is in place throughout | Dec 12 |
| check_docs.py refuses the old script's name anywhere in a source, texts too | Dec 12 |
| Folder names `egpuctl/` and `egpuctl-tray/` in the repository | Nov 14 |
| Program names egpuctl and egpuctl-tray | Oct 23 |
| Every text in texts.h, as `#define` literals the compiler checks, compiled in | Oct 23 |
| Start uses Gen 4 with clocks `none`, as the user runs it now | Oct 2026 |
| The box counts as settled after 20 s without a USB4 or PCI event, adjustable | Oct 2026 |
| Manual mode: no boot service, no lock at boot | Oct 18 |
| No NVML: its header comes with CUDA, not the driver; GPU numbers come from nvidia-smi | Oct 2026 |
| A root helper started by pkexec, not a daemon, D-Bus service or KAuth helper | Oct 2026 |
| KStatusNotifierItem and KNotification for the tray | Oct 2026 |
| One pacman package through a PKGBUILD | Oct 2026 |
