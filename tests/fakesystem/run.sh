#!/usr/bin/env bash
# run.sh ROOT OUT COMMAND [ARGS...]
#
# Runs COMMAND in a private user and mount namespace (unshare --map-root-user --mount) on a
# fake system: ROOT/sys is mounted over /sys, ROOT/proc/cmdline over /proc/cmdline, ROOT/run
# over /run, ROOT/etc/modprobe.d over /etc/modprobe.d, and each fake program ROOT/usr/bin/NAME
# over /usr/bin/NAME (see fakesys.py). /dev/log leads to listener.py instead of the journal, so
# every syslog() message lands in OUT, one JSON string per line. Nothing real is read, written
# or run. If any fake isn't in place, COMMAND doesn't run and run.sh exits with 125. Otherwise
# it exits with COMMAND's exit code. Its scratch folder goes in the current directory.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
root=$(readlink -f "$1")
out=$(readlink -f "$2")
shift 2
if [[ ! -e $root/sys/.egpuctl-fake || ! -f $root/proc/cmdline || ! -d $root/usr/bin
      || ! -d $root/run || ! -d $root/etc/modprobe.d ]]; then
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
    # /run first: /dev/log leads into it, to an empty file the fake /run has for the socket.
    mount --bind "$root/run" /run || fail "can'\''t mount /run"
    mount --bind "$work/log.sock" "$(readlink -f /dev/log)" || fail "can'\''t mount the journal"
    mount --bind "$root/sys" /sys || fail "can'\''t mount /sys"
    mount --bind "$root/proc/cmdline" /proc/cmdline || fail "can'\''t mount /proc/cmdline"
    mount --bind "$root/etc/modprobe.d" /etc/modprobe.d || fail "can'\''t mount /etc/modprobe.d"
    # A link such as /usr/bin/modprobe -> kmod is followed: the fake stands in for kmod too.
    fakes=("$root"/usr/bin/*)
    for fake in "${fakes[@]}"; do
        mount --bind "$fake" "/usr/bin/${fake##*/}" || fail "can'\''t mount the fake ${fake##*/}"
    done

    # Make sure every fake really is in place before anything runs: the same file system and
    # the same inode.
    [[ $(stat -Lc %d:%i /dev/log) == "$(stat -c %d:%i "$work/log.sock")" ]] \
        || fail "/dev/log isn'\''t ours"
    [[ $(stat -c %d:%i /sys) == "$(stat -c %d:%i "$root/sys")" && -e /sys/.egpuctl-fake ]] \
        || fail "/sys isn'\''t the fake"
    [[ $(stat -c %d:%i /proc/cmdline) == "$(stat -c %d:%i "$root/proc/cmdline")" ]] \
        || fail "/proc/cmdline isn'\''t the fake"
    [[ $(stat -c %d:%i /run) == "$(stat -c %d:%i "$root/run")" ]] \
        || fail "/run isn'\''t the fake"
    [[ $(stat -c %d:%i /etc/modprobe.d) == "$(stat -c %d:%i "$root/etc/modprobe.d")" ]] \
        || fail "/etc/modprobe.d isn'\''t the fake"
    real=("${fakes[@]/#"$root"/}")   # /usr/bin/NAME for each ROOT/usr/bin/NAME
    [[ $(stat -Lc %d:%i "${real[@]}") == "$(stat -c %d:%i "${fakes[@]}")" ]] \
        || fail "a program in /usr/bin isn'\''t its fake"

    "$@"
    rc=$?
    python3 -I -B "$here/listener.py" --stop "$work"
    wait "$listener"
    exit "$rc"
' bash "$here" "$root" "$work" "$out" "$@"
