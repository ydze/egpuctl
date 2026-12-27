# The CMake file of egpuctl's tests: the unit tests, the checks of the program, the comparison
# harness and the fuzz targets, which CTest runs.
#
# It builds the unit tests and the small driver programs in C, linked with the helper's own code
# (egpuctl_core), and the fuzz targets, and gives each test its command: a unit test runs on its
# own, and a check is a Python script that runs a program. The checks run egpuctl and the driver
# programs only on a fake system (fakesystem/run.sh): a private user and mount namespace with a
# fake /sys, /proc/cmdline, /run, kernel log, journal and system programs, and fakes of the
# folders "egpuctl system" changes in /etc and /boot, mounted over the real ones, so that none
# reads or changes the real system, writes to the real journal or runs a real system program. It
# is needed so that one command runs every test on any build: "ctest --preset dev" (or sanitize,
# release) after a build, or all at once with "cmake --workflow --preset dev"; makepkg runs them
# too, on the package's own build. It is read by every configure, which the top CMakeLists.txt
# passes on to this folder.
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

# The messages in docs/helper/output.md: output_driver prints every kind, and check_output.py
# compares the terminal, the JSON lines and the journal.
add_test(NAME output COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_output.py $<TARGET_FILE:output_driver>)

# egpuctl as the user and the tray see it: help, version, errors, JSON.
add_test(NAME cli COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_cli.py $<TARGET_FILE:egpuctl>)

# sysfs.c reading the reference's fake system through the real paths, and the fake modprobe's
# --show-depends, compared with what the user's computer's modprobe printed.
add_test(NAME fakesys COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fakesys.py $<TARGET_FILE:sysfs_driver>)

# Finding the eGPU (egpu.c) on fake systems: the GPU, its functions and the PCI path above it.
add_test(NAME discover COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_discover.py $<TARGET_FILE:egpu_driver>)

# PCI registers through pcie.c and libpci on fake systems, and pcie.c's words for them.
add_test(NAME registers COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_registers.py $<TARGET_FILE:pcie_driver>)

# Running other programs through program.c: their paths, what they start with (S4), their output,
# and their time limits, which hold for a program stuck in the kernel too (R1).
add_test(NAME programs COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_programs.py $<TARGET_FILE:program_driver>)

# egpuctl status on fake systems, with its lock record and clock record, the block's check, and
# its JSON.
add_test(NAME status COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_status.py $<TARGET_FILE:egpuctl>)
# The cores it keeps busy, as its runs go on side by side (testlib.py), so that CTest starts no more
# beside it than the computer can run. It starts only once the harness is done, whose time limits
# would fail a good build on a busy computer. The same holds for lock and fuzz.
set_tests_properties(status PROPERTIES PROCESSORS 8 DEPENDS harness)

# egpuctl clock --lock and --unlock on fake systems: the checks before nvidia-smi, the driver's
# list of clocks, the calls, the plans, which change nothing, the run lock (H7) and the clock
# record.
add_test(NAME clock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_clock.py $<TARGET_FILE:egpuctl>)

# egpuctl link --unlock on fake systems: its checks, its two writes, of which it leaves both or
# neither, Ctrl+C held (R3), its plan, which changes nothing, the run lock (H7) and the lock record.
add_test(NAME unlock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_unlock.py $<TARGET_FILE:egpuctl>)

# egpuctl system --prepare and --restore on fake systems: what they print, the programs they run
# and every file they change, with their edits of the GRUB file compared with sed's and awk's; and
# their plans, which change nothing.
add_test(NAME blocks COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_blocks.py $<TARGET_FILE:egpuctl>)

# egpuctl link --lock on fake systems: its checks and five steps, link --plan lock's plan of
# every write, which changes nothing, the run lock (H7) and the lock record.
add_test(NAME lock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_lock.py $<TARGET_FILE:egpuctl>)
# The cores it keeps busy on average: most of its runs wait, but the first ones don't.
set_tests_properties(lock PROPERTIES PROCESSORS 3 DEPENDS harness)

# The harness: egpuctl on a simulated computer (fakesystem/hardware.py), each run against its
# expected file in expected/: what it prints, logs, runs and writes, and every file afterwards.
add_test(NAME harness COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_harness.py $<TARGET_FILE:egpuctl>)
# It keeps 2 cores busy, its scenarios side by side, which mostly wait; the other 4 are kept free, so
# that its time limits hold.
set_tests_properties(harness PROPERTIES PROCESSORS 6)

# The built program itself, in every build: its hardening (S7); that it clears the environment and
# never reads it (S2, S5); that it runs programs only through pidfd_spawn() (S4); and that its
# libraries come only from the system's folders (S1, S2).
add_test(NAME hardening COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_hardening.py $<TARGET_FILE:egpuctl> ${CMAKE_BINARY_DIR}/compile_commands.json)

# The fuzz targets, each named after the source file whose parsers it tries, and pcie, which tries
# the register reader (fuzz/fuzz.h). In the fuzz preset each is a libFuzzer program, which
# tools/fuzz.sh runs; elsewhere replay.c gives it a main(), and the test "fuzz" runs it on its
# seeds and on inputs made from them.
foreach(name IN ITEMS args egpu grub host json kmsg nvidia pcie record sysfs)
    add_executable(fuzz_${name} fuzz/fuzz_${name}.c fuzz/fuzz.h)
    target_link_libraries(fuzz_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    # The program's main(): libFuzzer's in the fuzz preset, replay.c's in the others.
    if(EGPUCTL_FUZZ)
        target_link_options(fuzz_${name} PRIVATE -fsanitize=fuzzer)
    else()
        target_sources(fuzz_${name} PRIVATE fuzz/replay.c)
    endif()
endforeach()

# With the analyzers, fuzz_args.c alone gets less room from GCC's (EGPUCTL_ANALYZER_LESS_ROOM in the
# top CMakeLists.txt).
if(EGPUCTL_ANALYZE)
    set_source_files_properties(fuzz/fuzz_args.c PROPERTIES COMPILE_OPTIONS "${EGPUCTL_ANALYZER_LESS_ROOM}")
endif()

# Every fuzz target (fuzz/fuzz_*.c) on its seeds and on inputs made from them (fuzz/replay.c);
# tools/fuzz.sh runs them with libFuzzer instead.
if(NOT EGPUCTL_FUZZ)
    add_test(NAME fuzz COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fuzz.py $<TARGET_FILE_DIR:fuzz_args>)
    # The cores it keeps busy on average: every target runs at once, but most are soon done.
    set_tests_properties(fuzz PROPERTIES PROCESSORS 3 DEPENDS harness)
endif()
