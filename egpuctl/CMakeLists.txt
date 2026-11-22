# egpuctl, the C23 root helper. Warning and hardening flags come from egpuctl_build_flags in
# the top CMakeLists.txt.

# Everything but main(), so the tests link the same code the program runs.
add_library(egpuctl_core STATIC
    src/args.c
    src/args.h
    src/egpu.c
    src/egpu.h
    src/exit_codes.h
    src/json.c
    src/json.h
    src/output.c
    src/output.h
    src/sysfs.c
    src/sysfs.h
    src/texts.h
)
target_include_directories(egpuctl_core PUBLIC src)
target_link_libraries(egpuctl_core PRIVATE egpuctl_build_flags)
target_compile_definitions(egpuctl_core PUBLIC
    _GNU_SOURCE
    "EGPUCTL_VERSION=\"${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}\""
    EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}
)

add_executable(egpuctl
    src/main.c
)
target_link_libraries(egpuctl PRIVATE egpuctl_core egpuctl_build_flags)
