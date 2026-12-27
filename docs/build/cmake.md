# The CMake files

The top `CMakeLists.txt`, what the whole build shares, and `egpuctl/CMakeLists.txt`, the helper's library and program; `tests/CMakeLists.txt` gives each test its command (`docs/testing/tests.md`).

## The top CMakeLists.txt

- `cmake_minimum_required(VERSION 3.25)`, then `project(egpuctl VERSION 1.0.0 DESCRIPTION "Locks the eGPU's PCIe link speed before loading the NVIDIA driver" LANGUAGES C)`, on one line, from which the PKGBUILD reads the version; CXX joins when the tray arrives.
- Exactly C23: `CMAKE_C_STANDARD 23`, `CMAKE_C_STANDARD_REQUIRED ON`, `CMAKE_C_EXTENSIONS OFF`, so strict ISO C23, not GCC 16's default gnu23; the tray gets C++23 the same way.
- CMake 4.4 writes the flag as `-std=c2x`, GCC's older name for `-std=c23`, the same mode (`__STDC_VERSION__ 202311L` with `__STRICT_ANSI__`); the build keeps CMake's spelling rather than override CMake's internal flag variable.
- `CMAKE_EXPORT_COMPILE_COMMANDS ON` writes compile_commands.json.
- `option(EGPUCTL_WERROR "Treat compiler warnings as errors" OFF)`, off by default for package builds (C1).
- `set(EGPUCTL_VERSION_SUFFIX "-dev")`, empty for a release, and `set(EGPUCTL_INTERFACE_VERSION 1)`.
- `enable_testing()` and `add_subdirectory(tests)`.

## The flags

- An INTERFACE library, `egpuctl_build_flags`, carries them; each program links it PRIVATE.
- Its compile options: `-Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wformat=2 -Wvla -Wmissing-prototypes -Wimplicit-fallthrough -Wundef -Wcast-qual -Wwrite-strings -fstack-protector-strong`, plus `$<$<BOOL:${EGPUCTL_WERROR}>:-Werror>`.
- Its link options: `-Wl,-z,relro,-z,now` and `-Wl,-z,noexecstack`.
- PIE comes from `include(CheckPIESupported)`, `check_pie_supported()` and `CMAKE_POSITION_INDEPENDENT_CODE ON`, set before the targets are created; if the linker can't make PIE executables, configuring stops.
- Together they meet S7: `readelf -d` shows BIND_NOW and `FLAGS_1: NOW PIE`, and `file` "pie executable", as the `hardening` test checks.
- When the C++ tray links the same flags target, the C-only flags, such as `-Wmissing-prototypes`, go in `$<$<COMPILE_LANGUAGE:C>:…>`.

## The analyzers and libFuzzer

- `option(EGPUCTL_ANALYZE … OFF)`, for the analyze preset: `-fanalyzer` in the flags target, and clang-tidy on every source through `CMAKE_C_CLANG_TIDY`, given GCC's command line minus `-fanalyzer`.
- The analyzer has room to follow each function's paths, `--param=analyzer-bb-explosion-factor=50 --param=analyzer-max-enodes-per-program-point=32` (`EGPUCTL_ANALYZER_FLAGS`, which clang-tidy's command line leaves out too).
- At its own limits it gives up early in 12 of egpuctl's 21 sources, and with these in 6 (`-Wanalyzer-too-complex` names them).
- Limits four times these would not end that: it still gives up in 4 of them, and three of the tests' sources then take over 50 s each.
- `tests/fuzz/fuzz_args.c` gets half the paths at each point, `--param=analyzer-max-enodes-per-program-point=16` (`EGPUCTL_ANALYZER_LESS_ROOM`): at 32 it would take 24 s, more than twice any other source's time, and at 16 it takes 4 s, while the analyzer gives up at the same 15 places at 8, 16 and 32.
- `option(EGPUCTL_FUZZ … OFF)`, for the fuzz preset: the fuzz targets linked with libFuzzer (`-fsanitize=fuzzer`) instead of `tests/fuzz/replay.c`, and no test `fuzz`.

## Installing

- `include(GNUInstallDirs)` and the install rules, for `cmake --install` with the prefix `/usr`: README.md to `share/doc/egpuctl` (`CMAKE_INSTALL_DOCDIR`), and the program's rule in `egpuctl/CMakeLists.txt`.
- The PKGBUILD installs the license; nothing else has a rule, so the tests are never installed.

## egpuctl/CMakeLists.txt

- Everything but `main.c` is a static library, `egpuctl_core`, so the tests link the same code the program runs.
- It holds the sources and headers, `src/texts.h` included, links `egpuctl_build_flags` PRIVATE, and has the PUBLIC compile definitions `_GNU_SOURCE`, `EGPUCTL_VERSION="${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}"` and `EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}`.
- Then `add_executable(egpuctl src/main.c)`, linked with `egpuctl_core` and `egpuctl_build_flags`.
- libpci comes through pkg-config (`pkg_check_modules(LIBPCI REQUIRED IMPORTED_TARGET libpci)`), linked PRIVATE to `egpuctl_core`, as `pcie.c` is the library's only source that includes its header; CMake still passes it on to the programs, as it does a static library's libraries.
- `install(TARGETS egpuctl ...)` puts the program in `bin`, its mode spelled out as 0755, which is CMake's default too (S1).
