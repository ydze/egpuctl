#!/usr/bin/env bash
# run.sh OUT COMMAND [ARGS...]
#
# Runs COMMAND in a private user and mount namespace (unshare --map-root-user --mount) where
# /dev/log leads to listener.py instead of the journal. Every syslog() message COMMAND sends
# lands in OUT, one JSON string per line; the real journal gets nothing. If the socket isn't
# in place, COMMAND doesn't run. Exits with COMMAND's exit code. The scratch folder goes in
# the current directory.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
out=$(readlink -f "$1")
shift
work=$(mktemp -d "$PWD/fakejournal.XXXXXX")
trap 'rm -rf "$work"' EXIT
: > "$out"

unshare --map-root-user --mount bash -euo pipefail -c '
    here=$1 work=$2 out=$3
    shift 3
    python3 -I "$here/listener.py" "$work" "$out" &
    listener=$!
    for _ in $(seq 200); do [[ -S $work/log.sock ]] && break; sleep 0.01; done
    mount --bind "$work/log.sock" "$(readlink -f /dev/log)"
    # Make sure /dev/log really is ours before anything may log.
    [[ $(stat -Lc %i /dev/log) == "$(stat -c %i "$work/log.sock")" ]]
    set +e
    "$@"
    rc=$?
    python3 -I "$here/listener.py" --stop "$work"
    wait "$listener"
    exit "$rc"
' bash "$here" "$work" "$out" "$@"
