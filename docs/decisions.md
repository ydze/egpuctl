# Open questions and settled decisions

One question is still open; ask the user when the step that needs the answer comes up.

- [ ] Later: should the tray offer "lock when the box is ready"? It would still ask for the password. Skipping the password needs a polkit rule (one more system file), and then memory safety in argument handling becomes a security matter (S3, C5).

**Settled**

| Decision | Settled on |
| --- | --- |
| C23 with CMake's `-std=c2x`, the same mode as `-std=c23` | Nov 21 |
| The `egpuctl_core` library, CTest, test and workflow presets, and the analyze preset | Nov 22 |
| No test hooks: the tests mount their fakes over the real paths, and the harness's simulator replaces a test register layer | Nov 22 |
| The comparison harness's simulator is a FUSE server over `/sys/devices/pci0000:00` with the hardware's register rules, in the harness only; the other tests keep plain config files | Nov 25 |
| The harness runs egpuctl as with sudo: a clean environment, `LC_ALL=C` and `PATH=/usr/bin` | Nov 25 |
| The harness judges a run by its timeline, and allows no hazard | Nov 25 |
| The harness runs in the dev, sanitize and release presets, and in the package's `check()` | Nov 25 |
| The fuzz targets in `tests/fuzz`, each against a naive version or a round trip; replayed by the test `fuzz` in every preset, and run with libFuzzer in the fuzz preset by `./tools/fuzz.sh`, apart from `check.sh`, by a step that changes a parser | Nov 26 |
| `fuzz_pcie` writes only the fake device's config file: it runs on the fake system alone and refuses to start anywhere else | Nov 26 |
| GCC's analyzer with room for every function's paths; `android-cloexec-*` in clang-tidy, the tests excepted, and `clang-analyzer-security.ArrayBound` left to egpuctl's own code; clang's warnings on every source in the fuzz preset | Nov 26 |
| The release preset stays CMake's Release; the `hardening` test checks a root program's libraries on every build, and makepkg's own flags are tested with the package in step 16 | Nov 26 |
| The package doesn't carry the modprobe.d block: `prepare` keeps writing it, so `pacman -R egpuctl` leaves it in place (`docs/build/installed.md`) | Nov 27 |
| `tools/package.sh` builds the package from master's last commit and checks it, installing nothing; the user installs the checked file with `sudo pacman -U` (planned before: `makepkg -sri`) | Nov 27 |
| The package's version from `pkgver()`: the program's without its dash, then the commit, `1.0.0dev.r21.g1a2b3c4`; built with makepkg's flags alone (`CMAKE_BUILD_TYPE=None`), and `check()` runs every test | Nov 27 |
| The first package depends on what the helper links and runs; the tray's dependencies join with the tray | Nov 27 |
| README.md and CHANGELOG.md brought up to date for step 20 | Dec 5 |
| The tray runs nvidia-smi only in Locked, as `status` runs it only on a locked link; it trusts the lock record, as it can't read Link Control 2 without root | Dec 6 |
| A record the tray can't read counts as no lock: shown as unreadable, no Locked state and no nvidia-smi | Dec 6 |
| The tray's Start, Lock clocks, Unlock clocks and Full status run one at a time; `busy` returns it to Ready, its state as it was | Dec 6 |
| The harness compares each run with its expected file in `tests/expected/`; `--update` takes a change of texts alone, `--update-all` any change, and either writes only once every check passes | Dec 8 |
| Rollout's stage 3 passed, in the user's judgement: egpuctl works as intended | Dec 11 |
| The tray is locked: none of its steps starts until the user gives the go-ahead | Dec 11 |
| The tests keep their own copy of every text they compare, `tests/texts.py`; a text changes there and in `texts.h` | Dec 11 |
| check_docs.py refuses the old script's name anywhere in a source, texts too | Dec 12 |
| Folder names `egpuctl/` and `egpuctl-tray/` in the repository | Nov 14 |
| Program names egpuctl and egpuctl-tray | Oct 23 |
| Start uses Gen 4 with clocks `none`, as the user runs it now | Oct 2026 |
| The box counts as settled after 20 s without a USB4 or PCI event, adjustable | Oct 2026 |
| KStatusNotifierItem and KNotification for the tray | Oct 2026 |
| One pacman package through a PKGBUILD | Oct 2026 |
