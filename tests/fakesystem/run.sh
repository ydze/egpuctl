#!/usr/bin/env bash
# run.sh ROOT OUT COMMAND [ARGS...]
#
# Runs COMMAND in a private user and mount namespace (unshare --map-root-user --mount) on a
# fake system: ROOT/sys is mounted over /sys and ROOT/proc/cmdline over /proc/cmdline (see
# fakesys.py), and /dev/log leads to listener.py instead of the journal, so every syslog()
# message lands in OUT, one JSON string per line. Nothing real is read or written. If any fake
# isn't in place, COMMAND doesn't run and run.sh exits with 125. Otherwise it exits with
# COMMAND's exit code. Its scratch folder goes in the current directory.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
root=$(readlink -f "$1")
out=$(readlink -f "$2")
shift 2
if [[ ! -e $root/sys/.egpuctl-fake || ! -f $root/proc/cmdline ]]; then
    echo "run.sh: $root is not a fake system" >&2
    exit 125
fi
work=$(mktemp -d "$PWD/fakesystem.XXXXXX")
trap 'rm -rf "$work"' EXIT
: > "$out"

unshare --map-root-user --mount bash -uo pipefail -c '
    here=$1 root=$2 work=$3 out=$4
    shift 4
    fail() { echo "run.sh: $1" >&2; exit 125; }

    python3 -I -B "$here/listener.py" "$work" "$out" &
    listener=$!
    for _ in $(seq 200); do [[ -S $work/log.sock ]] && break; sleep 0.01; done
    mount --bind "$work/log.sock" "$(readlink -f /dev/log)" || fail "can'\''t mount the journal"
    mount --bind "$root/sys" /sys || fail "can'\''t mount /sys"
    mount --bind "$root/proc/cmdline" /proc/cmdline || fail "can'\''t mount /proc/cmdline"

    # Make sure every fake really is in place before anything runs.
    [[ $(stat -Lc %i /dev/log) == "$(stat -c %i "$work/log.sock")" ]] \
        || fail "/dev/log isn'\''t ours"
    [[ $(stat -c %i /sys) == "$(stat -c %i "$root/sys")" && -e /sys/.egpuctl-fake ]] \
        || fail "/sys isn'\''t the fake"
    [[ $(stat -c %i /proc/cmdline) == "$(stat -c %i "$root/proc/cmdline")" ]] \
        || fail "/proc/cmdline isn'\''t the fake"

    "$@"
    rc=$?
    python3 -I -B "$here/listener.py" --stop "$work"
    wait "$listener"
    exit "$rc"
' bash "$here" "$root" "$work" "$out" "$@"
