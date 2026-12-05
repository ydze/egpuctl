# egpuctl, the C23 root helper. Warning and hardening flags come from egpuctl_build_flags in
# the top CMakeLists.txt.

# libpci, the library setpci uses, for the PCI registers (pcie.c)
find_package(PkgConfig REQUIRED)
pkg_check_modules(LIBPCI REQUIRED IMPORTED_TARGET libpci)

# Everything but main(), so the tests link the same code the program runs.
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
    src/run.c
    src/run.h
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
target_include_directories(egpuctl_core PUBLIC src)
# PRIVATE: only pcie.c includes libpci's header. The programs still link libpci, as CMake
# passes a static library's own libraries on.
target_link_libraries(egpuctl_core PRIVATE PkgConfig::LIBPCI egpuctl_build_flags)
target_compile_definitions(egpuctl_core PUBLIC
    _GNU_SOURCE
    "EGPUCTL_VERSION=\"${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}\""
    EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}
)

add_executable(egpuctl
    src/main.c
)
target_link_libraries(egpuctl PRIVATE egpuctl_core egpuctl_build_flags)

# /usr/bin/egpuctl, writable only by its owner, root once pacman installs it (S1). The mode is
# spelled out rather than left to CMake's default, which is the same 0755.
install(TARGETS egpuctl RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
    PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE
                WORLD_READ WORLD_EXECUTE)
