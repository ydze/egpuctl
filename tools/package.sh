#!/usr/bin/env bash
# tools/package.sh - builds the egpuctl package from the master branch and checks it, for the
# user to install:
#
#   package    makepkg on packaging/PKGBUILD: the package built from master's last commit with
#              makepkg's own flags, and its check(), every test on that build
#   contents   the package file itself (tests/check_package.py): every file root's, with its mode
#              (S1), exactly the files it should hold, what pacman learns from it, and the
#              hardening test on the program in it
#
# It installs nothing: makepkg runs without -s, -r or -i, and the user installs the package with
# the command the last line gives. Uncommitted changes aren't in it. Everything goes to
# build/package, emptied first: a copy of the PKGBUILD, as makepkg writes the version pkgver()
# gives into the PKGBUILD it runs; makepkg's clone of the repository, its work and the package.
# The logs go to build/logs/package.log and package-contents.log. One line per check, as in
# tools/check.sh. Exits with 0 when both passed, 1 otherwise.
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
mkdir -p build/logs
rm -rf build/package
rm -f build/logs/package.log build/logs/package-contents.log
mkdir build/package
cp packaging/PKGBUILD build/package/
failed=0

# Whatever makepkg.conf says, everything stays in build/package, and the package is compressed
# with zstd, which check_package.py reads
export BUILDDIR=$PWD/build/package PKGDEST=$PWD/build/package SRCDEST=$PWD/build/package \
    PKGEXT=.pkg.tar.zst

# report NAME PASSED DETAIL LOG [PATTERN]: the line for one check, and for a failed one the
# first lines of its log that match PATTERN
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
    report package 0 "makepkg failed" "$log" \
        '==> ERROR|CMake Error|(error|warning): |\((Failed|Timeout|SEGFAULT|Subprocess aborted)\)'
fi

# The package itself; makepkg names it egpuctl-VERSION-RELEASE-ARCH, and a debug package, which
# makepkg.conf could ask for, egpuctl-debug-...
shopt -s nullglob
packages=(build/package/egpuctl-[0-9]*.pkg.tar.zst)
log=build/logs/package-contents.log
if ((failed)); then
    report contents 0 "not checked: no package" "$log"
elif ((${#packages[@]} != 1)); then
    report contents 0 "${#packages[@]} package files in build/package" "$log"
elif python3 -I -B tests/check_package.py "${packages[0]}" \
        build/package/src/build/compile_commands.json > "$log" 2>&1; then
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
