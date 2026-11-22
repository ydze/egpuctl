"""check_cli.py EGPUCTL DESIGN_MD: egpuctl as the user and the tray see it.

Help, version, unknown commands, install, the commands not written yet, grammar errors on the
terminal and as JSON, the journal, the programs called (a failure syncs the journal, as v4's
flush_logs() does), and R2 (a reader that went away). Every run goes through the fake journal
and the fake programs. egpuctl is started only with help, version, status, install and unknown
commands, never with run, prepare, undo or uninstall first (CLAUDE.md); unit/test_args.c
covers their grammar.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check, check_json_lines, fail, finish, ok, result, run  # noqa: E402

egpuctl, design = sys.argv[1], sys.argv[2]

# The overview, as docs/DESIGN.md gives it
match = re.search(r"The general help reads:\n\n```\n(.*?)\n```",
                  open(design, encoding="utf-8").read(), re.S)
overview = (match.group(1) + "\n").encode()

SYNOPSIS = {
    "run": "sudo egpuctl run GEN CLOCKS [--dry-run] [--json] [--gpu ADDRESS] [--force]",
    "status": "sudo egpuctl status [--json] [--gpu ADDRESS]",
    "prepare": "sudo egpuctl prepare [--dry-run] [--json]",
    "undo": "sudo egpuctl undo",
    "uninstall": "sudo egpuctl undo",
    "install": "sudo egpuctl install",
    "help": "egpuctl help [COMMAND]",
    "version": "egpuctl version [--json]",
}


def logged(message):
    return [f"egpuctl user.err FAIL: {message}"]


print("== help")
for args in ([], ["help"], ["-h"], ["--help"]):
    check(" ".join(args) or "no command", [egpuctl] + args, 0, overview, calls=[])

helps = {}
for topic, synopsis in SYNOPSIS.items():
    rc, out, err, journal, calls = run([egpuctl, "help", topic])
    helps[topic] = out
    text = out.decode("ascii", "replace")
    lines = text.split("\n")[:-1]
    widest = max((len(line) for line in lines), default=0)
    problems = []
    if (rc, err, journal, calls) != (0, b"", [], []):
        problems.append(f"exit {rc}, stderr {err!r:.100}, journal {journal}, calls {calls}")
    if not lines or lines[0] != synopsis:
        problems.append(f"first line {lines[:1]}")
    if not text.endswith("\n") or text.endswith("\n\n"):
        problems.append("doesn't end with exactly one line break")
    if widest > 80:
        problems.append(f"a line of {widest} columns")
    if any(line != line.rstrip() for line in lines) or "\t" in text:
        problems.append("trailing space or a tab")
    if any(b > 0x7e for b in out):
        problems.append("not ASCII")
    if problems:
        fail(f"help {topic}", "\n".join(problems))
    else:
        ok(f"help {topic}: {len(lines)} lines, widest {widest} columns")
if helps["uninstall"] == helps["undo"]:
    ok("help uninstall = help undo")
else:
    fail("help uninstall differs from help undo")

for args, topic in ((["-h", "run"], "run"), (["--help", "prepare"], "prepare"),
                    (["help", "-h"], "help"), (["--help", "--help"], "help"),
                    (["status", "--help"], "status"), (["status", "--force", "-h"], "status"),
                    (["version", "-h"], "version"), (["version", "--json", "--help"], "version"),
                    (["install", "--help"], "install")):
    check(" ".join(args), [egpuctl] + args, 0, helps[topic], calls=[])

print("== version")
check("version", [egpuctl, "version"], 0, b"egpuctl 1.0.0-dev (interface 1)\n", calls=[])
check("version --json", [egpuctl, "version", "--json"], 0,
      result(True, "done", "egpuctl 1.0.0-dev (interface 1)", version="1.0.0-dev", interface=1),
      calls=[])

print("== unknown commands: the overview on stderr, nothing in the journal (as in v4)")
check("unknown command", [egpuctl, "frobnicate"], 1, err=overview, calls=[])
check("empty command", [egpuctl, ""], 1, err=overview, calls=[])
check("help with an unknown topic", [egpuctl, "help", "frobnicate"], 1, err=overview, calls=[])
check("--json before the command", [egpuctl, "--json", "version"], 1, err=overview, calls=[])

print("== install: its explanation, not a failure message")
synopsis_and_text = helps["install"].split(b"\n", 2)   # the synopsis, an empty line, the text
check("install", [egpuctl, "install"], 1,
      err=synopsis_and_text[2] if len(synopsis_and_text) == 3
      else b"(help install printed no text)", calls=[])

print("== commands not written yet: v4's failure line, the journal, and its sync")
message = "'status' is not written yet"
check("status", [egpuctl, "status"], 1, err=f"\n[X] {message}\n".encode(),
      journal=logged(message), calls=SYNC)
check("status --gpu ADDRESS", [egpuctl, "status", "--gpu", "0000:03:00.0"], 1,
      err=f"\n[X] {message}\n".encode(), journal=logged(message), calls=SYNC)
check("status --json", [egpuctl, "status", "--json"], 1,
      result(False, "not-written-yet", message), journal=logged(message), calls=SYNC)

print("== grammar errors on the terminal: the help, then [X], the journal and its sync")
for args, topic, message in (
        (["status", "--force"], "status", "egpuctl status doesn't take '--force'"),
        (["status", "--gpu"], "status", "--gpu needs a full PCI address, such as 0000:03:00.0"),
        (["status", "--gpu", "0000:03:00"], "status",
         "--gpu needs a full PCI address, such as 0000:03:00.0"),
        (["status", "\x1b[31mred"], "status", "egpuctl status doesn't take '?[31mred'"),
        (["status", "a" * 5000], "status", "egpuctl status doesn't take '" + "a" * 40 + "...'"),
        (["version", "extra"], "version", "egpuctl version doesn't take 'extra'"),
        (["help", "run", "extra"], "help", "egpuctl help doesn't take 'extra'"),
        (["help", "--json"], "help", "egpuctl help doesn't take '--json'"),
        (["install", "4"], "install", "egpuctl install doesn't take '4'")):
    check(" ".join(args)[:40], [egpuctl] + args, 1,
          err=helps[topic] + f"\n[X] {message}\n".encode(), journal=logged(message), calls=SYNC)

print("== grammar errors with --json: only the result line, the journal and its sync")
for args, message in (
        (["status", "--json", "--force"], "egpuctl status doesn't take '--force'"),
        (["status", "--force", "--json"], "egpuctl status doesn't take '--force'"),
        (["status", "--json", "--gpu"], "--gpu needs a full PCI address, such as 0000:03:00.0"),
        (["version", "--json", "--json"], "--json is given twice"),
        (["version", "--json", "extra"], "egpuctl version doesn't take 'extra'"),
        (["status", "--json", 'a"b\\c'], "egpuctl status doesn't take 'a\"b\\c'")):
    check(" ".join(args), [egpuctl] + args, 1, result(False, "bad-arguments", message),
          journal=logged(message), calls=SYNC)
for args in (["version", "--json"], ["status", "--json"], ["status", "--json", "--force"]):
    check_json_lines(" ".join(args), run([egpuctl] + args)[1])

print("== R2: nobody reads stdout; egpuctl isn't killed by SIGPIPE, and still logs and syncs")
for args, want_rc, want_journal, want_calls in (
        (["help"], 0, [], []),
        (["version", "--json"], 0, [], []),
        (["status", "--json"], 1, logged("'status' is not written yet"), SYNC)):
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl] + args, stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (want_rc, b"", want_journal, want_calls):
        ok(f"{' '.join(args)} into a closed pipe: exit {rc}, journal and calls as expected")
    else:
        fail(f"{' '.join(args)} into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
