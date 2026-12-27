#!/usr/bin/env bash
# Fuzzes egpuctl's parsers and its register reader with libFuzzer, for a minute or the time given.
#
# It builds the fuzz preset (clang, libFuzzer, AddressSanitizer and UBSan), then runs every fuzz
# target of tests/fuzz for SECONDS, all side by side (tests/check_fuzz.py). It is needed because
# the test "fuzz" replays only a fixed series of inputs, while libFuzzer follows the branches each
# input takes through the code, to find the inputs no test thought of. It runs when a step
# changes a parser or the register reader (docs/testing/fuzzing.md), and whenever a longer
# search is worth its time.
#
# Usage: tools/fuzz.sh [SECONDS]
#
# SECONDS is 60 by default. Each target starts from its seeds (tests/fuzz/seeds.py) and from the
# inputs earlier runs kept in build/fuzz/corpus/NAME, so a run goes on where the last one ended.
# Its output goes to build/logs/fuzz-NAME.log, and an input it fails on to build/fuzz/crashes.
# One line per target, then a last one sums up. Exits with 0 when no target found anything, 1
# otherwise, 2 on wrong usage.
#
# fuzz_pcie writes a config file for each input, so it runs on a fake system, in the test's
# namespace (tests/fuzz/fake_device.py), and refuses to start anywhere else.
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
