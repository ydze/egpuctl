#!/usr/bin/env bash
# run.sh ROOT OUT COMMAND [ARGS...]
#
# Runs COMMAND in a private user and mount namespace (unshare --map-root-user --mount) on a
# fake system: ROOT/run is mounted over /run, ROOT/sys over /sys, ROOT/proc/cmdline over
# /proc/cmdline, ROOT/dev/kmsg over /dev/kmsg, the kernel log, the folders prepare and undo
# change (ROOT/etc/modprobe.d, ROOT/etc/default, ROOT/etc/systemd/system, ROOT/etc/udev/rules.d,
# ROOT/usr/local/sbin and ROOT/boot) over the real ones, and each fake program ROOT/usr/bin/NAME
# over /usr/bin/NAME (see fakesys.py).
# /dev/log leads to listener.py instead of the journal, so every syslog() message lands in OUT,
# one JSON string per line. With ROOT/hardware.json, hardware.py simulates the hardware, serving
# /sys/devices/pci0000:00 from the start to the end of COMMAND. Nothing real is read, written or
# run. If any fake isn't in place, COMMAND doesn't run and run.sh exits with 125. Otherwise it
# exits with COMMAND's exit code. Its scratch folder goes in /tmp (in $TMPDIR, if set).
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
root=$(readlink -f "$1")
out=$(readlink -f "$2")
shift 2

# Mounted over the real folder of the same name, in this order: /run first, as /dev/log leads
# into it, to an empty file the fake /run has for the socket.
folders=(run sys etc/modprobe.d etc/default etc/systemd/system etc/udev/rules.d usr/local/sbin
         boot)
for folder in "${folders[@]}" usr/bin; do
    if [[ ! -d $root/$folder || -L $root/$folder ]]; then
        echo "run.sh: $root is not a fake system: no folder $folder" >&2
        exit 125
    fi
done
if [[ ! -e $root/sys/.egpuctl-fake || ! -f $root/proc/cmdline || ! -e $root/dev/kmsg
      || -d $root/dev/kmsg ]]; then
    echo "run.sh: $root is not a fake system" >&2
    exit 125
fi
work=$(mktemp -d -t egpuctl-fakesystem.XXXXXX)
trap 'rm -rf "$work"' EXIT
: > "$out"

unshare --map-root-user --mount bash -uo pipefail -c '
    here=$1 root=$2 work=$3 out=$4
    read -ra folders <<< "$5"
    shift 5
    fail() { echo "run.sh: $1" >&2; kill $(jobs -p) 2> /dev/null; exit 125; }

    python3 -I -B "$here/listener.py" "$work" "$out" &
    listener=$!
    for _ in $(seq 200); do [[ -S $work/log.sock ]] && break; sleep 0.01; done
    mount --bind "$root/run" /run || fail "can'\''t mount /run"
    mount --bind "$work/log.sock" "$(readlink -f /dev/log)" || fail "can'\''t mount the journal"
    for folder in "${folders[@]:1}"; do   # the others, after /run
        mount --bind "$root/$folder" "/$folder" || fail "can'\''t mount /$folder"
    done
    mount --bind "$root/proc/cmdline" /proc/cmdline || fail "can'\''t mount /proc/cmdline"
    mount --bind "$root/dev/kmsg" /dev/kmsg || fail "can'\''t mount /dev/kmsg"
    # A link such as /usr/bin/modprobe -> kmod is followed: the fake stands in for kmod too.
    fakes=("$root"/usr/bin/*)
    for fake in "${fakes[@]}"; do
        mount --bind "$fake" "/usr/bin/${fake##*/}" || fail "can'\''t mount the fake ${fake##*/}"
    done

    # Make sure every fake really is in place before anything runs: the same file system and
    # the same inode.
    [[ $(stat -Lc %d:%i /dev/log) == "$(stat -c %d:%i "$work/log.sock")" ]] \
        || fail "/dev/log isn'\''t ours"
    for folder in "${folders[@]}"; do
        [[ $(stat -c %d:%i "/$folder") == "$(stat -c %d:%i "$root/$folder")" ]] \
            || fail "/$folder isn'\''t the fake"
    done
    [[ -e /sys/.egpuctl-fake ]] || fail "/sys isn'\''t the fake"
    [[ $(stat -c %d:%i /proc/cmdline) == "$(stat -c %d:%i "$root/proc/cmdline")" ]] \
        || fail "/proc/cmdline isn'\''t the fake"
    [[ $(stat -c %d:%i /dev/kmsg) == "$(stat -c %d:%i "$root/dev/kmsg")" ]] \
        || fail "/dev/kmsg isn'\''t the fake"
    real=("${fakes[@]/#"$root"/}")   # /usr/bin/NAME for each ROOT/usr/bin/NAME
    [[ $(stat -Lc %d:%i "${real[@]}") == "$(stat -c %d:%i "${fakes[@]}")" ]] \
        || fail "a program in /usr/bin isn'\''t its fake"

    # The hardware simulator serves /sys/devices/pci0000:00 through FUSE, over the fake /sys.
    hardware=
    if [[ -e $root/hardware.json ]]; then
        python3 -I -B "$here/hardware.py" "$root" "$work" &
        hardware=$!
        for _ in $(seq 500); do [[ -e $work/hardware.ready ]] && break; sleep 0.01; done
        [[ -e $work/hardware.ready ]] || fail "the hardware simulator didn'\''t start"
        [[ $(stat -c %d /sys/devices/pci0000:00) \
           != "$(stat -c %d "$root/sys/devices/pci0000:00")" ]] \
            || fail "/sys/devices/pci0000:00 isn'\''t the simulator'\''s"
    fi

    "$@"
    rc=$?
    if [[ -n $hardware ]]; then
        kill -TERM "$hardware"
        wait "$hardware"
    fi
    python3 -I -B "$here/listener.py" --stop "$work"
    wait "$listener"
    exit "$rc"
' bash "$here" "$root" "$work" "$out" "${folders[*]}" "$@"
