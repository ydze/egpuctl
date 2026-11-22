# egpuctl's tests. Run them with "ctest --preset dev" (or sanitize, release) after a build,
# or all at once with "cmake --workflow --preset dev".
#
#   args, json   unit tests in C, linked with the helper's own code
#   output       v4's messages: output_driver prints every kind, check_output.py compares
#                the terminal, the JSON lines and the journal
#   cli          egpuctl as the user and the tray see it: help, version, errors, JSON lines
#   hardening    S7 on the built program
#
# output and cli run their programs with a fake journal (fakejournal/run.sh, in a private
# user and mount namespace), so no test ever writes to the real journal.

find_package(Python3 REQUIRED COMPONENTS Interpreter)

foreach(name IN ITEMS args json)
    add_executable(test_${name} unit/test_${name}.c unit/check.h)
    target_link_libraries(test_${name} PRIVATE egpuctl_core egpuctl_build_flags)
    add_test(NAME ${name} COMMAND test_${name})
endforeach()

add_executable(output_driver unit/output_driver.c)
target_link_libraries(output_driver PRIVATE egpuctl_core egpuctl_build_flags)
add_test(NAME output
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_output.py
            $<TARGET_FILE:output_driver>)

add_test(NAME cli
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_cli.py
            $<TARGET_FILE:egpuctl> ${PROJECT_SOURCE_DIR}/docs/DESIGN.md)

add_test(NAME hardening
    COMMAND Python3::Interpreter -I -B ${CMAKE_CURRENT_SOURCE_DIR}/check_hardening.py
            $<TARGET_FILE:egpuctl> ${CMAKE_BINARY_DIR}/compile_commands.json)
