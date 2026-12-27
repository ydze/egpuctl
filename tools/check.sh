#!/usr/bin/env bash
# Runs every check a development step must pass before it is called done.
#
# It checks the documentation comments and the layout of the sources, and the brief, builds the
# analyze preset from clean, so GCC's analyzer and clang-tidy see every source, then builds the
# dev, sanitize and release presets and runs every test on all three at once. It is needed because
# a step is done only when all of them pass (.claude/skills/step/SKILL.md), and running each by
# hand, with its own command and log, is slow and easy to get wrong. It runs at the end of every
# step, before the step is shown for review, and after any change that needs checking.
#
# The checks, in the order they run:
#
#   docs       the documentation comments and the layout of egpuctl/src, tools,
#              packaging/PKGBUILD, tests (testlib.py, texts.py and the checks),
#              tests/unit, tests/fuzz and tests/fakesystem, against .claude/rules/
#              (tools/check_docs.py)
#   brief      CLAUDE.md, docs/, .claude/rules and .claude/skills, against the rules of
#              .claude/rules/docs.md that a program can check (tools/check_brief.py)
#   analyze    the analyze preset, built from clean, so GCC's analyzer and clang-tidy see
#              every source (also after a change to .clang-tidy, which isn't a build input),
#              and clang checks the Doxygen comments
#   dev        the dev, sanitize and release presets: each configured and built, one after
#   sanitize   another, and then all the tests on the three builds at the same time
#   release
#
# Usage: tools/check.sh
#
# Each check's whole output goes to build/logs/NAME.log. One line per check appears as it
# finishes, those of the three presets in the order above, with the first problems below a failed
# one, and a last line sums up. Exits with 0 when every check passed, 1 otherwise.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera
set -uo pipefail
# Every path below is relative to the project folder, wherever the script is started from.
cd "$(dirname "$(readlink -f "$0")")/.."
mkdir -p build/logs
failed=0

# Prints the line for one check, and below a failed one the first problems in its log.
#
# A line per check, as each one finishes, shows how far the checks have got, and the first
# errors under a failed one often make opening its log unneeded. It is needed so that every
# check reports the same way, and counts its failure in failed. It is called once per check,
# after the check has run.
#
# Usage: report NAME PASSED DETAIL
#   NAME    the check's name, which also names its log, build/logs/NAME.log
#   PASSED  1 if the check passed, 0 if it failed
#   DETAIL  what the line says about the check: what it counted, or how it failed
report() {
    local name=$1 passed=$2 detail=$3 log=build/logs/$1.log
    if ((passed)); then
        printf '%-9s ok      %-42s %s\n' "$name" "$detail" "$log"
        return
    fi
    failed=$((failed + 1))
    printf '%-9s FAILED  %-42s %s\n' "$name" "$detail" "$log"
    grep -E 'CMake Error|(error|warning): |\((Failed|Timeout|SEGFAULT|Subprocess aborted)\)' "$log" | head -n 5 | sed -E 's/^[[:space:]]*/          /'
}

passed=0
python3 -I tools/check_docs.py egpuctl/src tools packaging/PKGBUILD tests tests/unit tests/fuzz tests/fakesystem > build/logs/docs.log 2>&1 && passed=1
report docs "$passed" "$(tail -n 1 build/logs/docs.log)"

passed=0
python3 -I tools/check_brief.py > build/logs/brief.log 2>&1 && passed=1
report brief "$passed" "$(tail -n 1 build/logs/brief.log)"

# From clean: clang-tidy runs only on the sources the build compiles, and a change to .clang-tidy
# makes none of them out of date.
if cmake --preset analyze > build/logs/analyze.log 2>&1 && cmake --build --preset analyze --clean-first >> build/logs/analyze.log 2>&1; then
    report analyze 1 "no findings"
else
    report analyze 0 "$(grep -cE '(error|warning): ' build/logs/analyze.log) finding(s)"
fi

# Every build is done before a test starts: a build keeps every core busy, which would hold up the
# tests that measure times.
built=()
for preset in dev sanitize release; do
    cmake --preset "$preset" > "build/logs/$preset.log" 2>&1 && cmake --build --preset "$preset" >> "build/logs/$preset.log" 2>&1 && built+=("$preset")
done

# The process ID of the ctest on each build.
declare -A running=()
for preset in "${built[@]}"; do
    # bash starts a job in the background with Ctrl+C ignored, so without the trap the tests would
    # go on after a Ctrl+C had stopped this script.
    (trap - INT QUIT; exec ctest --preset "$preset") >> "build/logs/$preset.log" 2>&1 &
    running[$preset]=$!
done

for preset in dev sanitize release; do
    passed=0
    [[ -v running[$preset] ]] && wait "${running[$preset]}" && passed=1
    tests=$(grep -E 'tests passed' "build/logs/$preset.log" | tail -n 1)
    report "$preset" "$passed" "${tests:-no tests ran}"
done

if ((failed == 0)); then
    echo "All checks passed."
else
    echo "$failed check(s) FAILED."
fi
exit $((failed != 0))
