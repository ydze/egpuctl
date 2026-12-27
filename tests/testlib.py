"""What the Python checks share: running a program on the fake system, and reporting each check.

It runs a command on a fake system through run.sh and gives back its exit code, its output,
what it sent to the journal and the programs it called; it compares them with what a check
expects, and prints each check as "ok" or "FAIL", then a last line that sums up. It is needed
so that every check runs and reports the same way, and none reads the real journal or runs a
real program. Every tests/check_*.py script imports it.

The journal is given as "TAG FACILITY.SEVERITY TEXT" strings, such as "egpuctl user.err FAIL:
...", and each program called as a tuple (name, arguments), such as ("journalctl", ["--sync"]).

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import re
import subprocess
import sys
import tempfile

# The folder this file is in, tests/.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fakesystem"))
# fakesys is in tests/fakesystem, which the line above puts on the path.
import fakesys

# The script that runs a command in the test's namespace, on a fake system.
RUN = os.path.join(HERE, "fakesystem", "run.sh")

# syslog's severities, by their number: the low three bits of a message's priority.
SEVERITY = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]

# The programs egpuctl runs to get the journal onto the disk, such as when it fails: (name,
# arguments).
SYNC = [("journalctl", ["--sync"]), ("sync", [])]

# What glibc's syslog() sends: "<PRI>Mmm dd hh:mm:ss TAG[PID]: TEXT".
SYSLOG = re.compile(r"<(\d+)>\w{3} [ \d]\d \d\d:\d\d:\d\d ([^\[: ]+)(?:\[\d+\])?: (.*)", re.S)

# How many checks have failed so far.
failures = 0


def ok(what):
    """Prints a check that passed.

    It is needed so that each check shows on its line. It is used for every check that passes.

    Args:
        what: the check, as one line.
    """
    print(f"  ok    {what}")


def fail(what, detail=""):
    """Prints a check that failed, with what went wrong, and counts it.

    It is needed so that a failure shows what was got and what was wanted. It is used for every
    check that fails.

    Args:
        what: the check, as one line.
        detail: what went wrong, on as many lines as it needs, each printed indented.
    """
    global failures
    failures += 1
    print(f"  FAIL  {what}")
    for line in detail.splitlines():
        print("          " + line)


def finish():
    """Prints the last line, and exits with 1 if any check failed, else with 0.

    It is needed so that CTest sees the result in the exit code. It runs once, at the end of
    each script.
    """
    print("All checks passed." if failures == 0 else f"{failures} check(s) FAILED.")
    sys.exit(1 if failures else 0)


def run(command, root=None, stdout=subprocess.PIPE):
    """Runs a command on a fake system, through run.sh, and gives back what it did.

    The calls recorded before are forgotten first, so those given back are the command's own. A
    journal that couldn't be read, or a message that isn't syslog's, shows as a line of its own
    in the journal, so the check fails on it. It is needed for every run of egpuctl in the
    checks. It is used by check() and by the checks that compare more than it does.

    Args:
        command: the command and its arguments.
        root: the fake system's root (fakesys.py), or None for an empty one.
        stdout: where its stdout goes, as subprocess.run() takes it: by default it is given
            back.

    Returns:
        A tuple (exit code, stdout, stderr, journal, calls): stdout and stderr as bytes, the
        journal as a list of strings and the calls as a list of tuples (name, arguments).
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        if root is None:
            root = fakesys.FakeSystem(os.path.join(tmp, "root")).root
        fakesys.forget_calls(root)
        log = os.path.join(tmp, "journal.log")
        p = subprocess.run(["bash", RUN, root, log] + command, stdout=stdout, stderr=subprocess.PIPE, cwd=tmp)
        journal = []
        if not os.path.exists(log):
            journal.append("NO JOURNAL: run.sh failed")
        else:
            with open(log, encoding="utf-8") as f:
                for line in f:
                    raw = json.loads(line)
                    m = SYSLOG.fullmatch(raw)
                    if m is None:
                        journal.append("UNPARSED " + raw)
                        continue
                    pri = int(m.group(1))
                    facility = "user" if pri >> 3 == 1 else str(pri >> 3)
                    journal.append(f"{m.group(2)} {facility}.{SEVERITY[pri & 7]} {m.group(3)}")
        calls = [(call.name, call.args) for call in fakesys.calls(root)]
    return p.returncode, p.stdout or b"", p.stderr, journal, calls


def check(name, command, rc, out=b"", err=b"", journal=(), root=None, calls=None):
    """Runs a command and checks exactly its exit code, stdout, stderr and journal.

    It checks the programs the command called too, unless calls is None. Each part that differs
    is shown, what was got and what was wanted. It is needed for the checks that know every byte
    a run must give. It is used by most of the checks.

    Args:
        name: the check, as one line.
        command: the command and its arguments.
        rc: the exit code it must give.
        out: its stdout, as bytes.
        err: its stderr, as bytes.
        journal: its journal, as run() gives it.
        root: the fake system's root, or None for an empty one.
        calls: the programs it must call, as run() gives them, or None not to check them.
    """
    labels = ["exit", "stdout", "stderr", "journal", "calls"]
    got = list(run(command, root))
    want = [rc, out, err, list(journal), calls]
    if calls is None:
        del labels[-1], got[-1], want[-1]
    if got == want:
        ok(f"{name}: exit {rc}, {', '.join(labels[1:])} exact")
        return
    detail = []
    for label, g, w in zip(labels, got, want):
        if g != w:
            detail.append(f"{label}: got  {g!r:.400}")
            detail.append(f"{label}: want {w!r:.400}")
    fail(name, "\n".join(detail))


def check_json_lines(name, data):
    """Checks that output is egpuctl's JSON lines, each valid and in order.

    Every line is one JSON object that starts with "v":1 and its event, with that event's
    members next, and the result line comes last. It is needed for every run with --json (R5).
    It is used by the checks of the commands' JSON.

    Args:
        name: the check, as one line.
        data: the output, as bytes.
    """
    lines = data.decode("ascii").splitlines()
    members = {
        "step": ["n", "total", "title"],
        "info": ["text"],
        "warn": ["text"],
        "result": ["ok", "code", "text"],
    }
    problems = []
    for i, line in enumerate(lines):
        obj = json.loads(line)
        keys = list(obj)
        if keys[:2] != ["v", "event"] or obj["v"] != 1:
            problems.append(f"line {i}: starts with {keys[:2]}")
            continue
        need = members.get(obj["event"])
        if need is None or keys[2:2 + len(need)] != need:
            problems.append(f"line {i}: event {obj['event']} with members {keys}")
        if obj["event"] == "result" and i != len(lines) - 1:
            problems.append(f"line {i}: a result line that isn't the last")
    if not lines or json.loads(lines[-1]).get("event") != "result":
        problems.append("the last line isn't the result")
    if problems:
        fail(f"{name}: JSON lines", "\n".join(problems))
    else:
        ok(f"{name}: {len(lines)} JSON line(s), each valid and in order")


def result(ok_, code, text, **extra):
    """Makes the result line egpuctl prints with --json, byte for byte.

    It is needed so that a check knows exactly the line a run must end with. It is used by the
    checks of the commands' JSON.

    Args:
        ok_: whether the command succeeded.
        code: its result code.
        text: its text.
        **extra: members after those, such as data.

    Returns:
        The line, as bytes, with its line break.
    """
    obj = {"v": 1, "event": "result", "ok": ok_, "code": code, "text": text, **extra}
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()
