"""Checks egpuctl's command line as the user and the tray see it: help, version and its errors.

It runs egpuctl with help and version, with unknown commands (the old command names among them),
and with command lines of link, clock and system that it refuses before doing anything, and checks
exactly what each prints on the terminal and as JSON, what goes to the journal, and the programs it
calls: a failure syncs the journal, so that its messages reach the disk. It is needed because the
command line is what the user types and what the tray runs, and an error must stop egpuctl before
it reads or changes anything (S3); and because egpuctl must not be killed when nobody reads its
output (R2). It runs as CTest's test cli, in every build.

Every run goes through the fake journal and the fake programs. unit/test_args.c covers the whole
grammar; check_status.py tests status itself, check_blocks.py system, check_run.py link, and
check_clock.py clock, on fake systems.

Usage: check_cli.py EGPUCTL BUILD_MD

EGPUCTL is the egpuctl built, and BUILD_MD is docs/build.md, which holds the general help. It
prints one line per check, then a last line that sums up. Exits with 0 when every check passed,
1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check, check_json_lines, fail, finish, ok, result, run

# The egpuctl built, and docs/build.md, as CTest gives them.
egpuctl, build_md = sys.argv[1], sys.argv[2]

# The general help in docs/build.md (under texts.h), which the help must print exactly.
match = re.search(r"The general help reads:\n\n```\n(.*?)\n```", open(build_md, encoding="utf-8").read(), re.S)

# The general help, with its line break, as egpuctl prints it.
overview = (match.group(1) + "\n").encode()

# Each command's synopsis: the first line of its help.
SYNOPSIS = {
    "link": "sudo egpuctl link --lock GEN [--json] [--gpu ADDRESS] [--force]",
    "clock": "sudo egpuctl clock --lock CLOCKS [--json] [--gpu ADDRESS]",
    "status": "sudo egpuctl status [--json] [--gpu ADDRESS]",
    "system": "sudo egpuctl system --prepare [--json]",
    "help": "egpuctl help",
    "version": "egpuctl version [--json]",
}

# The failure of link without an action.
NEEDS_LINK = "egpuctl link needs --lock GEN, --unlock, --plan lock GEN or --plan unlock"

# The failure of clock without an action.
NEEDS_CLOCK = "egpuctl clock needs --lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock"

# The failure of system without an action.
NEEDS_SYSTEM = "egpuctl system needs --prepare, --restore, --plan prepare or --plan restore"

# The failure of a GEN that is missing or not one egpuctl locks at.
GEN = "GEN must be 1, 2, 3 or 4"

# The failure of a CLOCKS that is missing or unknown.
CLOCKS = "CLOCKS must be low or none"

# The failure of --gpu without a full PCI address after it.
GPU = "--gpu needs a full PCI address, such as 0000:03:00.0"


def logged(message):
    """Gives the journal of a run that fails with a message.

    A command line egpuctl refuses leaves its failure in the journal, and nothing else. It is
    needed so that each refused command line's check says only its message. It is used for every
    grammar error.

    Args:
        message: the failure's text.

    Returns:
        The journal, as testlib.run() gives it.
    """
    return [f"egpuctl user.err FAIL: {message}"]


print("== help")
for args in ([], ["help"], ["-h"], ["--help"]):
    check(" ".join(args) or "no command", [egpuctl] + args, 0, overview, calls=[])

# Each command's help, as it prints it, by command.
helps = {}
for topic, synopsis in SYNOPSIS.items():
    rc, out, err, journal, calls = run([egpuctl, topic, "help"])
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
        fail(f"{topic} help", "\n".join(problems))
    else:
        ok(f"{topic} help: {len(lines)} lines, widest {widest} columns")
if any(helps[topic] == overview for topic in helps):
    fail("a command's help is the overview")

# -h and --help as help; help anywhere after the command, whatever else is there
for args, topic in (
    (["link", "-h"], "link"),
    (["link", "--help"], "link"),
    (["link", "--lock", "9", "--bogus", "help"], "link"),
    (["link", "--plan", "-h"], "link"),
    (["clock", "help"], "clock"),
    (["clock", "--lock", "p0", "-h"], "clock"),
    (["clock", "--plan", "--help"], "clock"),
    (["system", "--prepare", "--restore", "--help"], "system"),
    (["system", "--plan", "help"], "system"),
    (["status", "--help"], "status"),
    (["status", "--force", "-h"], "status"),
    (["version", "-h"], "version"),
    (["version", "--json", "--help"], "version"),
    (["help", "help"], "help"),
    (["help", "-h"], "help"),
    (["--help", "--help"], "help"),
    (["-h", "help"], "help"),
    (["help", "link", "help"], "help"),
):
    check(" ".join(args), [egpuctl] + args, 0, helps[topic], calls=[])

print("== version")
check("version", [egpuctl, "version"], 0, b"egpuctl 1.0.0-dev (interface 1)\n", calls=[])
check("version --json", [egpuctl, "version", "--json"], 0, result(True, "done", "egpuctl 1.0.0-dev (interface 1)", version="1.0.0-dev", interface=1), calls=[])

print("== unknown commands: the overview on stderr, nothing in the journal, as no command ran")
check("unknown command", [egpuctl, "frobnicate"], 1, err=overview, calls=[])
check("empty command", [egpuctl, ""], 1, err=overview, calls=[])
check("--json before the command", [egpuctl, "--json", "version"], 1, err=overview, calls=[])
check("--plan before the command", [egpuctl, "--plan", "lock", "4"], 1, err=overview, calls=[])
# The old command names, which the user typed before the command line of Dec 3 and may still
# type: each is an unknown command, which runs nothing.
for args in (
    ["run", "4", "none"],
    ["run", "4", "none", "--dry-run"],
    ["prepare"],
    ["prepare", "--json"],
    ["undo"],
    ["uninstall"],
    ["install"],
    ["lock", "4"],
):
    check(" ".join(args), [egpuctl] + args, 1, err=overview, calls=[])

print("== grammar errors on the terminal: the help, then [X], the journal and its sync")
for args, topic, message in (
    (["status", "--force"], "status", "egpuctl status doesn't take '--force'"),
    (["status", "--gpu"], "status", GPU),
    (["status", "--gpu", "0000:03:00"], "status", GPU),
    (["status", "--lock", "4"], "status", "egpuctl status doesn't take '--lock'"),
    (["status", "\x1b[31mred"], "status", "egpuctl status doesn't take '?[31mred'"),
    (["status", "a" * 5000], "status", "egpuctl status doesn't take '" + "a" * 40 + "...'"),
    (["version", "extra"], "version", "egpuctl version doesn't take 'extra'"),
    (["help", "link"], "help", "egpuctl help doesn't take 'link'"),
    (["help", "frobnicate"], "help", "egpuctl help doesn't take 'frobnicate'"),
    (["help", "--json"], "help", "egpuctl help doesn't take '--json'"),
    (["link"], "link", NEEDS_LINK),
    (["link", "--force", "--gpu", "0000:03:00.0"], "link", NEEDS_LINK),
    (["link", "--lock"], "link", GEN),
    (["link", "--lock", "5"], "link", GEN),
    (["link", "--lock", "4", "none"], "link", "egpuctl link doesn't take 'none'"),
    (["link", "4"], "link", "egpuctl link doesn't take '4'"),
    (["link", "--lock", "4", "--dry-run"], "link", "egpuctl link doesn't take '--dry-run'"),
    (["link", "--unlock", "4"], "link", "egpuctl link doesn't take '4'"),
    (["link", "--lock", "4", "--lock", "3"], "link", "--lock is given twice"),
    (["link", "--unlock", "--unlock"], "link", "--unlock is given twice"),
    (["link", "--lock", "4", "--plan", "lock", "4"], "link", "egpuctl link takes one action at a time, not both --lock and --plan"),
    (["link", "--lock", "4", "--unlock"], "link", "egpuctl link takes one action at a time, not both --lock and --unlock"),
    (["link", "--unlock", "--plan", "unlock"], "link", "egpuctl link takes one action at a time, not both --unlock and --plan"),
    (["link", "--plan"], "link", "--plan needs what to plan after it: lock or unlock"),
    (["link", "--plan", "prepare"], "link", "--plan needs what to plan after it: lock or unlock"),
    (["link", "--plan", "--unlock"], "link", "--plan needs what to plan after it: lock or unlock"),
    (["link", "--plan", "lock", "0"], "link", GEN),
    (["link", "--plan", "unlock", "4"], "link", "egpuctl link doesn't take '4'"),
    (["link", "--unlock", "--dry-run"], "link", "egpuctl link doesn't take '--dry-run'"),
    (["link", "--unlock", "--gpu", "3:00.0"], "link", GPU),
    (["link", "--lock", "4", "--gpu", "03:00.0"], "link", GPU),
    (["clock"], "clock", NEEDS_CLOCK),
    (["clock", "--gpu", "0000:03:00.0"], "clock", NEEDS_CLOCK),
    (["clock", "--lock"], "clock", CLOCKS),
    (["clock", "--lock", "p0"], "clock", CLOCKS),
    (["clock", "--lock", "LOW"], "clock", CLOCKS),
    (["clock", "--lock", "4"], "clock", CLOCKS),
    (["clock", "low"], "clock", "egpuctl clock doesn't take 'low'"),
    (["clock", "--unlock", "none"], "clock", "egpuctl clock doesn't take 'none'"),
    (["clock", "--lock", "low", "--force"], "clock", "egpuctl clock doesn't take '--force'"),
    (["clock", "--lock", "low", "--unlock"], "clock", "egpuctl clock takes one action at a time, not both --lock and --unlock"),
    (["clock", "--unlock", "--unlock"], "clock", "--unlock is given twice"),
    (["clock", "--plan"], "clock", "--plan needs what to plan after it: lock or unlock"),
    (["clock", "--plan", "--unlock"], "clock", "--plan needs what to plan after it: lock or unlock"),
    (["clock", "--plan", "lock"], "clock", CLOCKS),
    (["clock", "--plan", "lock", "p0"], "clock", CLOCKS),
    (["clock", "--plan", "unlock", "--lock", "low"], "clock", "egpuctl clock takes one action at a time, not both --plan and --lock"),
    (["clock", "--unlock", "--gpu", "0000:3:00.0"], "clock", GPU),
    (["link", "--lock", "low"], "link", GEN),
    (["link", "--plan", "restore"], "link", "--plan needs what to plan after it: lock or unlock"),
    (["system"], "system", NEEDS_SYSTEM),
    (["system", "prepare"], "system", "egpuctl system doesn't take 'prepare'"),
    (["system", "--undo"], "system", "egpuctl system doesn't take '--undo'"),
    (["system", "--prepare", "--restore"], "system", "egpuctl system takes one action at a time, not both --prepare and --restore"),
    (["system", "--plan", "restore", "--prepare"], "system", "egpuctl system takes one action at a time, not both --plan and --prepare"),
    (["system", "--prepare", "--prepare"], "system", "--prepare is given twice"),
    (["system", "--plan"], "system", "--plan needs what to plan after it: prepare or restore"),
    (["system", "--plan", "lock"], "system", "--plan needs what to plan after it: prepare or restore"),
    (["system", "--restore", "--gpu", "0000:03:00.0"], "system", "egpuctl system doesn't take '--gpu'"),
    (["system", "--prepare", "--force"], "system", "egpuctl system doesn't take '--force'"),
):
    check(" ".join(args)[:40], [egpuctl] + args, 1, err=helps[topic] + f"\n[X] {message}\n".encode(), journal=logged(message), calls=SYNC)

print("== grammar errors with --json: only the result line, the journal and its sync")
for args, message in (
    (["status", "--json", "--force"], "egpuctl status doesn't take '--force'"),
    (["status", "--force", "--json"], "egpuctl status doesn't take '--force'"),
    (["status", "--json", "--gpu"], GPU),
    (["version", "--json", "--json"], "--json is given twice"),
    (["version", "--json", "extra"], "egpuctl version doesn't take 'extra'"),
    (["status", "--json", 'a"b\\c'], "egpuctl status doesn't take 'a\"b\\c'"),
    (["link", "--json"], NEEDS_LINK),
    (["link", "--lock", "9", "--json"], GEN),
    (["link", "--json", "--plan", "lock", "4", "--lock", "4"], "egpuctl link takes one action at a time, not both --plan and --lock"),
    (["link", "--lock", "4", "--json", "--gpu"], GPU),
    (["link", "--json", "--unlock", "--lock", "4"], "egpuctl link takes one action at a time, not both --unlock and --lock"),
    (["link", "--unlock", "--json", "none"], "egpuctl link doesn't take 'none'"),
    (["clock", "--json"], NEEDS_CLOCK),
    (["clock", "--lock", "high", "--json"], CLOCKS),
    (["clock", "--json", "--plan", "unlock", "--unlock"], "egpuctl clock takes one action at a time, not both --plan and --unlock"),
    (["clock", "--unlock", "--json", "--force"], "egpuctl clock doesn't take '--force'"),
    (["system", "--json"], NEEDS_SYSTEM),
    (["system", "--plan", "undo", "--json"], "--plan needs what to plan after it: prepare or restore"),
    (["system", "--json", "--restore", "--json"], "--json is given twice"),
    (["system", "--restore", "--json", "--prepare"], "egpuctl system takes one action at a time, not both --restore and --prepare"),
):
    check(" ".join(args), [egpuctl] + args, 1, result(False, "bad-arguments", message), journal=logged(message), calls=SYNC)
for args in (
    ["version", "--json"],
    ["status", "--json"],
    ["status", "--json", "--force"],
    ["link", "--json"],
    ["clock", "--json", "--lock"],
    ["system", "--json", "--plan"],
):
    check_json_lines(" ".join(args), run([egpuctl] + args)[1])

print("== R2: nobody reads stdout; egpuctl isn't killed by SIGPIPE (check_status.py: status)")
for args, want_rc, want_journal, want_calls in (
    (["help"], 0, [], []),
    (["link", "help"], 0, [], []),
    (["clock", "help"], 0, [], []),
    (["version", "--json"], 0, [], []),
):
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl] + args, stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (want_rc, b"", want_journal, want_calls):
        ok(f"{' '.join(args)} into a closed pipe: exit {rc}, journal and calls as expected")
    else:
        fail(f"{' '.join(args)} into a closed pipe", f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
