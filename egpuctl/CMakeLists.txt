# The CMake file of egpuctl, the C23 root helper: its library, its program and the program's
# install rule.
#
# It builds everything but main() into a static library, egpuctl_core, and the program from
# main.c and that library, so that the tests link the very code the program runs. It needs
# libpci, found through pkg-config, and takes the warning flags, and the hardening flags but PIE's,
# from egpuctl_build_flags, in the top CMakeLists.txt. It is read by every configure, which the top
# CMakeLists.txt passes on to this folder.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera

# pkg-config, which finds libpci.
find_package(PkgConfig REQUIRED)
# libpci, the library setpci uses, for the PCI registers (pcie.c), as the target
# PkgConfig::LIBPCI; configuring stops if it isn't installed.
pkg_check_modules(LIBPCI REQUIRED IMPORTED_TARGET libpci)

# Everything but main(), so the tests link the same code the program runs. The headers are listed
# too, as part of the library, one file per line.
add_library(egpuctl_core STATIC
    src/args.c
    src/args.h
    src/blocks.c
    src/blocks.h
    src/clock.c
    src/clock.h
    src/egpu.c
    src/egpu.h
    src/exit_codes.h
    src/files.c
    src/files.h
    src/grub.c
    src/grub.h
    src/host.c
    src/host.h
    src/json.c
    src/json.h
    src/kmsg.c
    src/kmsg.h
    src/link.c
    src/link.h
    src/lock.c
    src/lock.h
    src/nvidia.c
    src/nvidia.h
    src/output.c
    src/output.h
    src/pcie.c
    src/pcie.h
    src/pcie_regs.h
    src/program.c
    src/program.h
    src/record.c
    src/record.h
    src/runlock.c
    src/runlock.h
    src/signals.c
    src/signals.h
    src/status.c
    src/status.h
    src/sysfs.c
    src/sysfs.h
    src/texts.h
)
# Its headers' folder, for the library and for whatever links it: the program and the tests.
target_include_directories(egpuctl_core PUBLIC src)
# libpci and the build flags. PRIVATE: pcie.c is the library's only source that includes libpci's
# header. The programs still link libpci, as CMake passes a static library's own libraries on.
target_link_libraries(egpuctl_core PRIVATE PkgConfig::LIBPCI egpuctl_build_flags)

# The program's version as a C string literal, quotes included, such as "1.0.0-dev".
set(EGPUCTL_VERSION_STRING "\"${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}\"")

# glibc's functions beyond ISO C, such as memmem() and pidfd_spawn(), for the library and for
# whatever links it.
target_compile_definitions(egpuctl_core PUBLIC _GNU_SOURCE)
# The program's version, which "egpuctl version" shows.
target_compile_definitions(egpuctl_core PUBLIC EGPUCTL_VERSION=${EGPUCTL_VERSION_STRING})
# The interface's version, which "egpuctl version" shows and the tray checks.
target_compile_definitions(egpuctl_core PUBLIC EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION})

# The program: main(), with the rest from egpuctl_core.
add_executable(egpuctl src/main.c)
# The library, and the build flags.
target_link_libraries(egpuctl PRIVATE egpuctl_core egpuctl_build_flags)

# /usr/bin/egpuctl, writable only by its owner, root once pacman installs it (S1). The mode is
# spelled out rather than left to CMake's default, which is the same 0755.
install(TARGETS egpuctl RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR} PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE)
