#!/usr/bin/env bash
# tools/fuzz.sh [SECONDS] - fuzzes egpuctl's parsers and its register reader with libFuzzer:
# builds the fuzz preset (clang, libFuzzer, AddressSanitizer and UBSan), then runs every fuzz
# target of tests/fuzz for SECONDS, 60 by default, all side by side (tests/check_fuzz.py).
#
# Each target starts from its seeds (tests/fuzz/seeds.py) and from the inputs earlier runs kept
# in build/fuzz/corpus/NAME, so a run goes on where the last one ended. Its output goes to
# build/logs/fuzz-NAME.log, and an input it fails on to build/fuzz/crashes. One line per target,
# then a last one sums up. Exits with 0 when no target found anything, 1 otherwise.
#
# fuzz_pcie writes a config file for each input, so it runs on a fake system, in the test's
# namespace (tests/fuzz/fake_device.py), and refuses to start anywhere else.
set -uo pipefail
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
exec python3 -I -B tests/check_fuzz.py --libfuzzer "$seconds" build/fuzz/tests build/fuzz \
    build/logs
