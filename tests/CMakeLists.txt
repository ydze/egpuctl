# The CMake file of egpuctl's tests: the tests CTest runs, and the programs they need.
#
# It builds the unit tests, the driver programs and the fuzz targets, all linked with the helper's
# own code (egpuctl_core), and gives each test its command; what each test runs is in
# docs/testing/tests.md. It is needed so that one command, such as "ctest --preset dev", runs every
# test on any build, the package's own among them. It is read by every configure, which the top
# CMakeLists.txt passes on to this folder.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera

# Python 3, which runs the checks, each as "python -I -B": isolated from the environment and the
# user's own packages, and leaving no bytecode next to the scripts.
find_package(Python3 REQUIRED COMPONENTS Interpreter)

# The unit tests in C, one program each (docs/testing/unit.md).
foreach(name IN ITEMS args egpu files grub host json kmsg nvidia pcie record sysfs)
    add_executable(test_${name} unit/test_${name}.c unit/check.h)
    target_link_libraries(test_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    add_test(NAME ${name} COMMAND test_${name})
endforeach()

# The driver programs, each of which runs one part of the helper's code as a check asks, so that
# the check sees what it does.
foreach(name IN ITEMS egpu output pcie program sysfs)
    add_executable(${name}_driver unit/${name}_driver.c)
    target_link_libraries(${name}_driver PRIVATE egpuctl_core egpuctl_build_flags)
endforeach()

# Every kind of message egpuctl gives (docs/helper/output.md).
add_test(NAME output COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_output.py $<TARGET_FILE:output_driver>)

# The command line: the help, the version and what egpuctl refuses.
add_test(NAME cli COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_cli.py $<TARGET_FILE:egpuctl>)

# The fake system itself: what sysfs.c reads from it, and what its modprobe prints.
add_test(NAME fakesys COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fakesys.py $<TARGET_FILE:sysfs_driver>)

# Finding the eGPU (egpu.c).
add_test(NAME discover COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_discover.py $<TARGET_FILE:egpu_driver>)

# The PCI registers, through pcie.c and libpci, and pcie.c's words for them.
add_test(NAME registers COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_registers.py $<TARGET_FILE:pcie_driver>)

# Running other programs through program.c (S4, R1).
add_test(NAME programs COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_programs.py $<TARGET_FILE:program_driver>)

# egpuctl status.
add_test(NAME status COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_status.py $<TARGET_FILE:egpuctl>)
# The cores it keeps busy, so that CTest starts no more beside it than the computer can run. It
# starts only once the harness is done, whose time limits would fail a good build on a busy
# computer. The same holds for lock and fuzz (docs/testing/parallel.md).
set_tests_properties(status PROPERTIES PROCESSORS 8 DEPENDS harness)

# egpuctl clock --lock and --unlock, and their plans.
add_test(NAME clock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_clock.py $<TARGET_FILE:egpuctl>)

# egpuctl link --unlock and its plan.
add_test(NAME unlock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_unlock.py $<TARGET_FILE:egpuctl>)

# egpuctl system --prepare and --restore, and their plans.
add_test(NAME blocks COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_blocks.py $<TARGET_FILE:egpuctl>)

# egpuctl link --lock and its plan.
add_test(NAME lock COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_lock.py $<TARGET_FILE:egpuctl>)
# The cores it keeps busy on average (docs/testing/parallel.md).
set_tests_properties(lock PROPERTIES PROCESSORS 3 DEPENDS harness)

# The harness: egpuctl on a simulated computer, each run against its expected file
# (docs/testing/harness.md).
add_test(NAME harness COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_harness.py $<TARGET_FILE:egpuctl>)
# It keeps 2 cores busy; the other 4 are kept free, so that its time limits hold
# (docs/testing/parallel.md).
set_tests_properties(harness PROPERTIES PROCESSORS 6)

# What every build of the program must be, its hardening among it (docs/testing/hardening.md).
add_test(NAME hardening COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_hardening.py $<TARGET_FILE:egpuctl> ${CMAKE_BINARY_DIR}/compile_commands.json)

# The fuzz targets, one program each (docs/testing/fuzz-targets.md).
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

# Every fuzz target on a fixed series of inputs; tools/fuzz.sh runs them with libFuzzer instead
# (docs/testing/fuzzing.md).
if(NOT EGPUCTL_FUZZ)
    add_test(NAME fuzz COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_fuzz.py $<TARGET_FILE_DIR:fuzz_args>)
    # The cores it keeps busy on average (docs/testing/parallel.md).
    set_tests_properties(fuzz PROPERTIES PROCESSORS 3 DEPENDS harness)
endif()
