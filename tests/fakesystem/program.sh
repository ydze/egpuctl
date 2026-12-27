# What every fake program does: it records its call, then runs the test's script for it.
#
# It records the call in ROOT/calls/N, N counting up from 0: the fake's name, the path it was
# started as, its arguments, environment and folder, its open files, its blocked and ignored
# signals, and its process, group and session IDs. Where the hardware simulator runs
# (hardware.py), the call also goes into the timeline. Then it runs ROOT/programs/NAME.sh, the
# test's script for it, if there is one. It is needed so that a test sees each program egpuctl
# runs exactly as egpuctl started it, and decides what the program does, while no real one runs
# (S4, R1). Each fake (FakeSystem.add_program() in fakesys.py) is a small script that run.sh
# mounts over the real program; it sets fake_root and fake_name, then sources this file, so it
# runs as each fake program starts, in the test's namespace.
#
# The signals and open files recorded are those of bash itself, not of a program it starts, so they
# are what the caller set up, apart from two changes bash makes as it starts: it ignores SIGQUIT,
# and it never blocks SIGCHLD. Its own commands and its script's come from /usr/bin, whatever PATH
# its caller has.
#
# modprobe's dry run, --show-depends, is answered separately: by the test's
# ROOT/programs/modprobe-show-depends.sh if there is one, else by kmod.py, which works out what
# kmod would print from the fake system's configuration. So a test's modprobe.sh sees only the
# loads.
#
# Exits with 0, unless the test's script or kmod.py exits otherwise, or with 125 if it can't record
# the call.
#
# Author: Claude Code (Anthropic)
# Reviewer: Yuriy Dzera

PATH=/usr/bin
calls=$fake_root/calls
[[ -d $calls ]] || { echo "fake $fake_name: no $calls" >&2; exit 125; }
n=0
until mkdir "$calls/$n" 2>/dev/null; do
    n=$((n + 1))
    ((n < 10000)) || { echo "fake $fake_name: can't record the call" >&2; exit 125; }
done
call=$calls/$n

# /proc/self is bash itself here: this loop and these redirections run without a new process.
while IFS=$'\t' read -r key value; do
    case $key in
        SigBlk: | SigIgn:) printf '%s %s\n' "$key" "$value" ;;
    esac
done < /proc/self/status > "$call/signals"
IFS= read -r stat < /proc/self/stat
printf '%s\n' "$stat" > "$call/stat"
# Every open file, as "NUMBER TARGET" lines. find reads bash's list, so its own files aren't in it.
find "/proc/$$/fd" -mindepth 1 -maxdepth 1 -printf '%f %l\n' > "$call/fds"
printf '%s' "$fake_name" > "$call/name"
printf '%s' "$0" > "$call/path"
(($# == 0)) || printf '%s\0' "$@" > "$call/args"
cat "/proc/$$/environ" > "$call/environ"
pwd -P > "$call/cwd"

hub=/sys/devices/pci0000:00/.egpuctl-hardware
if [[ -e $hub ]]; then
    { printf 'call\0%s' "$fake_name"; (($# == 0)) || printf '\0%s' "$@"; } > "$hub"
fi

if [[ $fake_name == modprobe && ${1-} == --show-depends ]]; then
    script=$fake_root/programs/modprobe-show-depends.sh
    if [[ -f $script ]]; then
        source "$script"
        exit 0
    fi
    exec /usr/bin/python3 -I -B -S "${BASH_SOURCE[0]%/*}/kmod.py" "$fake_root" "${@:2}"
fi

script=$fake_root/programs/$fake_name.sh
if [[ -f $script ]]; then
    source "$script"
fi
exit 0
