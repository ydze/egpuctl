# Repository and build

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

One CMake project builds both programs; the user's folder names, `egpuctl/` and `egpuctl-tray/`, replace the original design's `helper/` and `tray/`.

**Layout**

```
~/Projects/egpuctl/        the repository
  CLAUDE.md                points Claude Code at docs/DESIGN.md
  CMakeLists.txt  CMakePresets.json  .clangd  .clang-tidy  .editorconfig  .gitignore
  README.md  LICENSE  CHANGELOG.md
  docs/                    this brief: DESIGN.md, the core, and the parts it lists (plan.md,
                           build.md, helper.md, commands.md, interface.md, requirements.md,
                           testing.md, laptop.md, parity.md, decisions.md, tray.md)
  egpuctl/                 the C23 helper
    CMakeLists.txt
    src/main.c             checks the arguments, then runs one command
    src/args.c, args.h     the command table and the argument grammar (S3)
    src/output.c, output.h v4's messages, the journal, the JSON lines, the result codes
    src/json.c, json.h     one JSON line, built in a fixed buffer, and the lock record read back
    src/kmsg.c, kmsg.h     the kernel log, /dev/kmsg as dmesg reads it: when the driver loaded
    src/sysfs.c, sysfs.h   small files from /sys and /proc, read safely; power/control written
    src/egpu.c, egpu.h     finding the eGPU: the GPU, its functions and its PCI path
    src/pcie.c, pcie.h     PCI registers read and written through libpci, and v4's words for them
    src/pcie_regs.h        the register offsets and field masks, by their PCIe names (C4)
    src/program.c, program.h  other programs: absolute paths, a fixed environment, time limits
    src/host.c, host.h     v4's checks of the laptop: preflight, the driver autoload blocks,
                           the driver, supergfxd
    src/files.c, files.h   files in /etc and /boot: read whole, searched, written whole (S6)
    src/grub.c, grub.h     the kernel parameters in /etc/default/grub, and the GRUB menu
    src/blocks.c, blocks.h system --prepare and --restore: the driver autoload blocks
    src/link.c, link.h     the eGPU's link as v4 shows and checks it: show_state(), check_alive()
    src/record.c, record.h the lock record, /run/egpuctl/state.json, and the clock record,
                           /run/egpuctl/clocks.json: read, and written
    src/runlock.c, runlock.h  the run lock (H7), /run/egpuctl/lock
    src/nvidia.c, nvidia.h what nvidia-smi prints: status's query, and the driver's list of
                           clocks
    src/status.c, status.h the status command
    src/run.c, run.h       link --lock, v4's run: its checks, its five steps, the lock record
                           of how it ended, and the dry run's plan of each write; link
                           --unlock and its plan
    src/clock.c, clock.h   clock --lock and clock --unlock: the clocks through nvidia-smi,
                           from the driver's list, and the clock record
    src/signals.c, signals.h  Ctrl+C and the termination signals held (R3), for the lock,
                           clock and the unlock
    src/exit_codes.h       the exit codes
    src/texts.h            every text egpuctl shows
  egpuctl-tray/            the C++23 tray
    src/
  tests/                   CTest: unit tests, checks of the program, the comparison harness
    unit/                  the unit tests in C, and small driver programs for the checks
    fuzz/                  the fuzz targets (fuzz_*.c, fuzz.h): one per parser or two, and
                           the register reader; replay.c, their main() without libFuzzer;
                           seeds.py, their seeds from the fake laptop; fake_device.py,
                           fuzz_pcie's fake system
    check_*.py             the checks of the program, such as check_status.py, and
                           check_harness.py, v4 and egpuctl compared; check_fuzz.py runs the
                           fuzz targets, replayed or with libFuzzer; check_package.py the
                           package file, which tools/package.sh runs
    fakesystem/            the fake system the tests run on: run.sh, fakesys.py, listener.py,
                           program.sh (every fake program), stuck.py (one stuck in the kernel),
                           hardware.py (the hardware simulator), v4tools.py (setpci, logger
                           and dmesg for v4), group.py (a process group of its own), kmod.py
                           (the fake modprobe's --show-depends), supported-clocks.csv (the
                           laptop's list of clocks); a fake /sys, /proc/cmdline, /run,
                           /dev/kmsg, /etc, /usr/local, /boot
  tools/check.sh           every check a step must pass
  tools/check_docs.py      the documentation comments, against Code conventions
  tools/fuzz.sh            every fuzz target with libFuzzer, for minutes
  tools/package.sh         the package built from master and checked, in build/package
  packaging/               PKGBUILD; egpuctl-tray.desktop and egpuctl-tray.notifyrc come
                           with the tray
  reference/               v4, its content never changed: never built or installed; executable,
                           so the user can run it from there
```

The helper builds to `build/<preset>/egpuctl/egpuctl`. During development the user runs it as `sudo ./build/dev/egpuctl/egpuctl link --lock 4` from the project folder, the way they ran v4.

**The top CMakeLists.txt**

- `cmake_minimum_required(VERSION 3.25)`, then `project(egpuctl VERSION 1.0.0 DESCRIPTION "Locks the eGPU's PCIe link speed before the NVIDIA driver loads" LANGUAGES C)`, on one line, from which the PKGBUILD reads the version. CXX joins when the tray arrives.
- Exactly C23: `CMAKE_C_STANDARD 23`, `CMAKE_C_STANDARD_REQUIRED ON`, `CMAKE_C_EXTENSIONS OFF`, so strict ISO C23, not GCC 16's default gnu23. CMake 4.4 writes the flag as `-std=c2x`, GCC's older name for `-std=c23`. It's the same mode (`__STDC_VERSION__ 202311L` with `__STRICT_ANSI__`), and the build keeps CMake's spelling rather than overriding CMake's internal flag variable. The tray gets C++23 the same way. `CMAKE_EXPORT_COMPILE_COMMANDS ON` writes compile_commands.json.
- `option(EGPUCTL_WERROR "Treat compiler warnings as errors" OFF)`, off by default for package builds (C1).
- An INTERFACE library, `egpuctl_build_flags`, carries the flags; each program links it PRIVATE. Its compile options: `-Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wformat=2 -Wvla -Wmissing-prototypes -Wimplicit-fallthrough -Wundef -Wcast-qual -Wwrite-strings -fstack-protector-strong`, plus `$<$<BOOL:${EGPUCTL_WERROR}>:-Werror>`.
- Its link options: `-Wl,-z,relro,-z,now` and `-Wl,-z,noexecstack`. PIE comes from `include(CheckPIESupported)`, `check_pie_supported()` and `CMAKE_POSITION_INDEPENDENT_CODE ON`, set before the targets are created. If the linker can't make PIE executables, configuring stops. Together they meet S7. Check the result with `readelf -d` (BIND_NOW, `FLAGS_1: NOW PIE`) and `file` ("pie executable"); the `hardening` test does.
- `set(EGPUCTL_VERSION_SUFFIX "-dev")`, empty for a release, and `set(EGPUCTL_INTERFACE_VERSION 1)`.
- `option(EGPUCTL_ANALYZE … OFF)`, for the analyze preset: `-fanalyzer` in the flags target, and clang-tidy on every source through `CMAKE_C_CLANG_TIDY`, given GCC's command line minus `-fanalyzer`. The analyzer has room to follow each function's paths, `--param=analyzer-bb-explosion-factor=50 --param=analyzer-max-enodes-per-program-point=32` (`EGPUCTL_ANALYZER_FLAGS`, which clang-tidy's command line leaves out too): at its own limits it gave up early in 8 of the 18 sources egpuctl had when the limits were set, with these in none. It costs about 20 s more, mostly in two long unit tests.
- `option(EGPUCTL_FUZZ … OFF)`, for the fuzz preset: the fuzz targets linked with libFuzzer (`-fsanitize=fuzzer`) instead of `tests/fuzz/replay.c`, and no test `fuzz`.
- `enable_testing()` and `add_subdirectory(tests)`.
- `include(GNUInstallDirs)` and the install rules, for `cmake --install` with the prefix `/usr`: README.md and CHANGELOG.md to `share/doc/egpuctl` (`CMAKE_INSTALL_DOCDIR`); the program's rule is in egpuctl/CMakeLists.txt. The PKGBUILD installs the license. Nothing else has a rule, so the tests and `reference/` are never installed.
- When the C++ tray links the same flags target, wrap the C-only flags, such as `-Wmissing-prototypes`, in `$<$<COMPILE_LANGUAGE:C>:…>`.

**egpuctl/CMakeLists.txt:** everything but `main.c` is a static library, `egpuctl_core`, so the tests link the same code the program runs. It holds the sources and headers, `src/texts.h` included, links `egpuctl_build_flags` PRIVATE, and has the PUBLIC compile definitions `_GNU_SOURCE`, `EGPUCTL_VERSION="${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}"` and `EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}`. Then `add_executable(egpuctl src/main.c)`, linked with `egpuctl_core` and `egpuctl_build_flags`. libpci comes through pkg-config (`pkg_check_modules(LIBPCI REQUIRED IMPORTED_TARGET libpci)`), linked PRIVATE to `egpuctl_core` because only `pcie.c` includes its header; CMake still passes it on to the programs, as it does a static library's libraries. `install(TARGETS egpuctl ...)` puts the program in `bin`, its mode spelled out as 0755, which is CMake's default too (S1).

**CMakePresets.json** (version 10, for its `$comment` fields: CMake 3.31 or newer; the package build doesn't use it):

| Preset | Settings |
| --- | --- |
| `base` (hidden) | Generator Ninja; `binaryDir` = `${sourceDir}/build/${presetName}` |
| `dev` | Inherits base; `CMAKE_BUILD_TYPE` Debug, `EGPUCTL_WERROR` ON |
| `sanitize` | Inherits dev; `CMAKE_C_FLAGS` = `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined` |
| `analyze` | Inherits dev; `EGPUCTL_ANALYZE` ON: GCC's analyzer and clang-tidy, and any finding stops the build |
| `release` | Inherits base; `CMAKE_BUILD_TYPE` Release |
| `fuzz` | Inherits base; `CMAKE_C_COMPILER` clang, `CMAKE_BUILD_TYPE` RelWithDebInfo, `EGPUCTL_WERROR` and `EGPUCTL_FUZZ` ON, `CMAKE_C_FLAGS` = `-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`, `CMAKE_EXE_LINKER_FLAGS` = `-fsanitize=address,undefined`. It builds everything, so it is also clang's view of every source, warnings as errors |

- **Build presets** have the same names, so it's `cmake --preset dev` and then `cmake --build --preset dev`.
- **Test presets** dev, sanitize and release run CTest, as in `ctest --preset dev`; sanitize also sets `ASAN_OPTIONS` and `UBSAN_OPTIONS`.
- **Workflow presets** run configure, build and test in one command, as in `cmake --workflow --preset dev`; the analyze and fuzz workflows only build. `./tools/fuzz.sh` runs the fuzz workflow, then the fuzz targets.
- **Release builds** through makepkg also take makepkg's flags, which carry Manjaro's own hardening.
- **GCC's analyzer and clang-tidy** run in the analyze preset. `.clang-tidy` has the bug-finding checks (bugprone, cert, clang-analyzer, misc, performance, portability), minus three that don't fit this code, with the reasons in the file; `clang-analyzer-*` takes in the taint checkers too. Also `android-cloexec-*`: every file egpuctl opens must say `O_CLOEXEC`, so none reaches a program it starts (S4). `tests/.clang-tidy` lets the tests ignore printf's result, open files as they please (program_driver leaves one open across exec on purpose), and leaves `clang-analyzer-security.ArrayBound` to egpuctl's own code: once `memcpy()` has filled a buffer the size of a fuzz input, the analyzer no longer knows where its NUL is, and AddressSanitizer checks those reads instead. clangd shows the same checks in the editor. clazy comes with the tray.
- **Left out:** clang-tidy's `concurrency-*`, which would only flag calls such as `exit()` and `strerror()`, safe in a program with one thread.

**.clangd** points the editor at `build/dev`: `CompileFlags:` with `CompilationDatabase: build/dev`. VS Code's clangd extension reads it.

**texts.h** (C6, S2)

- Every text is a `#define` string literal, so `-Wformat` checks each placeholder against the values printed with it. The texts are compiled in, never read from a file at run time: a program running as root takes no instructions from files (S2).
- Names: `TXT_HELP…` for help texts, `TXT_…` for the rest, grouped by command. An include guard, `EGPUCTL_TEXTS_H`.
- No text ends with a line break; the code that prints it adds one. A text over several lines ends each line with `\n`, and each line of the `#define` with `\`.
- Command, action and option names the program matches (`link`, `--lock`, …) aren't texts; they stay in the code.
- Nor is what a file holds that v4 compares byte for byte: the block file's text (`HOST_BLOCK_TEXT` in `host.h`) and the kernel parameters (`GRUB_PARAMS` in `grub.h`) stay with the code that writes them; so does the softdep file's (`HOST_SOFTDEP_TEXT`).
- `TXT_VERSION` is `"egpuctl %s (interface %d)"`. The general help reads:

```
egpuctl - keeps the NVIDIA eGPU stable on this AMD laptop by locking its PCIe link
speed before the NVIDIA driver loads.

  sudo egpuctl link --lock GEN        lock the link, then load the driver
  sudo egpuctl link --unlock          unlock the link while no driver is loaded
  sudo egpuctl link --plan lock GEN   show what --lock would do, change nothing
  sudo egpuctl clock --lock CLOCKS    lock the GPU and memory clocks at CLOCKS
  sudo egpuctl clock --unlock         put the clocks back to driver defaults
  sudo egpuctl status                 show the blocks, the link and the lock
  sudo egpuctl system --prepare       block automatic loading of the driver
  sudo egpuctl system --restore       remove the blocks (the resets come back!)
  sudo egpuctl system --plan prepare  show what --prepare would change
  sudo egpuctl system --plan restore  show what --restore would change
  egpuctl help                        show this
  egpuctl COMMAND help                show what COMMAND does, and its options
  egpuctl version                     show the program and interface version
```

**Code conventions**

- Headers declare, `.c` files define; anything used in one file only is `static`. That includes a file-scope constant, written `static constexpr`. C23 already gives a `constexpr` internal linkage, but clang-tidy's misc-use-internal-linkage asks for `static`, and the check is worth keeping.
- Register offsets and masks are named constants in one header, with their PCIe names (C4).
- Every function that can fail is `[[nodiscard]]` and returns a result (C3). No VLAs, no recursion, fixed-size buffers, truncation is an error (C2).
- No test hooks: the program has no test code, reads no environment variable and puts no fake root in front of its paths. The tests mount their fakes over the real paths instead (Testing and verification), so the build the user runs is the build that's tested (S2, S5).
- Writes to stdout and stderr ignore their result on purpose, cast to `(void)`: the journal keeps the record, and a run must finish without its reader (R2).
- Code, comments and texts are plain ASCII. A line of code is never wrapped, however long it runs, and one wrapped before is joined again. A struct's initializer names its fields, one per line, with a comma after the last, as `BLOCK_FILE` in `blocks.c` does; so does a compound literal, and so does each row of a table of structs. A list of plain values, such as a program's arguments, stays on one line, and a table of such lists keeps one list per line. A text of several lines starts on the line after its name, a macro's after `#define NAME \` and a constant's after `NAME[] =`, with one line of the text per line. Comments wrap at 100 columns, help texts at 80.

**Documentation comments** are Doxygen's, and the user reads them to review the code. `sysfs.h` and `sysfs.c` are the model. `tools/check_docs.py` checks that the rules below are kept, as part of `./tools/check.sh`, and clang checks the comments' Doxygen in the analyze build (`-Wdocumentation`, through clang-tidy); clangd shows the same warnings in the editor.

- Every source file starts with a `/** */` block: `@file` with its name; a `@brief` of a sentence or two; `@details`, one paragraph that says what the code in the file does, why it is needed and when it is used; `@see` its header or source, if it has one; `@author Claude Code (Anthropic)`; `@par Reviewer` and Yuriy Dzera on the line after it.
- Every function has a `/** */` block above it: a short `@brief` of what it does; `@details`, one paragraph on what it does, why it is needed and when it is used (the situation, not the callers); `@param[in]`, `@param[out]` or `@param[in,out]` for each parameter; `@return`, or one `@retval` per outcome, unless it returns nothing; then `@pre`, `@warning` (for what it changes on the system), `@note` and `@see` where they help. A public function's block is in its header, above the declaration, and only there; a `static` function's is in its `.c` file.
- Every type, constant, macro and file-scope variable has a `/** @brief ... */` above it, with `@details` when it needs more; every field and enumerator a `/** ... */` line above it. A public variable's block is on its `extern` declaration in the header, as a public function's is. Items of one kind, such as the texts in `texts.h`, can share a Doxygen member group instead: a `/** @name TITLE */` block with a sentence or two on what they are, then `/** @{ */` before them and `/** @} */` after.
- A header documents the contract, what a caller must know: sizes, NUL termination, what an output holds after a failure, what changes on the system. How the code works goes in the `.c` file.
- A comment stands on its own line, above what it explains, never at the end of a line of code. Inside a function, comments are plain `//` and say why, not what. A comment names the requirement (C2) or the part of v4 it follows; history stays in git.
- The build's and the tools' settings files, the three `CMakeLists.txt`, `CMakePresets.json`, `.clang-tidy`, `tests/.clang-tidy`, `.clangd` and `.gitignore`, follow the same rules in their own comments: a first comment with a one-line summary, one paragraph on what the file does, why it is needed and when it is read, then `Author: Claude Code (Anthropic)` and `Reviewer: Yuriy Dzera` on lines of their own; then a comment above every command, setting or entry, at most 100 columns wide, and no command wrapped. A list of source files keeps one file per line. JSON has no comments, so `CMakePresets.json` gives each preset a `$comment` field, which needs presets version 10, so CMake 3.31; a `$comment` can't go among `cacheVariables` or `environment`, where it would be taken as a name. A list in `.clang-tidy` is a YAML list, one check per line, so each can have its comment.

**Dependencies:** pciutils (libpci), qt6-base, kstatusnotifieritem, knotifications, systemd-libs (libudev), nvidia-utils (nvidia-smi) and polkit (pkexec). All are already installed.

## Packaging

A PKGBUILD in `packaging/` makes both programs one pacman package, `egpuctl`. pacman then tracks every installed file, and `pacman -R egpuctl` removes them all. For now the package holds the helper alone; the tray's files, and its dependencies, join when the tray is done.

**The PKGBUILD** (`packaging/PKGBUILD`):

- Its source is the repository it is in, through git, at the last commit of `master`: `git+file://` with the folder `git rev-parse --show-toplevel` finds from where makepkg runs it. Only what is committed goes into the package.
- Its version comes from `pkgver()`: the program's own, `1.0.0` and the suffix `-dev` from CMakeLists.txt, without the dash a package version can't have, then the commit, as `1.0.0dev.r21.g1a2b3c4`. A later commit sorts higher, and all of them below the release, `1.0.0` (`vercmp`). `check_package.py` checks it against the version the program gives.
- `build()`: CMake with makepkg's flags alone, `CMAKE_BUILD_TYPE=None` as Arch builds CMake packages; egpuctl has no `assert()`, so None and Release differ only in Release's `-O3`. `EGPUCTL_WERROR` is off (C1). On this machine makepkg's flags are `-O2 -pipe -fno-plt -fexceptions -Wp,-D_FORTIFY_SOURCE=3 -Wformat -Werror=format-security -fstack-clash-protection -fcf-protection` with frame pointers, LTO (`-flto=auto`), and `-z relro -z now -z pack-relative-relocs` when linking; then makepkg strips the program.
- `check()`: every test, the comparison harness included, on that build, one at a time as the test presets run them (`ctest --no-tests=error --timeout 300`). A package that fails them isn't built.
- `package()`: `cmake --install` into the package, then the license to `/usr/share/licenses/egpuctl`, where Arch keeps a package's MIT license.
- Dependencies, the helper's alone: glibc and pciutils, which it links; coreutils, kmod, systemd, nvidia-utils and grub, whose programs it runs (sync, modprobe, journalctl, udevadm and systemctl, nvidia-smi, grub-mkconfig); and update-grub, Manjaro's own package, as an optional one, since prepare and restore fall back to grub-mkconfig. To build it: cmake, ninja and git; to check it: python, as the tests need python3, bash and unprivileged user namespaces. All are installed here. qt6-base, kstatusnotifieritem, knotifications, systemd-libs and polkit join with the tray.
- No install script, and no file in `/etc`: the block file stays prepare's (under Outside the package).

**tools/package.sh** builds the package and checks it. It installs nothing.

- It runs makepkg, without `-s`, `-r` or `-i` but with `--check`, on a copy of the PKGBUILD in `build/package`, emptied first. makepkg writes the version `pkgver()` gives into the PKGBUILD it runs, so the tracked one stays as it is. makepkg's clone of the repository, its work and the package stay there too, whatever makepkg.conf says (`BUILDDIR`, `PKGDEST`, `SRCDEST` and `PKGEXT=.pkg.tar.zst`).
- Then `tests/check_package.py` checks the package file, as pacman will install it (S1): every entry is root:root; `/usr/bin/egpuctl` is 0755, the documents 0644, the folders 0755, and nothing is setuid, setgid or writable by others; it holds exactly the files in the table below and makepkg's `.BUILDINFO`, `.MTREE` and `.PKGINFO`, no `.INSTALL`, so no test and nothing of `reference/`. `.PKGINFO` has the name, the architecture, the license, the dependencies as the PKGBUILD lists them and no `backup` entry. The package's version must start with the version the program in it gives, run on the fake system. Last, the hardening test runs on that program, which makepkg has stripped.
- It takes about 3.5 minutes, most of it the tests. It prints one line per check, as `tools/check.sh` does, with the logs in `build/logs/package.log` and `package-contents.log`, and says when the working tree has changes `master` hasn't, which aren't in the package. Its last line is the command the user runs to install the file it checked: `sudo pacman -U …/build/package/egpuctl-1.0.0dev.r21.g1a2b3c4-1-x86_64.pkg.tar.zst`.
- Not `makepkg -sri` in `packaging/`: it would leave the PKGBUILD's version changed in git and makepkg's files in `packaging/`, and install a package nobody had checked.

**Installed files**

| Path | Purpose |
| --- | --- |
| `/usr/bin/egpuctl` | The helper, owned by root, mode 0755 (S1) |
| `/usr/share/doc/egpuctl/` | README.md and CHANGELOG.md |
| `/usr/share/licenses/egpuctl/LICENSE` | The MIT license |
| `/usr/bin/egpuctl-tray` | The tray; it and the next three come with the tray |
| `/usr/share/applications/egpuctl-tray.desktop` | Its entry in the app menu |
| `/usr/share/knotifications6/egpuctl-tray.notifyrc` | Its notification events, so System Settings can configure them |
| `/usr/share/icons/hicolor/scalable/apps/egpuctl-tray.svg` | The app icon; the state icons are built into the program |

**Outside the package**

- `/run/egpuctl/`: the lock record, the clock record and the run lock, gone at every reboot.
- `/etc/modprobe.d/egpu-linklock.conf` and the GRUB line: made by `system --prepare` (already on the system), removed by `system --restore`. The file keeps v4's name, so both versions see the same block.
- `/etc/modprobe.d/egpuctl-softdep.conf`: made by `system --prepare`, removed by `system --restore`, as the block file, for the same reasons; on the laptop the user made it by hand on Nov 28, with prepare's text.
- The package doesn't carry the block file. Otherwise `pacman -R egpuctl` would remove the block that going back to v4 needs, and pacman would refuse to install over the file v4 wrote; prepare is needed anyway for the GRUB parameters, which no package can carry.
- `~/.config`: the tray's settings and, if the user turns it on, its autostart entry.

**Removing everything:** `sudo egpuctl system --restore` removes the driver blocks and kernel parameters (`system --plan restore` shows first what it would remove), then `sudo pacman -R egpuctl` removes the programs. Settings in `~/.config` stay until the user deletes them.
