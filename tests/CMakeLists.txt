# egpuctl's tests. Run them with "ctest --preset dev" (or sanitize, release) after a build,
# or all at once with "cmake --workflow --preset dev".
#
#   args, egpu, files,       unit tests in C, linked with the helper's own code; pcie also
#   grub, host, json,        checks the register constants against libpci's
#   kmsg, nvidia, pcie,
#   record, sysfs
#   output                   v4's messages: output_driver prints every kind, check_output.py
#                            compares the terminal, the JSON lines and the journal
#   cli                      egpuctl as the user and the tray see it: help, version, errors, JSON
#   fakesys                  sysfs.c reading this laptop's fake system through the real paths
#   discover                 finding the eGPU (egpu.c) on fake systems, as v4's discover()
#   registers                PCI registers through pcie.c and libpci on fake systems, and v4's
#                            words for them
#   programs                 other programs through program.c: their paths, what they start
#                            with (S4), their output, and time limits, a stuck program too (R1)
#   status                   egpuctl status on fake systems, as v4's cmd_status(), with its
#                            lock record and clock record, and its JSON
#   clock                    egpuctl clock --lock and --unlock on fake systems: the checks
#                            before nvidia-smi, the driver's list of clocks, the calls, the
#                            plans, which change nothing, the run lock (H7) and the clock record
#   unlock                   egpuctl link --unlock on fake systems: its checks, the two writes,
#                            both or neither, Ctrl+C held (R3), its plan, which changes nothing,
#                            the run lock (H7) and the lock record
#   blocks                   egpuctl system --prepare and --restore on fake systems, as v4's
#                            cmd_prepare() and cmd_uninstall(): output, programs and every file
#                            they change; their plans, which change nothing
#   run                      egpuctl link --lock on fake systems: v4's checks and five steps,
#                            link --plan lock's plan of every write, which changes nothing, the
#                            run lock (H7) and the lock record
#   harness                  the comparison harness: v4 itself and egpuctl, each on a copy of a
#                            simulated laptop (fakesystem/hardware.py), compared: what they
#                            print, log, run and write, and every file afterwards
#   hardening                S7 on the built program, and what a release build must be: S2/S5,
#                            it clears and never reads the environment; S4, it runs programs
#                            only through pidfd_spawn(); and its libraries come only from the
#                            system's folders
#   fuzz                     every fuzz target (fuzz/fuzz_*.c) on its seeds and on inputs made
#                            from them (fuzz/replay.c); tools/fuzz.sh runs them with libFuzzer
#
# Every test that starts a program runs it on a fake system (fakesystem/run.sh): a private
# user and mount namespace with a fake /sys, /proc/cmdline, /run, kernel log, journal and
# system programs, and fakes of the folders system changes in /etc, /usr/local and
# /boot, mounted over the real ones, so no test reads or changes the real system, writes to
# the real journal or runs a real system program.

find_package(Python3 REQUIRED COMPONENTS Interpreter)

foreach(name IN ITEMS args egpu files grub host json kmsg nvidia pcie record sysfs)
    add_executable(test_${name} unit/test_${name}.c unit/check.h)
    target_link_libraries(test_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    add_test(NAME ${name} COMMAND test_${name})
endforeach()

foreach(name IN ITEMS egpu output pcie program sysfs)
    add_executable(${name}_driver unit/${name}_driver.c)
    target_link_libraries(${name}_driver PRIVATE egpuctl_core egpuctl_build_flags)
endforeach()

add_test(NAME output
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_output.py
            $<TARGET_FILE:output_driver>)

add_test(NAME cli
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_cli.py
            $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/docs/DESIGN.md)

add_test(NAME fakesys
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fakesys.py
            $<TARGET_FILE:sysfs_driver>)

add_test(NAME discover
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_discover.py
            $<TARGET_FILE:egpu_driver>)

add_test(NAME registers
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_registers.py
            $<TARGET_FILE:pcie_driver>)

add_test(NAME programs
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_programs.py
            $<TARGET_FILE:program_driver>)

add_test(NAME status
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_status.py
            $<TARGET_FILE:egpuctl>)

add_test(NAME clock
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_clock.py
            $<TARGET_FILE:egpuctl>)

add_test(NAME unlock
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_unlock.py
            $<TARGET_FILE:egpuctl>)

# v4 is read for its texts and its sed and awk, never run here
add_test(NAME blocks
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_blocks.py
            $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

# v4 is read for its messages and its modules, never run here
add_test(NAME run
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_run.py
            $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

# v4 runs here, unchanged, but only on the fake system, inside the test's namespace
add_test(NAME harness
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_harness.py
            $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

add_test(NAME hardening
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_hardening.py
            $<TARGET_FILE:egpuctl> ${CMAKE_BINARY_DIR}/compile_commands.json)

# The fuzz targets, one per parser or two, and the register reader (fuzz/fuzz.h). In the fuzz
# preset each is a libFuzzer program, which tools/fuzz.sh runs; elsewhere replay.c gives it a
# main(), and the test "fuzz" runs it on its seeds and on inputs made from them.
foreach(name IN ITEMS args egpu grub host json kmsg nvidia pcie record sysfs)
    add_executable(fuzz_${name} fuzz/fuzz_${name}.c fuzz/fuzz.h)
    target_link_libraries(fuzz_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    if(EGPUCTL_FUZZ)
        target_link_options(fuzz_${name} PRIVATE -fsanitize=fuzzer)
    else()
        target_sources(fuzz_${name} PRIVATE fuzz/replay.c)
    endif()
endforeach()

if(NOT EGPUCTL_FUZZ)
    add_test(NAME fuzz
        COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fuzz.py
                $<TARGET_FILE_DIR:fuzz_args>)
endif()
