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
check_clock.py clock, on fake systems. The helps and the failures are texts.py's; the general
help in docs/build.md must be texts.py's too.

Usage: check_cli.py EGPUCTL BUILD_MD

EGPUCTL is the egpuctl built, and BUILD_MD is docs/build.md, which shows the general help. It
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
# texts too: the texts egpuctl shows, as the tests expect them.
import texts

# The egpuctl built, and docs/build.md, as CTest gives them.
egpuctl, build_md = sys.argv[1], sys.argv[2]

# The general help, with its line break, as egpuctl prints it.
overview = (texts.HELP + "\n").encode()

# Each command's help, by command.
HELPS = {
    "link": texts.HELP_LINK,
    "clock": texts.HELP_CLOCK,
    "status": texts.HELP_STATUS,
    "system": texts.HELP_SYSTEM,
    "help": texts.HELP_HELP,
    "version": texts.HELP_VERSION,
}

# What each command plans, as --plan's failure names it, by command.
PLANS = {
    "link": texts.ARGS_PLANS_LINK,
    "clock": texts.ARGS_PLANS_CLOCK,
    "system": texts.ARGS_PLANS_SYSTEM,
}

# The failure of link without an action.
NEEDS_LINK = texts.ARGS_NO_ACTION.format(command="link", needs=texts.ARGS_NEEDS_LINK)

# The failure of clock without an action.
NEEDS_CLOCK = texts.ARGS_NO_ACTION.format(command="clock", needs=texts.ARGS_NEEDS_CLOCK)

# The failure of system without an action.
NEEDS_SYSTEM = texts.ARGS_NO_ACTION.format(command="system", needs=texts.ARGS_NEEDS_SYSTEM)

# The failure of a GEN that is missing or not one egpuctl locks at.
GEN = texts.ARGS_GEN

# The failure of a CLOCKS that is missing or unknown.
CLOCKS = texts.ARGS_CLOCKS

# The failure of --gpu without a full PCI address after it.
GPU = texts.ARGS_GPU

# What egpuctl version shows.
VERSION = texts.VERSION.format(version="1.0.0-dev", interface=1)


def unexpected(command, argument):
    """Gives the failure of an argument a command doesn't take.

    It is needed because the failure names the command and the argument, which each case gives.
    It is used for every such case.

    Args:
        command: the command.
        argument: the argument, as args_show() shows it.

    Returns:
        The failure's text.
    """
    return texts.ARGS_UNEXPECTED.format(command=command, argument=argument)


def twice(option):
    """Gives the failure of an option given twice.

    It is needed because the failure names the option. It is used for every such case.

    Args:
        option: the option.

    Returns:
        The failure's text.
    """
    return texts.ARGS_REPEATED.format(option=option)


def two_actions(command, first, second):
    """Gives the failure of a command line with two actions.

    It is needed because the failure names the command and both actions. It is used for every
    such case.

    Args:
        command: the command.
        first: the action given first.
        second: the one after it.

    Returns:
        The failure's text.
    """
    return texts.ARGS_TWO_ACTIONS.format(command=command, first=first, second=second)


def bad_plan(command):
    """Gives the failure of --plan without what to plan after it.

    It is needed because the failure names what the command plans. It is used for every such
    case.

    Args:
        command: the command, link, clock or system.

    Returns:
        The failure's text.
    """
    return texts.ARGS_BAD_PLAN.format(plans=PLANS[command])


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
# The general help in docs/build.md (under texts.h).
match = re.search(r"The general help reads:\n\n```\n(.*?)\n```", open(build_md, encoding="utf-8").read(), re.S)
if match and match.group(1) == texts.HELP:
    ok("docs/build.md shows the general help as egpuctl must print it")
else:
    fail("docs/build.md's general help", "missing" if match is None else f"got  {match.group(1)!r:.300}\nwant {texts.HELP!r:.300}")
for args in ([], ["help"], ["-h"], ["--help"]):
    check(" ".join(args) or "no command", [egpuctl] + args, 0, overview, calls=[])

# Each command's help, as it prints it, by command.
helps = {}
for topic, want in HELPS.items():
    rc, out, err, journal, calls = run([egpuctl, topic, "help"])
    helps[topic] = out
    text = out.decode("ascii", "replace")
    lines = text.split("\n")[:-1]
    widest = max((len(line) for line in lines), default=0)
    problems = []
    if (rc, err, journal, calls) != (0, b"", [], []):
        problems.append(f"exit {rc}, stderr {err!r:.100}, journal {journal}, calls {calls}")
    if text != want + "\n":
        problems.append(f"got  {text!r:.300}\nwant {want!r:.300}")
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
check("version", [egpuctl, "version"], 0, (VERSION + "\n").encode(), calls=[])
check("version --json", [egpuctl, "version", "--json"], 0, result(True, "done", VERSION, version="1.0.0-dev", interface=1), calls=[])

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
    (["status", "--force"], "status", unexpected("status", "--force")),
    (["status", "--gpu"], "status", GPU),
    (["status", "--gpu", "0000:03:00"], "status", GPU),
    (["status", "--lock", "4"], "status", unexpected("status", "--lock")),
    (["status", "\x1b[31mred"], "status", unexpected("status", "?[31mred")),
    (["status", "a" * 5000], "status", unexpected("status", "a" * 40 + "...")),
    (["version", "extra"], "version", unexpected("version", "extra")),
    (["help", "link"], "help", unexpected("help", "link")),
    (["help", "frobnicate"], "help", unexpected("help", "frobnicate")),
    (["help", "--json"], "help", unexpected("help", "--json")),
    (["link"], "link", NEEDS_LINK),
    (["link", "--force", "--gpu", "0000:03:00.0"], "link", NEEDS_LINK),
    (["link", "--lock"], "link", GEN),
    (["link", "--lock", "5"], "link", GEN),
    (["link", "--lock", "4", "none"], "link", unexpected("link", "none")),
    (["link", "4"], "link", unexpected("link", "4")),
    (["link", "--lock", "4", "--dry-run"], "link", unexpected("link", "--dry-run")),
    (["link", "--unlock", "4"], "link", unexpected("link", "4")),
    (["link", "--lock", "4", "--lock", "3"], "link", twice("--lock")),
    (["link", "--unlock", "--unlock"], "link", twice("--unlock")),
    (["link", "--lock", "4", "--plan", "lock", "4"], "link", two_actions("link", "--lock", "--plan")),
    (["link", "--lock", "4", "--unlock"], "link", two_actions("link", "--lock", "--unlock")),
    (["link", "--unlock", "--plan", "unlock"], "link", two_actions("link", "--unlock", "--plan")),
    (["link", "--plan"], "link", bad_plan("link")),
    (["link", "--plan", "prepare"], "link", bad_plan("link")),
    (["link", "--plan", "--unlock"], "link", bad_plan("link")),
    (["link", "--plan", "lock", "0"], "link", GEN),
    (["link", "--plan", "unlock", "4"], "link", unexpected("link", "4")),
    (["link", "--unlock", "--dry-run"], "link", unexpected("link", "--dry-run")),
    (["link", "--unlock", "--gpu", "3:00.0"], "link", GPU),
    (["link", "--lock", "4", "--gpu", "03:00.0"], "link", GPU),
    (["clock"], "clock", NEEDS_CLOCK),
    (["clock", "--gpu", "0000:03:00.0"], "clock", NEEDS_CLOCK),
    (["clock", "--lock"], "clock", CLOCKS),
    (["clock", "--lock", "p0"], "clock", CLOCKS),
    (["clock", "--lock", "LOW"], "clock", CLOCKS),
    (["clock", "--lock", "4"], "clock", CLOCKS),
    (["clock", "low"], "clock", unexpected("clock", "low")),
    (["clock", "--unlock", "none"], "clock", unexpected("clock", "none")),
    (["clock", "--lock", "low", "--force"], "clock", unexpected("clock", "--force")),
    (["clock", "--lock", "low", "--unlock"], "clock", two_actions("clock", "--lock", "--unlock")),
    (["clock", "--unlock", "--unlock"], "clock", twice("--unlock")),
    (["clock", "--plan"], "clock", bad_plan("clock")),
    (["clock", "--plan", "--unlock"], "clock", bad_plan("clock")),
    (["clock", "--plan", "lock"], "clock", CLOCKS),
    (["clock", "--plan", "lock", "p0"], "clock", CLOCKS),
    (["clock", "--plan", "unlock", "--lock", "low"], "clock", two_actions("clock", "--plan", "--lock")),
    (["clock", "--unlock", "--gpu", "0000:3:00.0"], "clock", GPU),
    (["link", "--lock", "low"], "link", GEN),
    (["link", "--plan", "restore"], "link", bad_plan("link")),
    (["system"], "system", NEEDS_SYSTEM),
    (["system", "prepare"], "system", unexpected("system", "prepare")),
    (["system", "--undo"], "system", unexpected("system", "--undo")),
    (["system", "--prepare", "--restore"], "system", two_actions("system", "--prepare", "--restore")),
    (["system", "--plan", "restore", "--prepare"], "system", two_actions("system", "--plan", "--prepare")),
    (["system", "--prepare", "--prepare"], "system", twice("--prepare")),
    (["system", "--plan"], "system", bad_plan("system")),
    (["system", "--plan", "lock"], "system", bad_plan("system")),
    (["system", "--restore", "--gpu", "0000:03:00.0"], "system", unexpected("system", "--gpu")),
    (["system", "--prepare", "--force"], "system", unexpected("system", "--force")),
):
    check(" ".join(args)[:40], [egpuctl] + args, 1, err=helps[topic] + f"\n[X] {message}\n".encode(), journal=logged(message), calls=SYNC)

print("== grammar errors with --json: only the result line, the journal and its sync")
for args, message in (
    (["status", "--json", "--force"], unexpected("status", "--force")),
    (["status", "--force", "--json"], unexpected("status", "--force")),
    (["status", "--json", "--gpu"], GPU),
    (["version", "--json", "--json"], twice("--json")),
    (["version", "--json", "extra"], unexpected("version", "extra")),
    (["status", "--json", 'a"b\\c'], unexpected("status", 'a"b\\c')),
    (["link", "--json"], NEEDS_LINK),
    (["link", "--lock", "9", "--json"], GEN),
    (["link", "--json", "--plan", "lock", "4", "--lock", "4"], two_actions("link", "--plan", "--lock")),
    (["link", "--lock", "4", "--json", "--gpu"], GPU),
    (["link", "--json", "--unlock", "--lock", "4"], two_actions("link", "--unlock", "--lock")),
    (["link", "--unlock", "--json", "none"], unexpected("link", "none")),
    (["clock", "--json"], NEEDS_CLOCK),
    (["clock", "--lock", "high", "--json"], CLOCKS),
    (["clock", "--json", "--plan", "unlock", "--unlock"], two_actions("clock", "--plan", "--unlock")),
    (["clock", "--unlock", "--json", "--force"], unexpected("clock", "--force")),
    (["system", "--json"], NEEDS_SYSTEM),
    (["system", "--plan", "undo", "--json"], bad_plan("system")),
    (["system", "--json", "--restore", "--json"], twice("--json")),
    (["system", "--restore", "--json", "--prepare"], two_actions("system", "--restore", "--prepare")),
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
