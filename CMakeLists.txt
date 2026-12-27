# The top CMake file of egpuctl: the project, its C standard and options, and the flags every
# program is built with.
#
# It sets what the whole build shares: exactly C23; the options the presets turn on, for warnings
# as errors, the analyzers and libFuzzer; the program's version and the interface's; and the
# warning and hardening flags (S7), PIE for every target and the rest in egpuctl_build_flags,
# which every program links. Then it adds the helper, in egpuctl/, and the tests, in tests/. It is
# needed so that the program, its tests and the package are all built the same way. It is read by
# every configure: through a preset in CMakePresets.json during development, and without one by
# makepkg, when packaging/PKGBUILD builds the package.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera

# The CMake the build is written for, whose policies it follows. The presets ask for CMake 3.31
# (CMakePresets.json); the package build, which doesn't use them, needs only this.
cmake_minimum_required(VERSION 3.25)

# The project, its version and its language; C++ joins when the tray arrives. packaging/PKGBUILD
# reads the version from this line.
project(egpuctl VERSION 1.0.0 DESCRIPTION "Locks the eGPU's PCIe link speed before loading the NVIDIA driver" LANGUAGES C)

# The C standard: C23.
set(CMAKE_C_STANDARD 23)
# Required: configuring stops if the compiler lacks it, instead of falling back to an older one.
set(CMAKE_C_STANDARD_REQUIRED ON)
# Strict ISO C23, not GCC's default gnu23 with its extensions. CMake writes it as -std=c2x, GCC's
# older name for -std=c23.
set(CMAKE_C_EXTENSIONS OFF)

# compile_commands.json, for clangd (see .clangd) and the test hardening (tests/CMakeLists.txt).
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# The names of the folders "cmake --install" puts things in, bin and share/doc/egpuctl, below
# CMAKE_INSTALL_PREFIX, which is /usr for the package (packaging/PKGBUILD).
include(GNUInstallDirs)

# Warnings as errors. Off by default, so a newer compiler can't break the package build (C1); the
# dev, sanitize, analyze and fuzz presets turn it on.
option(EGPUCTL_WERROR "Treat compiler warnings as errors" OFF)

# GCC's analyzer and clang-tidy (with the checks in .clang-tidy) on every source, for the analyze
# preset. Both are slow, so the other builds leave them out.
option(EGPUCTL_ANALYZE "Run GCC's analyzer and clang-tidy while building" OFF)

# The analyzer, with more room than its own limits give it to follow the paths through each
# function, so that it gives up early in half as many of egpuctl's sources (docs/build/cmake.md).
set(EGPUCTL_ANALYZER_FLAGS -fanalyzer --param=analyzer-bb-explosion-factor=50 --param=analyzer-max-enodes-per-program-point=32)

# Half that room at each point of a function, for a source that would take the analyzer far longer
# than any other, and that it gives up on early either way (docs/build/cmake.md).
set(EGPUCTL_ANALYZER_LESS_ROOM --param=analyzer-max-enodes-per-program-point=16)

# With EGPUCTL_ANALYZE, clang-tidy runs on every C source before it is compiled, and a finding
# stops the build (WarningsAsErrors in .clang-tidy).
if(EGPUCTL_ANALYZE)
    # clang-tidy itself; configuring stops if it isn't installed.
    find_program(CLANG_TIDY clang-tidy REQUIRED)
    # Every flag of the analyzer a source can have.
    set(removed ${EGPUCTL_ANALYZER_FLAGS} ${EGPUCTL_ANALYZER_LESS_ROOM})
    # clang-tidy gets GCC's command line, minus those flags, which clang doesn't know.
    list(TRANSFORM removed PREPEND "--removed-arg=")
    # And clang's checks of the Doxygen comments, which .clang-tidy turns into findings.
    set(documentation --extra-arg=-Wdocumentation --extra-arg=-Wdocumentation-pedantic --extra-arg=-Wdocumentation-unknown-command)
    # The command CMake runs on each C source: clang-tidy with both.
    set(CMAKE_C_CLANG_TIDY "${CLANG_TIDY}" ${removed} ${documentation})
endif()

# The fuzz targets with libFuzzer, for the fuzz preset, which builds with clang (tests/fuzz).
# Without it they are built with a main() that replays them, and the test "fuzz" runs them.
option(EGPUCTL_FUZZ "Build the fuzz targets with libFuzzer (clang only)" OFF)

# The program version is PROJECT_VERSION plus this suffix; the suffix is empty for a release.
# packaging/PKGBUILD reads it from this line.
set(EGPUCTL_VERSION_SUFFIX "-dev")

# The version of the interface between egpuctl and the tray: the command line, the exit codes, the
# JSON lines and the records. The tray refuses to run a helper with another number.
set(EGPUCTL_INTERFACE_VERSION 1)

# CMake's check of whether the compiler and the linker can make PIE executables (S7).
include(CheckPIESupported)
# The check itself, with the linker's error, if any, in pie_error.
check_pie_supported(OUTPUT_VARIABLE pie_error)
# Without PIE, configuring stops: S7 requires it.
if(NOT CMAKE_C_LINK_PIE_SUPPORTED)
    message(FATAL_ERROR "The linker can't link PIE executables, which S7 requires: ${pie_error}")
endif()
# PIE for every executable. Set before any target is created, so each one is linked with -pie.
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Warnings, and all the hardening but PIE, for every program; each one links this target PRIVATE.
add_library(egpuctl_build_flags INTERFACE)
# The warnings.
target_compile_options(egpuctl_build_flags INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wformat=2 -Wvla -Wmissing-prototypes -Wimplicit-fallthrough -Wundef -Wcast-qual -Wwrite-strings)
# Stack protection (S7).
target_compile_options(egpuctl_build_flags INTERFACE -fstack-protector-strong)
# Warnings as errors, with EGPUCTL_WERROR.
target_compile_options(egpuctl_build_flags INTERFACE $<$<BOOL:${EGPUCTL_WERROR}>:-Werror>)
# GCC's analyzer, with EGPUCTL_ANALYZE.
if(EGPUCTL_ANALYZE)
    target_compile_options(egpuctl_build_flags INTERFACE ${EGPUCTL_ANALYZER_FLAGS})
endif()
# Full RELRO (S7): every symbol is resolved when the program starts, and the tables that hold their
# addresses are then made read-only.
target_link_options(egpuctl_build_flags INTERFACE -Wl,-z,relro,-z,now)
# A stack that can't be executed (S7).
target_link_options(egpuctl_build_flags INTERFACE -Wl,-z,noexecstack)

# The helper: its library and its program (egpuctl/CMakeLists.txt).
add_subdirectory(egpuctl)

# The README the package ships, in /usr/share/doc/egpuctl. The license goes where Arch keeps
# licenses, which the PKGBUILD does; the tests are never installed.
install(FILES README.md DESTINATION ${CMAKE_INSTALL_DOCDIR})

# CTest, which runs the tests the next folder adds.
enable_testing()
# The tests and the fuzz targets (tests/CMakeLists.txt).
add_subdirectory(tests)
