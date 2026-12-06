#!/usr/bin/env bash
# tools/check.sh - every check a development step must pass before it's called done:
#
#   docs       the documentation comments and the layout of egpuctl's sources, against Code
#              conventions in docs/build.md (tools/check_docs.py)
#   analyze    the analyze preset, built from clean, so GCC's analyzer and clang-tidy see
#              every source (also after a change to .clang-tidy, which isn't a build input),
#              and clang checks the Doxygen comments
#   dev        the dev, sanitize and release workflows: configure, build, and all the tests
#   sanitize
#   release
#
# Each check's whole output goes to build/logs/NAME.log. One line per check appears as it
# finishes, with the first problems below a failed one, and a last line sums up. Exits with 0
# when every check passed, 1 otherwise.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
mkdir -p build/logs
failed=0

# report NAME PASSED DETAIL: the line for one check, and for a failed one its first problems
report() {
    local name=$1 passed=$2 detail=$3 log=build/logs/$1.log
    if ((passed)); then
        printf '%-9s ok      %-42s %s\n' "$name" "$detail" "$log"
        return
    fi
    failed=$((failed + 1))
    printf '%-9s FAILED  %-42s %s\n' "$name" "$detail" "$log"
    grep -E 'CMake Error|(error|warning): |\((Failed|Timeout|SEGFAULT|Subprocess aborted)\)' \
        "$log" | head -n 5 | sed -E 's/^[[:space:]]*/          /'
}

passed=0
python3 -I tools/check_docs.py egpuctl/src > build/logs/docs.log 2>&1 && passed=1
report docs "$passed" "$(tail -n 1 build/logs/docs.log)"

if cmake --preset analyze > build/logs/analyze.log 2>&1 \
        && cmake --build --preset analyze --clean-first >> build/logs/analyze.log 2>&1; then
    report analyze 1 "no findings"
else
    report analyze 0 "$(grep -cE '(error|warning): ' build/logs/analyze.log) finding(s)"
fi

for preset in dev sanitize release; do
    passed=0
    cmake --workflow --preset "$preset" > "build/logs/$preset.log" 2>&1 && passed=1
    tests=$(grep -E 'tests passed' "build/logs/$preset.log" | tail -n 1)
    report "$preset" "$passed" "${tests:-no tests ran}"
done

if ((failed == 0)); then
    echo "All checks passed."
else
    echo "$failed check(s) FAILED."
fi
exit $((failed != 0))
