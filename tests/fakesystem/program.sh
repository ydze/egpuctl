# program.sh - what every fake program does. Each fake (fakesys.py, add_program) is a small
# script that run.sh mounts over the real program; it sets fake_root and fake_name, then
# sources this file.
#
# First it records the call in ROOT/calls/N, N counting up from 0: the fake's name, the path it
# was started as, its arguments, environment and folder, its open files, its blocked and ignored
# signals, and its process, group and session IDs. Signals and files are read before bash
# starts anything, so they are what the caller set up, apart from two changes bash makes as it
# starts: it ignores SIGQUIT, and it never blocks SIGCHLD. Where the hardware simulator runs
# (hardware.py), the call also goes into the timeline. Then it runs ROOT/programs/NAME.sh, the
# test's script for it, if there is one, and exits with 0 unless that script exits. Its own
# commands and its script's come from /usr/bin, whatever PATH its caller has.
#
# modprobe --show-depends, a dry run, is answered apart (since step 17): by the test's
# ROOT/programs/modprobe-show-depends.sh if there is one, else by kmod.py, which works out what
# kmod would print from the fake system's configuration. So a test's modprobe.sh sees only the
# loads.

PATH=/usr/bin
calls=$fake_root/calls
[[ -d $calls ]] || { echo "fake $fake_name: no $calls" >&2; exit 125; }
n=0
until mkdir "$calls/$n" 2>/dev/null; do
    n=$((n + 1))
    ((n < 10000)) || { echo "fake $fake_name: can't record the call" >&2; exit 125; }
done
call=$calls/$n

# /proc/self is bash itself here: these loops and redirections run without a new process.
while IFS=$'\t' read -r key value; do
    case $key in
        SigBlk: | SigIgn:) printf '%s %s\n' "$key" "$value" ;;
    esac
done < /proc/self/status > "$call/signals"
IFS= read -r stat < /proc/self/stat
printf '%s\n' "$stat" > "$call/stat"
# Every open file, as "NUMBER TARGET" lines. find reads bash's list, so it isn't in it itself.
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
