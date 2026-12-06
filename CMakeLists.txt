cmake_minimum_required(VERSION 3.25)

project(egpuctl
    VERSION 1.0.0
    DESCRIPTION "Locks the eGPU's PCIe link speed before the NVIDIA driver loads"
    LANGUAGES C)   # CXX joins when the tray arrives

# Exactly C23 (-std=c23), not GCC's default gnu23.
set(CMAKE_C_STANDARD 23)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

# compile_commands.json, for clangd (see .clangd) and the analyzers.
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Where "cmake --install" puts things, below CMAKE_INSTALL_PREFIX: /usr for the package
# (packaging/PKGBUILD), so bin and share/doc/egpuctl.
include(GNUInstallDirs)

# Off by default, so a newer compiler can't break the package build (C1). The dev presets
# turn it on.
option(EGPUCTL_WERROR "Treat compiler warnings as errors" OFF)

# GCC's analyzer and clang-tidy (with the checks in .clang-tidy) on every source, for the
# analyze preset. Both are slow, so the other builds leave them out.
option(EGPUCTL_ANALYZE "Run GCC's analyzer and clang-tidy while building" OFF)
# The analyzer with room to follow the paths through each function: at its own limits it gave up
# early in 8 of egpuctl's 18 sources, and with these it doesn't (step 15).
set(EGPUCTL_ANALYZER_FLAGS -fanalyzer --param=analyzer-bb-explosion-factor=50
    --param=analyzer-max-enodes-per-program-point=32)
if(EGPUCTL_ANALYZE)
    find_program(CLANG_TIDY clang-tidy REQUIRED)
    # clang-tidy gets GCC's command line, minus the analyzer's flags, which clang doesn't know.
    list(TRANSFORM EGPUCTL_ANALYZER_FLAGS PREPEND "--removed-arg=" OUTPUT_VARIABLE removed)
    # And clang's checks of the Doxygen comments, which .clang-tidy turns into findings.
    set(documentation --extra-arg=-Wdocumentation --extra-arg=-Wdocumentation-pedantic --extra-arg=-Wdocumentation-unknown-command)
    set(CMAKE_C_CLANG_TIDY "${CLANG_TIDY}" ${removed} ${documentation})
endif()

# The fuzz targets with libFuzzer, for the fuzz preset, which builds with clang (tests/fuzz).
# Without it they are built with a main() that replays them, and the test "fuzz" runs them.
option(EGPUCTL_FUZZ "Build the fuzz targets with libFuzzer (clang only)" OFF)

# The program version is PROJECT_VERSION plus this suffix; the suffix is empty for a release.
set(EGPUCTL_VERSION_SUFFIX "-dev")
# The version of the interface between egpuctl and the tray: command line, JSON lines and
# state file. The tray refuses to run a helper with another number.
set(EGPUCTL_INTERFACE_VERSION 1)

# PIE (S7). Set before any target is created, so every executable is linked with -pie.
include(CheckPIESupported)
check_pie_supported(OUTPUT_VARIABLE pie_error)
if(NOT CMAKE_C_LINK_PIE_SUPPORTED)
    message(FATAL_ERROR "The linker can't link PIE executables, which S7 requires: ${pie_error}")
endif()
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Warnings and hardening for every program; each one links this target PRIVATE.
add_library(egpuctl_build_flags INTERFACE)
target_compile_options(egpuctl_build_flags INTERFACE
    -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wformat=2 -Wvla
    -Wmissing-prototypes -Wimplicit-fallthrough -Wundef -Wcast-qual -Wwrite-strings
    -fstack-protector-strong             # S7: stack protection
    $<$<BOOL:${EGPUCTL_WERROR}>:-Werror>
)
if(EGPUCTL_ANALYZE)
    target_compile_options(egpuctl_build_flags INTERFACE ${EGPUCTL_ANALYZER_FLAGS})
endif()
target_link_options(egpuctl_build_flags INTERFACE
    -Wl,-z,relro,-z,now                  # S7: full RELRO
    -Wl,-z,noexecstack                   # S7: non-executable stack
)

add_subdirectory(egpuctl)

# The documents the package ships, in /usr/share/doc/egpuctl. The license goes where Arch keeps
# licenses, which the PKGBUILD does; the tests and reference/ are never installed.
install(FILES README.md CHANGELOG.md DESTINATION ${CMAKE_INSTALL_DOCDIR})

enable_testing()
add_subdirectory(tests)
