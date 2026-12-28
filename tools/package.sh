#!/usr/bin/env bash
# Builds the egpuctl package from the master branch, and checks it, for the user to install.
#
# It runs makepkg on a copy of packaging/PKGBUILD, every test included, then checks the package
# file itself, and installs nothing (docs/build/package-sh.md). It is needed so that the package the
# user installs is built as Arch builds packages, and checked as pacman will install it, with
# nothing of makepkg's left in packaging/. It runs when the user is to install a new build, and
# after a change to the PKGBUILD or to what is installed.
#
# Usage: tools/package.sh
#
# Uncommitted changes aren't in the package. Everything goes to build/package, emptied first, and
# the logs to build/logs/package.log and package-contents.log. One line per check, as in
# tools/check.sh, then the command that installs the package. Exits with 0 when both checks passed,
# 1 otherwise.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera
set -uo pipefail
# Every path below is relative to the project folder, wherever the script is started from.
cd "$(dirname "$(readlink -f "$0")")/.."
mkdir -p build/logs
rm -rf build/package
rm -f build/logs/package.log build/logs/package-contents.log
mkdir build/package
cp packaging/PKGBUILD build/package/
failed=0

# Whatever makepkg.conf says, everything stays in build/package, and the package is compressed
# with zstd, which check_package.py reads.
export BUILDDIR=$PWD/build/package
export PKGDEST=$PWD/build/package
export SRCDEST=$PWD/build/package
export PKGEXT=.pkg.tar.zst

# Prints the line for one check, and below a failed one the lines of its log that tell why.
#
# It also counts the failure in failed. It is needed so that both checks report the same way, as
# those of tools/check.sh do, and a failure can often be understood without opening its log. It is
# used once per check, after the check has run.
#
# Usage: report NAME PASSED DETAIL LOG [PATTERN]
#   NAME     the check's name
#   PASSED   1 if the check passed, 0 if it failed
#   DETAIL   what the line says about the check: what it counted, or how it failed
#   LOG      the check's log, which the line names
#   PATTERN  an extended regular expression for the lines of the log to show under a failed
#            check; without it, none are shown
report() {
    local name=$1 passed=$2 detail=$3 log=$4 pattern=${5:-}
    if ((passed)); then
        printf '%-9s ok      %-42s %s\n' "$name" "$detail" "$log"
        return
    fi
    failed=$((failed + 1))
    printf '%-9s FAILED  %-42s %s\n' "$name" "$detail" "$log"
    if [[ -n $pattern && -f $log ]]; then
        grep -E "$pattern" "$log" | head -n 5 | sed -E 's/^[[:space:]]*/          /'
    fi
}

if ! git diff --quiet master -- || [[ -n $(git ls-files --others --exclude-standard) ]]; then
    echo "Note: the working tree has changes that master hasn't; the package has master's alone."
fi

log=build/logs/package.log
if (cd build/package && makepkg --check --nocolor) > "$log" 2>&1; then
    tests=$(grep -E 'tests passed' "$log" | tail -n 1)
    report package 1 "${tests:-no tests ran}" "$log"
else
    report package 0 "makepkg failed" "$log" '==> ERROR|CMake Error|(error|warning): |\((Failed|Timeout|SEGFAULT|Subprocess aborted)\)'
fi

# The package's file, which makepkg names egpuctl-VERSION-RELEASE-ARCH. The pattern asks for a digit
# after "egpuctl-", which leaves out the debug package makepkg.conf could ask for, egpuctl-debug-...
shopt -s nullglob
packages=(build/package/egpuctl-[0-9]*.pkg.tar.zst)
log=build/logs/package-contents.log
if ((failed)); then
    report contents 0 "not checked: no package" "$log"
elif ((${#packages[@]} != 1)); then
    report contents 0 "${#packages[@]} package files in build/package" "$log"
elif python3 -I -B tests/check_package.py "${packages[0]}" build/package/src/build/compile_commands.json > "$log" 2>&1; then
    report contents 1 "$(grep -c '^  ok ' "$log") checks" "$log"
else
    report contents 0 "$(grep -c '^  FAIL ' "$log") check(s) failed" "$log" '^  FAIL |Error'
fi

if ((failed == 0)); then
    echo "All checks passed. To install the package, run as root:"
    echo "  sudo pacman -U $PWD/${packages[0]}"
else
    echo "$failed check(s) FAILED."
fi
exit $((failed != 0))
