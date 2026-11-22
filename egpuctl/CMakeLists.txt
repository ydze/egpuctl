# egpuctl, the C23 root helper. Warning and hardening flags come from egpuctl_build_flags in
# the top CMakeLists.txt.

add_executable(egpuctl
    src/main.c
    src/args.c
    src/args.h
    src/exit_codes.h
    src/json.c
    src/json.h
    src/output.c
    src/output.h
    src/texts.h
)

target_link_libraries(egpuctl PRIVATE egpuctl_build_flags)

target_compile_definitions(egpuctl PRIVATE
    _GNU_SOURCE
    "EGPUCTL_VERSION=\"${PROJECT_VERSION}${EGPUCTL_VERSION_SUFFIX}\""
    EGPUCTL_INTERFACE_VERSION=${EGPUCTL_INTERFACE_VERSION}
)
