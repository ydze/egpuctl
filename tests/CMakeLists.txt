# The CMake file of egpuctl's tests: the unit tests, the checks of the program, the comparison
# harness and the fuzz targets, each one a CTest test.
#
# It builds the unit tests and the small driver programs in C, linked with the helper's own code
# (egpuctl_core), and the fuzz targets, and gives each test its command: a unit test runs on its
# own, and a check is a Python script that runs a program. Every test that starts a program runs
# it on a fake system (fakesystem/run.sh): a private user and mount namespace with a fake /sys,
# /proc/cmdline, /run, kernel log, journal and system programs, and fakes of the folders system
# changes in /etc, /usr/local and /boot, mounted over the real ones, so no test reads or changes
# the real system, writes to the real journal or runs a real system program. It is needed so that
# one command runs every test on any build: "ctest --preset dev" (or sanitize, release) after a
# build, or all at once with "cmake --workflow --preset dev"; makepkg runs them too, on the
# package's own build. It is read by every configure, which the top CMakeLists.txt passes on to
# this folder.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera

# Python 3, which runs the checks, each as "python -I -B": isolated from the environment and the
# user's own packages, and leaving no bytecode next to the scripts.
find_package(Python3 REQUIRED COMPONENTS Interpreter)

# The unit tests in C, one program each, linked with the helper's own code: args, egpu, files,
# grub, host, json, kmsg, nvidia, pcie, record and sysfs. pcie also checks the register constants
# against libpci's.
foreach(name IN ITEMS args egpu files grub host json kmsg nvidia pcie record sysfs)
    add_executable(test_${name} unit/test_${name}.c unit/check.h)
    target_link_libraries(test_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    add_test(NAME ${name} COMMAND test_${name})
endforeach()

# The driver programs, each of which runs one part of the helper's code as a check asks, so that
# the check sees what it does: egpu, output, pcie, program and sysfs.
foreach(name IN ITEMS egpu output pcie program sysfs)
    add_executable(${name}_driver unit/${name}_driver.c)
    target_link_libraries(${name}_driver PRIVATE egpuctl_core egpuctl_build_flags)
endforeach()

# v4's messages: output_driver prints every kind, and check_output.py compares the terminal, the
# JSON lines and the journal.
add_test(NAME output COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_output.py $<TARGET_FILE:output_driver>)

# egpuctl as the user and the tray see it: help, version, errors, JSON. The general help is checked
# against the copy in docs/build.md.
add_test(NAME cli COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_cli.py $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/docs/build.md)

# sysfs.c reading this laptop's fake system through the real paths.
add_test(NAME fakesys COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fakesys.py $<TARGET_FILE:sysfs_driver>)

# Finding the eGPU (egpu.c) on fake systems, as v4's discover().
add_test(NAME discover COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_discover.py $<TARGET_FILE:egpu_driver>)

# PCI registers through pcie.c and libpci on fake systems, and v4's words for them.
add_test(NAME registers COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_registers.py $<TARGET_FILE:pcie_driver>)

# Other programs through program.c: their paths, what they start with (S4), their output, and
# time limits, a stuck program too (R1).
add_test(NAME programs COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_programs.py $<TARGET_FILE:program_driver>)

# egpuctl status on fake systems, as v4's cmd_status(), with its lock record and clock record,
# and its JSON.
add_test(NAME status COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_status.py $<TARGET_FILE:egpuctl>)

# egpuctl clock --lock and --unlock on fake systems: the checks before nvidia-smi, the driver's
# list of clocks, the calls, the plans, which change nothing, the run lock (H7) and the clock
# record.
add_test(NAME clock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_clock.py $<TARGET_FILE:egpuctl>)

# egpuctl link --unlock on fake systems: its checks, the two writes, both or neither, Ctrl+C held
# (R3), its plan, which changes nothing, the run lock (H7) and the lock record.
add_test(NAME unlock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_unlock.py $<TARGET_FILE:egpuctl>)

# egpuctl system --prepare and --restore on fake systems, as v4's cmd_prepare() and
# cmd_uninstall(): output, programs and every file they change; their plans, which change
# nothing. v4 is read for its texts and its sed and awk, never run here.
add_test(NAME blocks COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_blocks.py $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

# egpuctl link --lock on fake systems: v4's checks and five steps, link --plan lock's plan of
# every write, which changes nothing, the run lock (H7) and the lock record. v4 is read for its
# messages and its modules, never run here.
add_test(NAME run COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_run.py $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

# The comparison harness: v4 itself and egpuctl, each on a copy of a simulated laptop
# (fakesystem/hardware.py), compared: what they print, log, run and write, and every file
# afterwards. v4 runs here, unchanged, but only on the fake system, inside the test's namespace.
add_test(NAME harness COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_harness.py $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/reference/egpu-linklock-v4.sh)

# S7 on the built program, and what a release build must be: S2/S5, it clears and never reads the
# environment; S4, it runs programs only through pidfd_spawn(); and its libraries come only from
# the system's folders.
add_test(NAME hardening COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_hardening.py $<TARGET_FILE:egpuctl> ${CMAKE_BINARY_DIR}/compile_commands.json)

# The fuzz targets, one per parser or two, and the register reader (fuzz/fuzz.h). In the fuzz
# preset each is a libFuzzer program, which tools/fuzz.sh runs; elsewhere replay.c gives it a
# main(), and the test "fuzz" runs it on its seeds and on inputs made from them.
foreach(name IN ITEMS args egpu grub host json kmsg nvidia pcie record sysfs)
    add_executable(fuzz_${name} fuzz/fuzz_${name}.c fuzz/fuzz.h)
    target_link_libraries(fuzz_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    # libFuzzer gives the program its main(), or else replay.c does.
    if(EGPUCTL_FUZZ)
        target_link_options(fuzz_${name} PRIVATE -fsanitize=fuzzer)
    else()
        target_sources(fuzz_${name} PRIVATE fuzz/replay.c)
    endif()
endforeach()

# Every fuzz target (fuzz/fuzz_*.c) on its seeds and on inputs made from them (fuzz/replay.c);
# tools/fuzz.sh runs them with libFuzzer instead.
if(NOT EGPUCTL_FUZZ)
    add_test(NAME fuzz COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fuzz.py $<TARGET_FILE_DIR:fuzz_args>)
endif()
