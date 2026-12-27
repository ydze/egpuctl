"""What the Python checks share: running a program on the fake system, and reporting each check.

It runs a command on a fake system through run.sh and gives back its exit code, its output,
what it sent to the journal and the programs it called; it compares them with what a check
expects, and prints each check as "ok" or "FAIL", then a last line that sums up. A script with
many runs can have them go on side by side, and its lines still come out in the script's order.
It is needed so that every check runs and reports the same way, and none writes to the real journal
or runs a real system program. Every tests/check_*.py script imports it.

The journal is given as "TAG FACILITY.SEVERITY TEXT" strings, such as "egpuctl user.err FAIL:
...", and each program called as a tuple (name, arguments), such as ("journalctl", ["--sync"]).

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import atexit
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import traceback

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

# Held while failures changes, as runs that go on side by side can fail at the same time.
counting = threading.Lock()

# How many runs side_by_side() has going on at once.
WORKERS = min(10, os.cpu_count() or 1)

# The threads those runs go on in.
pool = concurrent.futures.ThreadPoolExecutor(WORKERS)

# What is still to print, in the script's order: lines, and for each run that side_by_side()
# started, the Future that gives its lines. While it is empty, a line prints at once.
waiting = []

# What each thread has of its own: lines, those of the run it is busy with.
own = threading.local()


def say(line):
    """Prints a line, in its place among those of the runs that go on side by side.

    A run's line joins the run's others, and any other line waits for the runs before it. It is
    needed so that the output reads the same however long each run takes. It is used for every
    line of a check.

    Args:
        line: the line.
    """
    lines = getattr(own, "lines", None)
    if lines is not None:
        lines.append(line)
    elif waiting:
        waiting.append(line)
    else:
        print(line)


def heading(what):
    """Prints the heading of a group of checks.

    It is needed in the scripts whose runs go on side by side, where print() would put it before
    the lines of the runs still going on. It is used above each group of their checks.

    Args:
        what: what the checks below it are about.
    """
    say(f"== {what}")


def side_by_side(name, function, *args):
    """Starts a run of a program, and its checks, while the script goes on.

    The function runs in a thread, so it must build a fake system of its own, and what it reads
    must not change once it is started: a function made in a loop takes the loop's variables as
    defaults of its arguments. An error in it is a check that failed, so none goes unseen. It is
    needed because most of a run's time goes to waits and to starting programs, so many runs one
    after another take far longer. It is used by the scripts with the most runs.

    Args:
        name: the run's name, for an error in the function itself.
        function: what runs the program and checks what it did, with ok(), fail() and check().
        *args: its arguments.
    """
    def job():
        """Runs the function, and gives the lines of its checks.

        It is needed so that the lines print together, in the run's place. It runs once, in one
        of the pool's threads.

        Returns:
            The lines.
        """
        own.lines = []
        try:
            function(*args)
        except Exception as e:
            fail(f"{name}: the check itself", "".join(traceback.format_exception(e)))
        return own.lines
    waiting.append(pool.submit(job))


def settle():
    """Waits for every run started so far, and prints the lines held back, in order.

    It is needed before anything that depends on what those runs did, such as a sum over them all.
    It is used there, at a script's end, and when an error ends the script early, so that the lines
    of the checks before it still show; a run that give_up() dropped has none.
    """
    while waiting:
        item = waiting.pop(0)
        if isinstance(item, str):
            print(item)
        elif not item.cancelled():
            for line in item.result():
                print(line)


def give_up(kind, error, trace):
    """Ends the script early: drops the runs not started yet, then prints the error.

    Python would otherwise finish every run first, which can take half a minute. It is needed so
    that a Ctrl+C stops the tests, not only the program that started them. Python calls it, as
    sys.excepthook, for an error that nothing caught, a Ctrl+C among them.

    Args:
        kind: the error's class.
        error: the error.
        trace: its traceback.
    """
    pool.shutdown(wait=False, cancel_futures=True)
    sys.__excepthook__(kind, error, trace)


# What Python calls for an error that nothing caught.
sys.excepthook = give_up
# An error that ends the script skips finish(), so the lines held back print here.
atexit.register(settle)


def ok(what):
    """Prints a check that passed.

    It is needed so that each check shows on its line. It is used for every check that passes.

    Args:
        what: the check, as one line.
    """
    say(f"  ok    {what}")


def fail(what, detail=""):
    """Prints a check that failed, with what went wrong, and counts it.

    It is needed so that a failure shows what was got and what was wanted. It is used for every
    check that fails.

    Args:
        what: the check, as one line.
        detail: what went wrong, on as many lines as it needs, each printed indented.
    """
    global failures
    with counting:
        failures += 1
    say(f"  FAIL  {what}")
    for line in detail.splitlines():
        say("          " + line)


def finish():
    """Prints the last line, and exits with 1 if any check failed, else with 0.

    Runs that still go on are waited for first. It is needed so that CTest sees the result in the
    exit code. It runs once, at the end of each script.
    """
    settle()
    print("All checks passed." if failures == 0 else f"{failures} check(s) FAILED.")
    sys.exit(1 if failures else 0)


def run(command, root=None, stdout=subprocess.PIPE):
    """Runs a command on a fake system, through run.sh, and gives back what it did.

    The calls recorded before are forgotten first, so those given back are the command's own. A
    journal that isn't there, or a message that isn't syslog's, shows as a line of its own in the
    journal, so the check fails on it. It is needed so that the checks start run.sh in one way; the
    harness, which reads the simulator's timeline too, and the hardening check start it themselves.
    It is used by check() and by the checks that compare more than it does.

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
    members next, and the result line comes last. It is needed for the form that every run with
    --json must give (R5). It is used by the checks of the commands' JSON.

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
