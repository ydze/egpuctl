#!/usr/bin/env bash
# Fuzzes egpuctl's parsers and its register reader with libFuzzer, for a minute or the time given.
#
# It builds the fuzz preset, then runs every fuzz target of tests/fuzz for SECONDS, all side by
# side (docs/testing/fuzzing.md). It is needed because the test "fuzz" replays only a fixed series
# of inputs, while libFuzzer follows the branches each input takes through the code, to find the
# inputs no test thought of. It runs when a step changes a parser or the register reader, and
# whenever a longer search is worth its time.
#
# Usage: tools/fuzz.sh [SECONDS]
#
# SECONDS is 60 by default. Each target's output goes to build/logs/fuzz-NAME.log, the inputs it
# keeps for the next run to build/fuzz/corpus/NAME, and an input it fails on to build/fuzz/crashes.
# One line per target, then a last one sums up. Exits with 0 when no target found anything, 1
# otherwise, 2 on wrong usage.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera
set -uo pipefail
# Every path below is relative to the project folder, wherever the script is started from.
cd "$(dirname "$(readlink -f "$0")")/.."
seconds=${1:-60}
if [[ ! $seconds =~ ^[1-9][0-9]*$ ]]; then
    echo "usage: tools/fuzz.sh [SECONDS]" >&2
    exit 2
fi
mkdir -p build/logs
if ! cmake --workflow --preset fuzz > build/logs/fuzz-build.log 2>&1; then
    echo "The fuzz preset didn't build: build/logs/fuzz-build.log"
    grep -E 'CMake Error|(error|warning): ' build/logs/fuzz-build.log | head -n 5
    exit 1
fi
# Python isolated, and without bytecode written into the source tree (.claude/rules/scripts.md).
exec python3 -I -B tests/check_fuzz.py --libfuzzer "$seconds" build/fuzz/tests build/fuzz build/logs
