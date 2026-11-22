"""What the Python checks share: running a program on the fake system, comparing what it
printed and logged, and reporting each check as "ok" or "FAIL"."""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fakesystem"))
import fakesys  # noqa: E402

RUN = os.path.join(HERE, "fakesystem", "run.sh")
SEVERITY = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]
# What glibc's syslog() sends: "<PRI>Mmm dd hh:mm:ss TAG[PID]: TEXT"
SYSLOG = re.compile(r"<(\d+)>\w{3} [ \d]\d \d\d:\d\d:\d\d ([^\[: ]+)(?:\[\d+\])?: (.*)", re.S)

failures = 0


def ok(what):
    print(f"  ok    {what}")


def fail(what, detail=""):
    global failures
    failures += 1
    print(f"  FAIL  {what}")
    for line in detail.splitlines():
        print("          " + line)


def finish():
    print("All checks passed." if failures == 0 else f"{failures} check(s) FAILED.")
    sys.exit(1 if failures else 0)


def run(command, root=None, stdout=subprocess.PIPE):
    """Runs COMMAND on the fake system in folder ROOT (see fakesys.py), or on an empty one.
    Returns (exit code, stdout, stderr, journal), the journal as a list of
    "TAG FACILITY.SEVERITY TEXT" strings, such as "egpuctl user.err FAIL: ..."."""
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
        if root is None:
            root = fakesys.FakeSystem(os.path.join(tmp, "root")).root
        log = os.path.join(tmp, "journal.log")
        p = subprocess.run(["bash", RUN, root, log] + command, stdout=stdout,
                           stderr=subprocess.PIPE, cwd=tmp)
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
    return p.returncode, p.stdout or b"", p.stderr, journal


def check(name, command, rc, out=b"", err=b"", journal=(), root=None):
    """Runs COMMAND and expects exactly this exit code, stdout, stderr and journal."""
    got = run(command, root)
    want = (rc, out, err, list(journal))
    if got == want:
        ok(f"{name}: exit {rc}, stdout, stderr and journal exact")
        return
    detail = []
    for label, g, w in zip(("exit", "stdout", "stderr", "journal"), got, want):
        if g != w:
            detail.append(f"{label}: got  {g!r:.400}")
            detail.append(f"{label}: want {w!r:.400}")
    fail(name, "\n".join(detail))


def check_json_lines(name, data):
    """Every line is one JSON object that starts with "v":1 and its event, with that event's
    members next, and the result line comes last."""
    lines = data.decode("ascii").splitlines()
    members = {"step": ["n", "total", "title"], "info": ["text"], "warn": ["text"],
               "result": ["ok", "code", "text"]}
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
    """The result line egpuctl prints with --json, byte for byte"""
    obj = {"v": 1, "event": "result", "ok": ok_, "code": code, "text": text, **extra}
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()
