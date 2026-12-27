"""Checks what egpuctl does on a simulated computer against what it must do: the harness.

Each scenario builds the reference in some state and runs egpuctl on it, on the terminal, with
--json or as a plan; each run is a check. What a check must show is in a file of its own in
tests/expected: the command, the exit code, what egpuctl printed besides its messages, its
timeline, its lock record and every file of the fake system it changed. It is needed because the
lock is what keeps the computer from resetting: a change to any write, program or message of
egpuctl's shows as a difference here, and only an update the user has reviewed makes it the
expected one. It runs as CTest's test harness, in every build, and by hand with --update after a
change to egpuctl's texts.

The fake system (fakesystem/) mounts its fakes over the real paths, and hardware.py serves the
devices' registers and power/control. It plays the hardware's part: the retrain, a lock the
hardware ignores, a GPU that dies, a box that comes back, a write the kernel refuses, and the
driver's changes as it loads. The timeline is everything a run did, in order: each message it
logged, each program it ran, each write to a register or a power/control, and what the hardware
did, as hardware.py saw it.

Every check of a run also holds egpuctl to rules no file can change. It causes no hazard: the
driver loading, or the run ending with it loaded, while the link allows autonomous speed changes,
which would reset the computer once rendering starts. What it printed is its messages by
output.c's rules, on the terminal or as JSON lines. Its lock record is readable by all, with the
inode number the simulator gave the GPU's folder and times within the run.

A few more checks measure times, which no expected file holds. H4: after the retrain, a slow
retrain, a link that keeps training and udev's settle, egpuctl waits at least as long as the
lock needs, and at most H4_SLACK s longer, and the whole lock on the reference takes at most
LOCK_TIME s. R1: a udevadm settle that hangs is stopped at its time limit. The scenarios run side
by side, as most of their time is egpuctl's waits.

Usage: check_harness.py EGPUCTL [--update | --update-all]

EGPUCTL is the egpuctl built. Without an option, it prints a header per scenario, one line per
check under it, then a last line that sums up, and exits with 0 when every check passed, 1
otherwise; an expected file that no check has fails too. --update takes a check whose run
differs from its expected file only in texts: those of its messages and its result, its closing
text, and what it printed before its messages. It fails a check where more differs. --update-all
takes every check whose run differs, and removes the files no check has. Either changes the
files only once every check has passed; where one fails, it changes none. git diff then shows
what changed, for review. Like CTest, both run egpuctl on the fake system only, outside Claude
Code's sandbox, which has no user namespaces:
python3 -I -B tests/check_harness.py build/dev/egpuctl/egpuctl --update

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import concurrent.futures
import dataclasses
import difflib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import RUN, SEVERITY, SYSLOG, fail, finish, ok
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT, SWITCH, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie

# What the harness does with the expected files, by the options given: compares runs with them,
# or writes them anew.
MODES = {
    (): "check",
    ("--update",): "update",
    ("--update-all",): "update-all",
}

# This run's mode, or None for a command line the harness doesn't take.
MODE = MODES.get(tuple(sys.argv[2:])) if len(sys.argv) >= 2 else None
if MODE is None:
    sys.exit("Usage: check_harness.py EGPUCTL [--update | --update-all]")

# The egpuctl built, with its full path, as each run starts in a scratch folder of its own.
egpuctl = os.path.abspath(sys.argv[1])

# The folder of the expected files, one per check.
EXPECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected")

# group.py, which starts egpuctl in a process group of its own, as a terminal does.
GROUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakesystem", "group.py")

# How many scenarios run at once.
WORKERS = min(10, os.cpu_count() or 1)

# H4: how much longer than the lock needs egpuctl may wait at each point, in seconds.
H4_SLACK = 0.5

# The longest the lock on the reference may take in all, in seconds: its waits take 2.4 s there,
# and the rest is egpuctl's own work on the simulated computer.
LOCK_TIME = 4.0

# The lock record's path, from the fake system's root.
RECORD = "run/egpuctl/state.json"

# The expected files the checks have had so far, by their names; those to write anew once every
# check has passed, each (path, text); and the lock that guards both, as the scenarios run side
# by side.
used, pending, files_lock = set(), [], threading.Lock()

# ---- running egpuctl on a simulated computer


def clocks():
    """Gives the two clocks of the lock record: Unix time and the time since boot.

    It is needed to check that the record's times are within the run. It is used by launch(), as
    a run starts and as it ends.

    Returns:
        A tuple (Unix time, time since boot), in seconds.
    """
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


@dataclasses.dataclass
class Run:
    """What one run of egpuctl did, as launch() gives it.

    Attributes:
        command: what ran: the prefix, then egpuctl and its arguments.
        rc: its exit code.
        out: its stdout.
        err: its stderr.
        events: the timeline: one tuple of strings per event.
        times: when each event happened, by the monotonic clock, as hardware.py saw it; None for
            a message.
        before: every file of the fake system before the run, as everything() gives them.
        files: every file of the fake system afterwards.
        report: hardware.py's report: the inode numbers of the device folders.
        took: how long it took, in seconds.
        started: clocks() as it started.
        ended: clocks() as it ended.
        trouble: what went wrong in the harness itself, or "".
    """
    command: tuple
    rc: int
    out: bytes
    err: bytes
    events: list
    times: list
    before: dict
    files: dict
    report: dict
    took: float
    started: tuple
    ended: tuple
    trouble: str


def hexa(value, width):
    """Gives a register's value in hex, as setpci prints it.

    It is needed so that the writes in the timeline read as setpci's notation has them. It is
    used by timeline().

    Args:
        value: the value.
        width: the register's width in bytes.

    Returns:
        The value, with two digits per byte.
    """
    return f"{value:0{2 * width}x}"


def timeline(log):
    """Gives the events in the test's journal: the messages, and hardware.py's markers.

    A marker is a line that starts with byte 1, then JSON: a write to a register or a
    power/control, a program's call, a hazard, trouble in the harness, or what the hardware did.
    It is needed because the timeline is what the harness compares. It is used by launch() for
    every run.

    Args:
        log: the journal's path, as run.sh writes it.

    Returns:
        A tuple (events, times), as Run holds them.
    """
    events, times = [], []
    with open(log, encoding="utf-8") as f:
        for line in f:
            raw = json.loads(line)
            if raw.startswith("\x01"):
                marker = json.loads(raw[1:])
                times.append(marker.pop("t"))
                if "write" in marker:
                    width = marker["width"]
                    now = "refused" if marker.get("refused") else hexa(marker["now"], width)
                    events.append(("write", marker["write"], marker["reg"], hexa(marker["old"], width), hexa(marker["wrote"], width), now))
                elif "power" in marker:
                    events.append(("power", marker["power"], marker["old"], marker["new"]))
                elif "call" in marker:
                    events.append(("call", marker["call"], *marker["args"]))
                elif "hazard" in marker:
                    events.append(("hazard", marker["hazard"]))
                elif "trouble" in marker:
                    events.append(("trouble", marker["trouble"]))
                else:
                    events.append(("hw", marker["hw"]))
                continue
            match = SYSLOG.fullmatch(raw)
            times.append(None)
            if match is None:
                events.append(("unparsed", raw))
                continue
            pri = int(match.group(1))
            events.append(("msg", match.group(2), SEVERITY[pri & 7], match.group(3)))
    return events, times


# What everything() leaves out: what the tests themselves keep in the fake system, and run/mount,
# where mount keeps notes of its own as run.sh mounts the fakes.
SKIPPED = (
    "calls",
    "programs",
    "usr/bin",
    "run/mount",
    "hardware.json",
    "hardware.out.json",
    "hardware.err",
    "program.pid",
)


def everything(system):
    """Gives every file of the fake system except those in SKIPPED, by its path from the root.

    It is needed so that a run's files are compared, every one of them. It is used by launch(),
    before and after each run.

    Args:
        system: the FakeSystem.

    Returns:
        A dict {path: state}, a state ("file", mode, bytes), ("link", target) or ("other", mode).
    """
    found = {}
    for folder, folders, files in os.walk(system.root):
        folders[:] = [name for name in sorted(folders) if os.path.relpath(os.path.join(folder, name), system.root) not in SKIPPED]
        for name in folders + sorted(files):
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, system.root)
            if relative in SKIPPED:
                continue
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode):
                with open(path, "rb") as f:
                    found[relative] = ("file", st.st_mode, f.read())
            elif stat.S_ISLNK(st.st_mode):
                found[relative] = ("link", os.readlink(path))
            else:
                found[relative] = ("other", st.st_mode)
    return found


def launch(system, args, stdout=subprocess.PIPE, prefix=()):
    """Runs egpuctl on a fake system, and gives back what it did.

    It runs in a process group of its own, as a terminal runs it (group.py), with a clean
    environment. It is needed for every run the harness checks. It is used by Scenario.launch().

    Args:
        system: the FakeSystem to run on.
        args: egpuctl's arguments.
        stdout: where its stdout goes, as subprocess.run() takes it: by default it is given back.
        prefix: what goes before the command, such as unshare, to run it as a user other than
            root.

    Returns:
        A Run.
    """
    command = [
        *prefix,
        "/usr/bin/python3",
        "-IBS",
        GROUP,
        system.path("/program.pid"),
        "/usr/bin/env",
        "-i",
        "--default-signal=INT,TERM,HUP,QUIT",
        "PATH=/usr/bin",
        "LC_ALL=C",
        egpuctl,
        *args,
    ]
    fakesys.forget_calls(system.root)
    before = everything(system)
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        log = os.path.join(tmp, "journal.log")
        started, start = clocks(), time.monotonic()
        p = subprocess.run(["bash", RUN, system.root, log] + command, stdout=stdout, stderr=subprocess.PIPE, cwd=tmp)
        took, ended = time.monotonic() - start, clocks()
        events, times = timeline(log) if os.path.exists(log) else ([], [])
    trouble = "".join(f"{e[1]}\n" for e in events if e[0] == "trouble")
    errors = system.path("/hardware.err")
    if os.path.exists(errors) and os.path.getsize(errors):
        with open(errors, encoding="utf-8") as f:
            trouble += "hardware.py: " + f.read()
        os.remove(errors)
    if p.returncode == 125:
        trouble += p.stderr.decode(errors="replace")
    report = {}
    if os.path.exists(system.path("/hardware.out.json")):
        with open(system.path("/hardware.out.json"), encoding="ascii") as f:
            report = json.load(f)
    return Run((*prefix, "egpuctl", *args), p.returncode, p.stdout or b"", p.stderr, events, times, before, everything(system), report, took, started, ended, trouble)


# ---- what a run printed, from what it logged, by output.c's rules

def messages(events):
    """Gives the messages among the events of a timeline.

    It is needed where only what a run said counts. It is used for the terminal's output and the
    JSON.

    Args:
        events: a timeline.

    Returns:
        A list of its messages.
    """
    return [e for e in events if e[0] == "msg"]


def text_of(event):
    """Gives a message's text, without the journal's WARN: or FAIL:.

    It is needed because the terminal and the JSON show the text without them. It is used for
    every message.

    Args:
        event: the message, as a timeline's event.

    Returns:
        Its text.
    """
    _, _, severity, text = event
    prefix = {"warning": "WARN: ", "err": "FAIL: "}.get(severity, "")
    return text[len(prefix):] if text.startswith(prefix) else text


def terminal(events):
    """Gives what the messages among a timeline's events print on the terminal.

    The rules are output.c's. It is needed to check that what a run printed is its messages. It
    is used by view_of() for each run on the terminal.

    Args:
        events: a timeline.

    Returns:
        A tuple (stdout, stderr), as bytes.
    """
    out, err = [], []
    for event in messages(events):
        severity, text = event[2], text_of(event)
        if severity == "notice":
            out.append(f"\n{text}\n" if text.startswith(texts.OUTPUT_BULLET) else f"  {text}\n")
        elif severity == "warning":
            err.append(f"  [!] {text}\n")
        else:
            err.append(f"\n[X] {text}\n")
    return "".join(out).encode(), "".join(err).encode()


def json_line(event, **members):
    """Gives a JSON line as egpuctl prints it.

    It is needed so that the JSON a check expects is egpuctl's byte for byte. It is used by
    json_lines() for every line.

    Args:
        event: the event's name.
        **members: its members after "v" and "event", in order.

    Returns:
        The line, with its line break.
    """
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def json_lines(events, total, result):
    """Gives what egpuctl prints with --json for the messages among events, then the result.

    Each message is one JSON line, and the result line comes last; a failure's message shows only
    in the result line. A step titled N/5 has the number N, any other step 0. It is needed to
    check that what a run printed with --json is its messages. It is used by view_of() for each
    run with --json.

    Args:
        events: a timeline.
        total: the number of numbered steps.
        result: the result, as (ok, code, text).

    Returns:
        The lines, as bytes.
    """
    lines = []
    for event in messages(events):
        severity, text = event[2], text_of(event)
        if severity == "notice" and text.startswith(texts.OUTPUT_BULLET):
            title = text[len(texts.OUTPUT_BULLET):]
            numbered = re.fullmatch(r"(\d)/\d (.*)", title, re.S)
            n, title = (int(numbered.group(1)), numbered.group(2)) if numbered else (0, title)
            lines.append(json_line("step", n=n, total=total, title=title))
        elif severity == "notice":
            lines.append(json_line("info", text=text))
        elif severity == "warning":
            lines.append(json_line("warn", text=text))
        else:
            # The failure, which the result line carries.
            break
    ok_, code, text = result
    lines.append(json_line("result", ok=ok_, code=code, text=text))
    return "".join(lines).encode()


def differences(label, want_lines, got_lines):
    """Gives a unified diff of two texts' lines.

    It is needed so that a failed check shows only what differs. It is used by view_of() and
    Scenario.check().

    Args:
        label: what the texts are, in the diff's header.
        want_lines: the lines expected.
        got_lines: the lines got.

    Returns:
        The diff's lines.
    """
    return list(difflib.unified_diff(want_lines, got_lines, f"{label}: want", f"{label}: got", lineterm="", n=3))


# ---- a run as its expected file has it

# The sections of an expected file that hold texts egpuctl shows. In each, --update may change the
# lines below the section's own line, and what follows the name on that line; in the result's, only
# what follows its ok and its code.
TEXT_SECTIONS = ("stdout first", "stderr first", "closing", "result")

# For each severity egpuctl logs a message with: the word an expected file has for it, and the
# prefix the message has in the journal.
MESSAGE_KINDS = {
    "notice": ("info", ""),
    "warning": ("warn", "WARN: "),
    "err": ("fail", "FAIL: "),
}


def quoted(text):
    """Gives a field of an expected file's line: as it is, or as a JSON string.

    A field that holds only printable ASCII, without a space or a double quote, stays as it is;
    any other, an empty one too, is a JSON string. It is needed so that the fields of a line can
    always be told apart, and the file holds only printable ASCII and the bullet. It is used for
    every field that isn't a text at a line's end, but for those that are always plain, such as a
    register's.

    Args:
        text: the field.

    Returns:
        The field, as the line holds it.
    """
    return text if re.fullmatch(r'[!#-~]+', text) else json.dumps(text)


def is_plain(line):
    """Tells whether a line of a text can go into an expected file as it is.

    It must be printable ASCII, or the bullet that starts a step's title and a closing text
    (texts.OUTPUT_BULLET), without a space at its end, so that the file has no trailing
    whitespace. It is needed to choose between a text as it is and a JSON string. It is used by
    text_lines(), block_lines() and file_lines().

    Args:
        line: the line, without its line break.

    Returns:
        True if it can.
    """
    return re.fullmatch(r"[ -~\u2022]*", line) is not None and not line.endswith(" ")


def text_lines(head, text, indent):
    """Gives the lines of a text at the end of an expected file's line: as it is, or as JSON.

    A text of one line stays on the line after head. A text of several lines has its first line
    there and the others below, each after indent. A text that can't go as it is, or that starts
    with a space or a double quote, is a JSON string on the line. It is needed so that a
    message reads as egpuctl shows it, while the file still tells each text exactly. It is used
    for the messages, the result's text and the events that are a text, such as what the hardware
    did.

    Args:
        head: what comes before the text on its first line.
        text: the text.
        indent: what each further line starts with.

    Returns:
        A list of lines.
    """
    parts = text.split("\n")
    if text and all(is_plain(part) and part for part in parts) and text[0] not in ' "':
        return [head + parts[0]] + [indent + part for part in parts[1:]]
    return [head + json.dumps(text)]


def block_lines(name, data, known):
    """Gives a section of an expected file that holds what egpuctl printed: its name, its lines.

    Bytes that are the same as a known output show as that output's name instead. Each line goes
    below the name, after two spaces, an empty line as an empty line; bytes that can't be written
    that way are a JSON string after the name. It is needed for what egpuctl prints before its
    messages, such as its help, and for its closing text. It is used by view_of(), only where
    there is something.

    Args:
        name: the section's name.
        data: the bytes.
        known: the known outputs, as a dict {name: bytes}.

    Returns:
        A list of lines.
    """
    for what, output in known.items():
        if data == output:
            return [f"{name}: {what}"]
    text = data.decode(errors="replace")
    parts = text.split("\n")
    if text.encode() == data and all(is_plain(part) for part in parts):
        return [f"{name}:"] + [f"  {part}" if part else "" for part in parts]
    return [f"{name}: {json.dumps(data.decode(errors='surrogateescape'))}"]


def event_lines(event):
    """Gives the lines of one event of a timeline, as an expected file has them.

    Each starts with two spaces and a word for its kind: info, warn and fail for egpuctl's
    messages, then run, write, power, hw, hazard, trouble or unparsed. A message's further lines
    go below it, after ten spaces. A message that isn't egpuctl's, that has a severity egpuctl
    never logs with, or whose text in the journal lacks the prefix of its severity, shows whole, as
    msg. It is needed so that the timeline reads as what happened, yet tells each event exactly. It
    is used by view_of() for every event.

    Args:
        event: the event.

    Returns:
        A list of lines.
    """
    kind, indent = event[0], " " * 10
    if kind == "msg":
        _, tag, severity, text = event
        word, prefix = MESSAGE_KINDS.get(severity, ("", None))
        if tag == "egpuctl" and prefix is not None and text.startswith(prefix):
            return text_lines(f"  {word:<7} ", text[len(prefix):], indent)
        return [f"  msg     {quoted(tag)} {quoted(severity)} {json.dumps(text)}"]
    if kind == "call":
        return ["  run     " + " ".join(quoted(part) for part in event[1:])]
    if kind == "write":
        _, device, register, old, wrote, now = event
        after = "" if now == wrote else ", refused" if now == "refused" else f", reads back {now}"
        return [f"  write   {device} {register} {old} -> {wrote}{after}"]
    if kind == "power":
        _, device, old, new = event
        return [f"  power   {quoted(device)} {quoted(old)} -> {quoted(new)}"]
    return text_lines(f"  {kind:<7} ", " ".join(event[1:]), indent)


def is_text(data):
    """Tells whether a file's bytes are text: printable ASCII, tabs and line breaks.

    It is needed to show a text file by its lines, and any other by its bytes. It is used by
    file_lines().

    Args:
        data: the bytes.

    Returns:
        True if they are.
    """
    return re.fullmatch(rb"[ -~\t\n]*", data) is not None


def byte_changes(old, new):
    """Gives how a file's bytes changed, where its length didn't: each run of bytes that differ.

    It is needed for a device's config file, its configuration space, in which a write changes a
    few bytes. It is used by file_lines().

    Args:
        old: the bytes before.
        new: the bytes after, as many.

    Returns:
        A text, such as "0x082: 44 -> 43; 0x0a0: 05 -> 23".
    """
    runs, at = [], 0
    while at < len(new):
        if old[at] == new[at]:
            at += 1
            continue
        start = at
        while at < len(new) and old[at] != new[at]:
            at += 1
        runs.append(f"0x{start:03x}: {old[start:at].hex(' ')} -> {new[start:at].hex(' ')}")
    return "; ".join(runs)


def file_lines(path, old, new):
    """Gives the lines of a file of the fake system that a run changed.

    A file that is gone shows as removed; a link and a folder show as what they are now. Any other
    file shows with its permissions. A text file that was a text file before shows the lines that
    changed, as unified_diff() gives them without context, and a new text file all its lines. Of
    the rest, a file whose length stayed the same shows the bytes that changed, and any other all
    its bytes, in hex. Lines go below the path, after six spaces; where one can't be written that
    way, the whole file follows the path as a JSON string. It is needed so that the changes read
    as what they are, yet tell the file exactly, given the fake system before the run. It is used
    by view_of() for each file that changed.

    Args:
        path: the file's path, from the fake system's root.
        old: its state before, as everything() gives it, or None.
        new: its state after, or None.

    Returns:
        A list of lines.
    """
    head = f"  {quoted(path)}: "
    if new is None:
        return [head + "removed"]
    if new[0] == "link":
        return [head + f"link to {quoted(new[1])}"]
    if new[0] == "other":
        kind = "folder" if stat.S_ISDIR(new[1]) else f"other {stat.S_IFMT(new[1]):o}"
        return [head + f"{kind} {stat.S_IMODE(new[1]):o}"]
    mode, data = stat.S_IMODE(new[1]), new[2]
    was = old[2] if old is not None and old[0] == "file" else None
    if is_text(data) and (was is None or is_text(was)):
        if was is None:
            body = data.decode().split("\n")
            body = body[:-1] if body[-1] == "" else body
            what = "a text file"
        else:
            body = list(difflib.unified_diff(was.decode().split("\n"), data.decode().split("\n"), lineterm="", n=0))[2:]
            what = "text"
        if all(is_plain(line) for line in body):
            return [head + f"{what} {mode:o}"] + [f"      {line}" if line else "" for line in body]
        return [head + f"{what} {mode:o} {json.dumps(data.decode())}"]
    if was is not None and len(was) == len(data):
        return [head + f"bytes {mode:o}, {byte_changes(was, data)}"]
    return [head + f"bytes {mode:o}, {data.hex()}"]


def record_lines(run, problems):
    """Gives the line of the lock record a run left, and checks what the expected file can't.

    For a record left as it was, the line says so. For a record written, it holds the members,
    with placeholders for the time, the uptime and the inode number, as they differ from run to
    run: the time and the uptime must lie within the run, and the inode number must be the one the
    simulator gave the GPU's folder at the start. The file must be readable by all. It is needed
    because the record is how the tray and status tell that the lock was made. It is used by
    view_of() for every run.

    Args:
        run: the Run.
        problems: the list the record's problems are added to.

    Returns:
        A list of lines.
    """
    got, was = run.files.get(RECORD), run.before.get(RECORD)
    if got == was:
        return ["lock record: as it was"]
    if got is None or got[0] != "file":
        return file_lines(RECORD, was, got)
    try:
        members = json.loads(got[2])
    except ValueError:
        return [f"lock record: not JSON, {json.dumps(got[2].decode(errors='surrogateescape'))}"]
    if not isinstance(members, dict):
        return [f"lock record: not an object, {json.dumps(members)}"]
    if stat.S_IMODE(got[1]) != 0o644:
        problems.append(f"lock record: mode {stat.S_IMODE(got[1]):o}, want 644")
    shown = dict(members)
    for name, clock in (("time", 0), ("uptime", 1)):
        if name in members:
            value = members[name]
            if not isinstance(value, int) or not (int(run.started[clock]) <= value <= int(run.ended[clock]) + 1):
                problems.append(f"lock record: {name} {value} isn't within the run")
            shown[name] = f"<{name}>"
    if "inode" in members:
        inode = run.report.get("started", {}).get(members.get("gpu"))
        if members["inode"] != inode:
            problems.append(f"lock record: inode {members['inode']}, but the simulator gave the GPU's folder {inode}")
        shown["inode"] = "<inode>"
    return ["lock record: " + json.dumps(shown, separators=(",", ":"))]


def json_result(out, problems):
    """Gives the result line of a run with --json, and the total its step lines give.

    It is needed so that the expected file holds the result, and the rest of the JSON is
    checked against the timeline. It is used by view_of() for each run with --json.

    Args:
        out: the run's stdout.
        problems: the list a missing or broken result line is added to.

    Returns:
        A tuple (the result as (ok, code, text), or None; the total, or None without a step).
    """
    lines = out.decode(errors="replace").splitlines()
    try:
        parsed = [json.loads(line) for line in lines]
    except ValueError:
        problems.append(f"stdout with --json isn't JSON lines: {out!r:.300}")
        return None, None
    steps = [line for line in parsed if isinstance(line, dict) and line.get("event") == "step"]
    total = steps[0].get("total") if steps else None
    last = parsed[-1] if parsed else None
    if not isinstance(last, dict) or last.get("event") != "result":
        problems.append(f"stdout with --json ends without a result line: {out!r:.300}")
        return None, total
    return (last.get("ok"), last.get("code"), last.get("text")), total


def view_of(run, json_mode, known, volatile):
    """Gives a run as its expected file has it, and what is wrong with it whatever the file says.

    The file has the command, the exit code, then with --json the result and the steps' total,
    and on the terminal what egpuctl printed before its messages and after them, its closing
    text; then the timeline, the lock record and the files the run changed. What it printed must
    be its messages by output.c's rules, on the terminal between what it printed first and its
    closing text; anything else is a problem. The volatile texts, which differ from run to run,
    are replaced last. It is needed for every check. It is used by Scenario.check().

    Args:
        run: the Run.
        json_mode: whether egpuctl ran with --json.
        known: outputs shown by name, as block_lines() takes them.
        volatile: pairs (text, placeholder).

    Returns:
        A tuple (the file's text, a list of problems).
    """
    problems = []
    lines = ["command: " + " ".join(quoted(part) for part in run.command), f"exit: {run.rc}"]
    if json_mode:
        if run.err:
            problems.append(f"stderr with --json: {run.err!r:.300}")
        result, total = json_result(run.out, problems)
        if result is not None:
            want = json_lines(run.events, total, result)
            if run.out != want:
                problems += differences("stdout, from the timeline", want.decode().splitlines(), run.out.decode(errors="replace").splitlines())
            ok_, code, text = result
            lines += text_lines(f"result: {json.dumps(ok_)} {quoted(str(code))} ", str(text), "  ")
        if total is not None:
            lines.append(f"steps: {total}")
    else:
        out, err = terminal(run.events)
        at = run.out.find(out) if out else len(run.out)
        rest = run.out[at + len(out):] if at >= 0 else b""
        if at < 0 or rest and not (rest.startswith(b"\n") and rest.endswith(b"\n")):
            problems += ["stdout isn't what it printed first, its messages, then its closing text:"] + differences("stdout", out.decode().splitlines(), run.out.decode(errors="replace").splitlines())
        if not run.err.endswith(err):
            problems += ["stderr doesn't end with its messages:"] + differences("stderr", err.decode().splitlines(), run.err.decode(errors="replace").splitlines())
        out_first = run.out[:at] if at >= 0 else b""
        err_first = run.err[:len(run.err) - len(err)] if run.err.endswith(err) else b""
        if out_first:
            lines += block_lines("stdout first", out_first, known)
        if err_first:
            lines += block_lines("stderr first", err_first, known)
        if rest:
            lines += block_lines("closing", rest[1:-1], {})
    lines.append("timeline:")
    for event in run.events:
        lines += event_lines(event)
    lines += record_lines(run, problems)
    changed = []
    for path in sorted(run.before.keys() | run.files.keys()):
        if path != RECORD and run.before.get(path) != run.files.get(path):
            changed += file_lines(path, run.before.get(path), run.files.get(path))
    lines += ["files changed:", *changed] if changed else ["files changed: none"]
    text = "\n".join(lines) + "\n"
    for actual, placeholder in volatile:
        text = text.replace(actual, placeholder)
    return text, problems


def skeleton(text):
    """Gives an expected file without the texts --update may change.

    The texts are those of the messages, with their further lines, and of the sections in
    TEXT_SECTIONS; each shows as "...". It is needed so that --update writes a file anew only
    where nothing but a text changed: a write, a program or a file can change only with
    --update-all, once the user has checked it. It is used by Scenario.check() with --update.

    Args:
        text: the file's text.

    Returns:
        The text without them.
    """
    kept, section, masked = [], None, False
    for line in text.splitlines():
        if line and not line.startswith(" "):
            section = line.split(":", 1)[0]
            if section == "result":
                line = " ".join(line.split(" ")[:3]) + " ..."
            elif section in TEXT_SECTIONS:
                line = section + ": ..."
            kept.append(line)
            masked = False
            continue
        if section in TEXT_SECTIONS:
            continue
        if section == "timeline" and line[2:3] != " ":
            word = line.split()[0]
            masked = word in ("info", "warn", "fail")
            kept.append(f"  {word} ..." if masked else line)
            continue
        if not masked:
            kept.append(line)
    return "\n".join(kept)


# ---- the reference, and the fakes the harness gives it

@dataclasses.dataclass
class Modprobe:
    """The fake modprobe, as a scenario wants it.

    With --ignore-install, every module loads, so its folder appears in /sys/module, except those
    that fail: for them the fake prints the output on stderr instead. Without it, the call exits
    with 1 and nothing loads, as the block file has it. As nvidia loads, the fake tells the
    simulator, which then plays the driver's part as the scenario says.

    Attributes:
        fails: the modules that don't load.
        output: what the fake prints on stderr for each of those.
        exits: the exit code of each call with --ignore-install.
    """
    fails: tuple = ()
    output: str = ""
    exits: int = 0

    def fake(self):
        """Gives the fake's script.

        It is needed for every system the harness builds. It is used by reference().

        Returns:
            The script, bash, as FakeSystem.add_program() takes it.
        """
        text = "[[ $1 == --ignore-install ]] || exit 1\n"
        if self.fails:
            text += (f"case $2 in {'|'.join(self.fails)}) printf '%s' {shlex.quote(self.output)} >&2; exit {self.exits} ;; esac\n")
        loading = (
            'if [[ $2 == nvidia && -e $hub ]]; then printf "driver\\0nvidia" > "$hub"; fi\n'
            'mkdir -m 755 "/sys/module/$2"\n'
            f"exit {self.exits}\n"
        )
        return text + loading


# The header nvidia-smi prints for status's query.
SMI_HEADER = "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]"

# The values the fake nvidia-smi prints for it by default.
SMI_VALUES = "4, 4, P8, 210 MHz, 405 MHz, 9.87 W"


@dataclasses.dataclass
class Smi:
    """The fake nvidia-smi, as a scenario wants it.

    Persistence mode exits with its code, and status's query prints its answer.

    Attributes:
        pm: the exit code of -pm, persistence mode.
        status: the answer to status's query, which starts with pcie.
    """
    pm: int = 0
    status: str = f"{SMI_HEADER}\n{SMI_VALUES}\n"

    def fake(self):
        """Gives the fake's script.

        It is needed for every system the harness builds with nvidia-smi. It is used by reference().

        Returns:
            The script, bash, as FakeSystem.add_program() takes it.
        """
        return f"case $1 in\n    -pm) exit {self.pm} ;;\n    --query-gpu=pcie.*) printf '%s' {shlex.quote(self.status)} ;;\nesac\n"


def reference(*changes, hardware=None, modprobe=Modprobe(), smi=Smi(), base=fakesys.reference, **options):
    """Gives a build of the reference, changed, with its hardware simulated.

    The build runs base with the options, then the changes; the fake modprobe and nvidia-smi are
    as given, and hardware.py simulates the hardware as hardware says. It is needed for every
    system the harness runs on. It is used by every scenario.

    Args:
        *changes: functions of the FakeSystem, run in order after base.
        hardware: hardware.py's settings, as FakeSystem.simulate() takes them, or None for its
            defaults.
        modprobe: the fake modprobe.
        smi: the fake nvidia-smi, or None for not installed.
        base: the function that builds the reference: fakesys.reference() or desktop().
        **options: base's arguments.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as reference() was told.

        It is needed as the build reference() gives. It is used once for each fake system.

        Args:
            system: the FakeSystem to build on.
        """
        base(system, **options)
        system.add_program("modprobe", modprobe.fake())
        system.add_program("nvidia-smi", smi.fake() if smi else None, installed=smi is not None)
        for change in changes:
            change(system)
        system.simulate(**(hardware or {}))
    return build


def registers(**fields_by_address):
    """Gives a change that sets fields of devices' registers.

    It is needed for the scenarios whose devices differ from the reference's. It is used as a
    change for reference().

    Args:
        **fields_by_address: for each device's address, a dict {field: value}, as
            FakeSystem.set_pcie() takes them.

    Returns:
        A function that changes the FakeSystem it is given.
    """
    def change(system):
        """Sets the fields on a fake system.

        It is needed as the change registers() gives. It is used once for each fake system.

        Args:
            system: the FakeSystem to change.
        """
        for address, fields in fields_by_address.items():
            system.set_pcie(address, **fields)
    return change


def without(program):
    """Gives a change that uninstalls a fake program.

    It is needed for the scenarios without udevadm, update-grub and the like. It is used as a
    change for reference().

    Args:
        program: the program's name.

    Returns:
        A function that changes the FakeSystem it is given.
    """
    return lambda system: system.add_program(program, installed=False)


# A GPU in a slot below a root port, as in a desktop, with no switch above it: its two
# functions.
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"


def desktop(system):
    """Builds a desktop: a GPU in a slot right below a root port, with no switch above it.

    It is needed to show the failure for a port that isn't an eGPU's, and --force. It is used as
    reference()'s base for that scenario.

    Args:
        system: the FakeSystem to build on.
    """
    system.load_module("thunderbolt", clx=False)
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


# ---- scenarios

def slug(text):
    """Gives a check's label as it names the check's expected file: lowercase words and dashes.

    It is needed so that each check has a file of its own, named after what it checks. It is
    used by Scenario.check().

    Args:
        text: the label.

    Returns:
        The name's part, such as "no-box-json" for "no box, --json".
    """
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def read_expected(path):
    """Gives an expected file's text, or None when there is none.

    It is needed for every check. It is used by Scenario.check().

    Args:
        path: the file's path.

    Returns:
        The text, or None.
    """
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None


class Scenario:
    """One scenario: its runs, and the checks of each run against its expected file.

    The scenarios run side by side, so each keeps its lines until all have run; main() then
    prints them in order.

    Attributes:
        key: the first part of its checks' file names.
        name: the scenario's name, its header.
        lines: its checks' lines, each (verdict, what, detail), the verdict "ok" or "FAIL".
        folder: its scratch folder, which holds each of its systems.
    """

    def __init__(self, key, name):
        """Starts a scenario, with its scratch folder.

        It is needed for every scenario. It is used by main().

        Args:
            key: the first part of its checks' file names.
            name: the scenario's name.
        """
        self.key, self.name, self.lines = key, name, []
        self.folder = tempfile.mkdtemp(prefix="egpuctl-")

    def system(self, build):
        """Builds a fresh fake system in the scenario's folder.

        It is needed so that a run starts on a system no other run has changed. It is used for each
        run but those that follow another on its system, such as status after a lock.

        Args:
            build: the build, as reference() gives it.

        Returns:
            The FakeSystem.
        """
        system = fakesys.FakeSystem(os.path.join(tempfile.mkdtemp(dir=self.folder), "root"))
        build(system)
        return system

    def launch(self, system, *args, **options):
        """Runs egpuctl on a fake system built before.

        It is needed for the runs that follow another on one system, or need its run lock held. It
        is used by egpuctl() and the scenarios.

        Args:
            system: the FakeSystem to run on.
            *args: egpuctl's arguments.
            **options: launch()'s other arguments.

        Returns:
            The Run.
        """
        return launch(system, args, **options)

    def egpuctl(self, build, *args, **options):
        """Runs egpuctl on a fresh fake system.

        It is needed for every run on a system of its own. It is used by the scenarios and
        run_modes().

        Args:
            build: the build of the system.
            *args: egpuctl's arguments.
            **options: launch()'s other arguments.

        Returns:
            The Run.
        """
        return self.launch(self.system(build), *args, **options)

    def good(self, what):
        """Records a check that passed.

        It is needed so that the line prints with the scenario's others. It is used by check() and
        expect().

        Args:
            what: the check's line.
        """
        self.lines.append(("ok", what, ""))

    def bad(self, what, detail):
        """Records a check that failed.

        It is needed so that the line prints with the scenario's others. It is used by check(),
        expect(), waits() and main().

        Args:
            what: the check's line.
            detail: what went wrong, line by line.
        """
        self.lines.append(("FAIL", what, detail))

    def check(self, label, run, json_mode=False, known=None, volatile=()):
        """Checks a run against its expected file, or in an update takes it to write the file anew.

        The run must also pass the rules no file can change: no trouble in the harness, no
        hazard, an output made of its messages, its lock record's mode, times and inode number.
        With --update, a file is taken only where nothing but a text differs; with
        --update-all, wherever it differs. main() writes the files taken once every check has
        passed. It is needed for every run the harness makes, but for those that only prepare
        another, such as the lock before status. It is used by the scenarios and run_modes().

        Args:
            label: the check's name, which also names its file.
            run: egpuctl's Run.
            json_mode: whether egpuctl ran with --json.
            known: outputs shown by name, as block_lines() takes them, or None.
            volatile: pairs (text, placeholder), as view_of() takes them.
        """
        name = f"{self.key}.{slug(label)}.txt"
        path = os.path.join(EXPECTED, name)
        with files_lock:
            if name in used:
                self.bad(label, f"another check has the file {name}: give this one another label")
                return
            used.add(name)
        text, problems = view_of(run, json_mode, known or {}, volatile)
        if run.trouble:
            problems.insert(0, "the harness: " + run.trouble.strip())
        problems += [f"egpuctl caused a hazard: {e[1]}" for e in run.events if e[0] == "hazard"]
        if problems:
            self.bad(label, "\n".join(problems[:80]))
            return
        old = read_expected(path)
        if old == text:
            self.good(f"{label}: as expected")
            return
        changes = differences(name, (old or "").splitlines(), text.splitlines())
        texts_only = old is not None and skeleton(old) == skeleton(text)
        if MODE == "check" or MODE == "update" and not texts_only:
            if old is None:
                why = "no expected file: --update-all writes it, once the run is right"
            elif texts_only:
                why = "only its texts differ: --update writes it anew"
            else:
                why = "more than its texts differ: --update-all writes it anew, once the run is right"
            self.bad(label, f"{why}\n" + "\n".join(changes[:80]))
            return
        with files_lock:
            pending.append((path, text))
        self.good(f"{label}: to write anew\n" + "\n".join(changes[:80]))

    def expect(self, what, condition, detail=""):
        """Records a check of a condition.

        It is needed for the checks of times, which no expected file holds. It is used by the
        scenarios and waits().

        Args:
            what: the check's line.
            condition: whether it passed.
            detail: what went wrong, if it didn't.
        """
        if condition:
            self.good(what)
        else:
            self.bad(what, detail)

    def waits(self, run, points):
        """Checks H4: egpuctl waits where the lock needs it to, long enough and not much longer.

        After each point, egpuctl must wait at least as long as the lock needs there, and at
        most H4_SLACK s longer. It is needed because a lock that waits too little can fail, and
        one that waits much longer holds the computer up for nothing. It is used by the scenarios
        with the lock's waits.

        Args:
            run: egpuctl's Run.
            points: the points, each (what, a predicate for an event, the wait the lock needs
                there).
        """
        for what, wanted, least in points:
            took = gap_after(run, wanted)
            if took is None:
                self.bad(f"H4: the wait after {what}", "no such event, or none after it")
                continue
            self.expect(f"H4: after {what}, egpuctl waits {took:.2f} s: at least {least} s, at most {H4_SLACK} s more", least <= took <= least + H4_SLACK)


def index_of(events, wanted, start=0):
    """Gives the index of the first event that a predicate matches.

    It is needed to find an event in a timeline. It is used by gap_after().

    Args:
        events: a timeline.
        wanted: the predicate, a function of an event.
        start: the index to start at.

    Returns:
        The index, or None.
    """
    for i in range(start, len(events)):
        if wanted(events[i]):
            return i
    return None


def is_write(event, device, register, bits=0):
    """Tells whether an event is a write to a device's register, with any of some bits set.

    It is needed to find the lock's writes and the retrain in a timeline. It is used by the
    points of H4.

    Args:
        event: the event.
        device: the device's address.
        register: the register, as hardware.py names it, such as "CAP_EXP+30.w".
        bits: the bits, of which the value written must have one set; 0 for any value.

    Returns:
        True if it is.
    """
    return (event[0] == "write" and event[1] == device and event[2] == register and (not bits or int(event[4], 16) & bits != 0))


def gap_after(run, wanted):
    """Gives the time from an event to the next thing egpuctl does that has a time.

    What the hardware does meanwhile doesn't count, nor does a message, which has no time. It is
    needed to measure egpuctl's waits (H4, R1). It is used by Scenario.waits() and the scenario of
    udevadm settle.

    Args:
        run: a Run.
        wanted: a predicate for the event, a function of an event; its first match counts.

    Returns:
        The time in seconds, or None when there's no such event, or none after it.
    """
    i = index_of(run.events, wanted)
    if i is None or run.times[i] is None:
        return None
    for j in range(i + 1, len(run.events)):
        if run.times[j] is not None and run.events[j][0] != "hw":
            return run.times[j] - run.times[i]
    return None


# The scenarios, each (key, name, function, slow), in the order they print in.
scenarios = []


def scenario(key, name, slow=False):
    """Gives a decorator that adds a function to the scenarios.

    It is needed so that each scenario is a function under its name. It is used for each of
    them.

    Args:
        key: the first part of its checks' file names.
        name: the scenario's name, its header.
        slow: whether it takes long, so that it starts first.

    Returns:
        The decorator.
    """
    def register(function):
        """Adds a function to the scenarios.

        It is needed as the decorator scenario() gives. It is used once per scenario.

        Args:
            function: the scenario's function, which takes its Scenario.

        Returns:
            The function.
        """
        scenarios.append((key, name, function, slow))
        return function
    return register


# The words a check's name ends with, by the mode its run is in.
MODE_NAMES = {
    "terminal": "on the terminal",
    "json": "--json",
    "plan": "--plan lock",
}


def plan_of(args):
    """Gives the command line of link --lock's plan: link --plan lock and the same arguments.

    It is needed for the mode "plan". It is used by run_modes().

    Args:
        args: link --lock's arguments, starting with "link", "--lock".

    Returns:
        The plan's arguments, as a tuple.
    """
    return ("link", "--plan", "lock", *args[2:])


def run_modes(s, build, args, modes=("terminal",), label="", prefix=()):
    """Runs egpuctl in each mode, each on a fresh system, and checks each run.

    The modes are "terminal", "json" (--json) and "plan" (link --plan lock). It is needed so that
    a scenario runs a command in each of its modes, and checks each run, with one call. It is used
    by the scenarios of the lock and of prepare.

    Args:
        s: the Scenario.
        build: the build of the system.
        args: egpuctl's arguments.
        modes: the modes.
        label: what the checks' names start with, or "".
        prefix: what goes before the command, as launch() takes it.

    Returns:
        A dict {mode: egpuctl's Run}.
    """
    runs = {}
    for mode in modes:
        command = plan_of(args) if mode == "plan" else args
        flags = ["--json"] if mode == "json" else []
        got = runs[mode] = s.egpuctl(build, *command, *flags, prefix=prefix)
        s.check(", ".join(part for part in (label, MODE_NAMES[mode]) if part), got, json_mode=mode == "json")
    return runs


# link --lock 4: the lock at Gen4, as the user runs it.
LOCK_4 = ("link", "--lock", "4")

# link --lock 3.
LOCK_3 = ("link", "--lock", "3")

# The retrain, a point of H4: the write of the port's Retrain Link bit.
RETRAIN = ("the retrain", lambda e: is_write(e, PORT, "CAP_EXP+10.w", 0x0020))

# Whether an event is the lock's write of the GPU's Link Control 2.
GPU_LOCK = lambda e: is_write(e, GPU, "CAP_EXP+30.w")

# Runs egpuctl as a user other than root, inside the test's namespace.
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")


# -- the reference, and the reference changed

@scenario("lock-reference", "the reference, link --lock 4, with --json and the plan; its waits (H4)")
def _(s):
    """Checks link --lock 4 on the reference, with --json and its plan, and its waits.

    egpuctl must wait after the retrain and after udev's settle as long as the lock needs (H4),
    and take no longer than LOCK_TIME in all. It is needed because this is the run the user
    makes every boot. It runs once, from main().

    Args:
        s: the Scenario.
    """
    runs = run_modes(s, reference(), LOCK_4, modes=("terminal", "json", "plan"))
    points = (
        (*RETRAIN, 0.4),
        ("udev's settle once the driver is loaded", lambda e: e == ("call", "udevadm", "settle", "--timeout=30"), 2.0),
    )
    s.waits(runs["terminal"], points)
    took = runs["terminal"].took
    s.expect(f"H4: egpuctl's whole run takes {took:.1f} s, at most {LOCK_TIME} s", took <= LOCK_TIME)


@scenario("lock-gen3", "link --lock 3: GEN 3, which the link trains at")
def _(s):
    """Checks link --lock 3 and its plan: the link trains at Gen3, below its Gen4.

    It is needed for a generation other than the one the user locks. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(), LOCK_3, ("terminal", "plan"))


@scenario("aspm-on", "ASPM on everywhere: turned off, link by link")
def _(s):
    """Checks a lock with ASPM on in every device of the path and the audio function, and its plan.

    It is needed because the lock turns ASPM off on both ends of each link of the path. It runs
    once, from main().

    Args:
        s: the Scenario.
    """
    aspm = {
        PORT: dict(aspm=2),
        GPU: dict(aspm=3),
        GPU_AUDIO: dict(aspm=2),
        SWITCH: dict(aspm=1),
        ROOT_PORT: dict(aspm=2),
    }
    run_modes(s, reference(registers(**aspm)), LOCK_4, ("terminal", "plan"))


def odd_power(system):
    """Changes four devices' power/control, and two devices' power states.

    The port's power/control is "on" already, the GPU's audio function has none, the switch's has
    a control code in it, and the root port's is a folder. The root port is in D3hot, and the
    switch has no power_state. It is needed for the warnings about the path's power management. It
    is used as a change for reference() in that scenario.

    Args:
        system: the FakeSystem to change.
    """
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")
    system.set_folder(f"/sys/{system.devices[ROOT_PORT]}/power/control")
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, None)


@scenario("power-odd", "power/control on, missing, odd or a folder, and a power state D3hot or missing: warnings of the folder and of D3hot")
def _(s):
    """Checks a lock with odd power/control files and power states, and its plan.

    It is needed because the lock keeps the path awake through these files. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(odd_power), LOCK_4, ("terminal", "plan"))


@scenario("no-smi-udevadm", "neither nvidia-smi nor udevadm installed: a warning, and no settle")
def _(s):
    """Checks a lock without nvidia-smi and without udevadm, and its plan.

    It is needed because both are optional for the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(without("udevadm"), smi=None), LOCK_4, ("terminal", "plan"))


def second_gpu(system):
    """Adds a second NVIDIA GPU, below another of the switch's downstream ports.

    It is needed for the scenario of two GPUs. It is used as a change for reference().

    Args:
        system: the FakeSystem to change.
    """
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


@scenario("two-gpus", "two GPUs: the lock stops; --gpu picks one")
def _(s):
    """Checks a lock with two GPUs: without a choice it stops, and --gpu picks one.

    It is needed because a lock must never guess the GPU. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(second_gpu), LOCK_4, ("terminal", "json"), label="no choice")
    run_modes(s, reference(second_gpu), (*LOCK_4, "--gpu", GPU), ("terminal", "plan"), label="--gpu")


@scenario("root-port", "a root port above the GPU: the lock stops; --force goes on")
def _(s):
    """Checks a lock on a desktop GPU: it stops, and with --force it goes on, and its plan.

    It is needed because the lock is meant for an eGPU's switch port. It runs once, from main().

    Args:
        s: the Scenario.
    """
    build = reference(base=desktop, hardware=dict(gpu=DESKTOP_GPU, port=ROOT_PORT, box=None))
    run_modes(s, build, LOCK_4, label="no --force")
    run_modes(s, build, (*LOCK_4, "--force"), ("terminal", "plan"), label="--force")


# -- the hardware's part

@scenario("lock-ignored", "GEN 3, but the hardware ignores the lock: the link stays at Gen4, a failure")
def _(s):
    """Checks a lock at Gen3 that the hardware ignores: it fails.

    It is needed because a lock that doesn't take must never load the driver. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(retrain="ignores")), LOCK_3, ("terminal", "json"))


@scenario("below-gen", "the link trains below GEN: a warning, and the run goes on")
def _(s):
    """Checks a lock whose link trains at Gen3, below the Gen4 locked.

    It is needed because a link slower than GEN is safe, so egpuctl only warns. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(train_at=3)), LOCK_4)


@scenario("gpu-dies", "the GPU dies at the retrain: a failure, and the driver isn't loaded")
def _(s):
    """Checks a lock whose GPU dies at the retrain: it fails, no driver loaded.

    It is needed because the driver must never load on a GPU that is gone. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(retrain="dies")), LOCK_4, ("terminal", "json"))


@scenario("keeps-training", "the link keeps training: two warnings, after the waits (H4)", slow=True)
def _(s):
    """Checks a lock whose link never finishes training, and its waits (H4).

    It is needed because the lock waits for the training twice, before the retrain and after it,
    each time for 40 polls at most. It runs once, from main(), among the first, as it is slow.

    Args:
        s: the Scenario.
    """
    runs = run_modes(s, reference(registers(**{PORT: dict(training=True)})), LOCK_4)
    s.waits(runs["terminal"], (("the lock's writes", GPU_LOCK, 4.0), (*RETRAIN, 4.4)))


@scenario("slow-retrain", "a retrain that takes 0.25 s: polled every 0.1 s (H4)")
def _(s):
    """Checks a lock whose retrain takes 0.25 s, and the wait after it (H4).

    It is needed because the lock polls the training, and must wait as long as it takes. It
    runs once, from main().

    Args:
        s: the Scenario.
    """
    runs = run_modes(s, reference(hardware=dict(training_ms=250)), LOCK_4)
    s.waits(runs["terminal"], ((*RETRAIN, 0.6),))


# -- the driver's part

@scenario("driver-undoes", "the driver undoes the lock and turns ASPM on: warnings, the lock written again and ASPM off again")
def _(s):
    """Checks a lock whose driver undoes the lock and turns ASPM on.

    Once the driver is loaded, egpuctl writes the lock again and turns ASPM off again. It is needed
    because the lock must hold whatever the driver writes as it loads. It runs once, from main().

    Args:
        s: the Scenario.
    """
    driver = dict(writes=[[PORT, "CAP_EXP+30.w", 0x0044], [GPU, "CAP_EXP+30.w", 0x0005], [GPU, "CAP_EXP+10.w", 0x0042]])
    run_modes(s, reference(hardware=dict(driver=driver)), LOCK_4)


@scenario("driver-gen5", "the driver retrains the link at Gen5: a warning, and the run goes on")
def _(s):
    """Checks a lock whose driver retrains the link at Gen5: a warning, and on.

    It is needed for the check of the link's speed once the driver is loaded. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(driver=dict(speed=5))), LOCK_4)


@scenario("driver-link-down", "the link goes down as the driver loads: a failure before step 4's writes (H1)")
def _(s):
    """Checks a lock whose link goes down as the driver loads: it fails before step 4's writes.

    egpuctl checks the target again once the driver is loaded (H1). It is needed because
    nothing must be written to a link that is gone. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(driver=dict(down=True))), LOCK_4)


@scenario("nvidia-fails", "nvidia doesn't load: modprobe's message, then a failure")
def _(s):
    """Checks a lock whose nvidia module doesn't load: modprobe's message, a failure.

    It is needed because a failed load must say why. It runs once, from main().

    Args:
        s: the Scenario.
    """
    output = "modprobe: ERROR: could not insert 'nvidia': No such device\n"
    run_modes(s, reference(modprobe=Modprobe(("nvidia",), output, 1)), LOCK_4, ("terminal", "json"))


@scenario("uvm-fails", "nvidia_uvm doesn't load: modprobe's lines as one warning, another after it, and the run goes on")
def _(s):
    """Checks a lock whose nvidia_uvm doesn't load: warnings, and on.

    It is needed because only nvidia itself is needed for the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    output = (
        "modprobe: FATAL: Module nvidia_uvm not found in directory /lib/modules/7.2.9-1-MANJARO\n"
        "modprobe: a second line\n"
    )
    run_modes(s, reference(modprobe=Modprobe(("nvidia_uvm",), output, 1)), LOCK_4)


@scenario("modprobe-fails", "modprobe fails, but the modules are there: the driver counts as loaded, as /sys/module shows it")
def _(s):
    """Checks a lock whose modprobe fails though the modules load: loaded.

    It is needed because a module counts as loaded by /sys/module, not by modprobe's exit code.
    It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(modprobe=Modprobe(exits=1)), LOCK_4)


# -- the checks before anything is written

@scenario("driver-loaded", "the driver loaded already: three of the lock's four explanations, and when it loaded")
def _(s):
    """Checks a lock with the driver loaded already, which stops it.

    Both blocks are in place, or one is missing, or the kernel log doesn't say when the driver
    loaded. It is needed because the lock must never change the link under a loaded driver, and
    must say why the driver loaded. It runs once, from main().

    Args:
        s: the Scenario.
    """
    for label, change in (
        ("both blocks in place", lambda system: None),
        ("no block file", lambda system: system.set_block_file(None)),
        ("no boot blacklist", lambda system: system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")),
        ("the kernel log doesn't say when", lambda system: system.set_kernel_log(fakesys.kernel_log(*fakesys.BOOT_LOG))),
    ):
        modes = ("terminal", "json") if label == "both blocks in place" else ("terminal",)
        run_modes(s, reference(change, driver=True), LOCK_4, modes, label=label)


@scenario("checks-stop", "no box, a GPU bound to vfio-pci, a port that reads as all ones, GEN above what the port supports: failures")
def _(s):
    """Checks a lock where its checks stop it, with --json and the plan.

    It is needed because each check must stop the lock before anything is written. It runs
    once, from main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("no box", reference(box=False)),
        ("bound to vfio-pci", reference(lambda system: system.bind(GPU, "vfio-pci"))),
        ("the port all ones", reference(lambda system: system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE))),
        ("a port of Gen3", reference(registers(**{PORT: dict(max_speed=3, speed=3)}))),
    ):
        run_modes(s, build, LOCK_4, ("terminal", "json", "plan"), label=label)


@scenario("clx-no-block", "USB4 low-power states on, and no block file: warnings")
def _(s):
    """Checks a lock with USB4's low-power states on and no block file: warnings, and its plan.

    It is needed because both are risks the lock warns of, and goes on. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(lambda system: system.set_block_file(None), clx=True), LOCK_4, ("terminal", "plan"))


@scenario("preflight", "not root, and kernel lockdown: the preflight stops the lock")
def _(s):
    """Checks a lock not as root, and under kernel lockdown.

    It is needed because both must stop it before anything else. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(), LOCK_4, ("terminal", "json"), label="not root", prefix=AS_USER)
    run_modes(s, reference(lambda system: system.set_lockdown("integrity")), LOCK_4, ("terminal", "json"), label="lockdown")


@scenario("l1ss", "L1 PM Substates: their enable bits turned off in Control 1")
def _(s):
    """Checks a lock with L1 PM Substates on: their enable bits off, in Control 1.

    The Capabilities register, which is read-only, keeps its value. It is needed because L1
    substates on the path are a risk the lock removes. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(registers(**{GPU: dict(l1ss=0x4000000f), GPU_AUDIO: dict(l1ss=0x5), PORT: dict(l1ss=0x0), ROOT_PORT: dict(l1ss=0x3)})), LOCK_4)


@scenario("audio-silent", "a GPU function that doesn't answer: not written (H3)")
def _(s):
    """Checks a lock whose GPU audio function doesn't answer, and its plan.

    egpuctl doesn't write a register that can't be read (H3). It is needed because a write puts back
    the bits it doesn't change as they were read, and all ones, which this function reads as, is no
    value to put back. It runs once, from main().

    Args:
        s: the Scenario.
    """
    silent = reference(lambda system: system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE))
    run_modes(s, silent, LOCK_4, ("terminal", "plan"))


def read_terminal(fd, chunks):
    """Reads what a run writes to a terminal, until every process has closed the terminal.

    It is needed so that a run on a terminal can't block on a full pty. It is used by
    on_terminal(), in a thread of its own.

    Args:
        fd: the pty's master side.
        chunks: the list to which the bytes read are added.
    """
    while True:
        try:
            data = os.read(fd, 4096)
        except OSError:
            # EIO: every process has closed it.
            return
        if not data:
            return
        chunks.append(data)


def on_terminal(s, build, args):
    """Runs egpuctl with stdout a terminal, a pty, and gives back what it did.

    It is needed because link --lock prints its closing text only on a terminal. It is used for the
    scenario of that text.

    Args:
        s: the Scenario.
        build: the build of the system.
        args: the arguments.

    Returns:
        The Run, with stdout the bytes as written to the terminal.
    """
    master, slave = os.openpty()
    tty.setraw(slave)
    chunks = []
    reader = threading.Thread(target=read_terminal, args=(master, chunks))
    reader.start()
    try:
        run = s.launch(s.system(build), *args, stdout=slave)
    finally:
        os.close(slave)
        reader.join()
        os.close(master)
    run.out = b"".join(chunks)
    return run


@scenario("pty", "on a terminal: the closing text after the messages")
def _(s):
    """Checks link --lock 4 on a terminal: its closing text after its messages.

    It is needed because the closing text tells the user what to do next. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    s.check("on a terminal", on_terminal(s, reference(), LOCK_4))


# -- signals, a box that comes back, writes refused, programs that hang, the run lock

@scenario("ctrl-c-lock", "Ctrl+C during the lock: held until the lock is done (R3)")
def _(s):
    """Checks a Ctrl+C during the lock's writes: egpuctl finishes the lock, then stops (R3).

    It is needed because a Ctrl+C must not leave the lock half made, nor let the driver load. It
    runs once, from main().

    Args:
        s: the Scenario.
    """
    hold = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="signal", signal="INT")])
    run_modes(s, reference(hardware=hold), LOCK_4, ("terminal", "json"))


@scenario("ctrl-c-driver", "Ctrl+C while the driver loads: held to the end of step 4 (R3)")
def _(s):
    """Checks a Ctrl+C while the driver loads: egpuctl holds it to the end of step 4 (R3).

    It is needed because the driver must be checked once it is loaded. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    hold = dict(events=[dict(on=dict(driver=["nvidia"]), do="signal", signal="INT")])
    run_modes(s, reference(hardware=hold), LOCK_4)


@scenario("replug", "the box drops and comes back during the lock: the lock stops before the retrain (H1)")
def _(s):
    """Checks a box that drops and comes back during the lock: egpuctl stops (H1).

    The registers of a box that came back are as they start out, so its link isn't locked, and
    loading the driver would be a hazard. It is needed because a driver on a link that isn't locked
    is what resets the computer. It runs once, from main().

    Args:
        s: the Scenario.
    """
    replug = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="replug")])
    run_modes(s, reference(hardware=replug), LOCK_4, ("terminal", "json"))


@scenario("refused", "the kernel refuses the port's writes: the lock stops at Link Control 2")
def _(s):
    """Checks a port whose writes the kernel refuses: egpuctl stops at the lock.

    Loading the driver on the link that wasn't locked would be a hazard. It is needed because a
    lock that wasn't written must never load the driver. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, reference(hardware=dict(refuse=[PORT])), LOCK_4, ("terminal", "json"))


@scenario("settle-hangs", "udevadm settle hangs: stopped at its time limit, and the run goes on (R1)", slow=True)
def _(s):
    """Checks a udevadm settle that hangs: egpuctl stops it after 15 s and goes on (R1).

    It is needed because no program may hold the lock up for good. It runs once, from main(),
    among the first, as it is slow.

    Args:
        s: the Scenario.
    """
    hang = reference(lambda system: system.add_program("udevadm", "[[ $2 == --timeout=10 ]] && exec sleep 20\n"))
    runs = run_modes(s, hang, LOCK_4)
    took = gap_after(runs["terminal"], lambda e: e == ("call", "udevadm", "settle", "--timeout=10"))
    s.expect(f"R1: egpuctl stops it after 15 s, {took or 0:.1f} s", took is not None and 15 <= took < 17)


@scenario("busy", "another egpuctl holds the run lock: link --lock stops right after the preflight (H7)")
def _(s):
    """Checks link --lock while another egpuctl holds the run lock: it stops before anything (H7).

    It is needed because two runs at once would write the same registers. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    system = s.system(reference())
    with system.hold_run_lock():
        got = s.launch(system, *LOCK_4)
    s.check("on the terminal", got)


# -- status

@scenario("status", "status, the reference ready to lock; no box; supergfxd; a GPU that doesn't answer")
def _(s):
    """Checks status on the reference ready to lock, and in three other states.

    It is needed because status is what the user reads before the lock. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("ready to lock", reference()),
        ("no box", reference(box=False)),
        ("supergfxd enabled", reference(lambda system: system.set_services(enabled=("supergfxd.service",)))),
        ("the GPU doesn't answer", reference(lambda system: system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE))),
    ):
        s.check(label, s.egpuctl(build, "status"))


@scenario("status-locked", "status after a lock: the lock that applies, and nvidia-smi's numbers")
def _(s):
    """Checks status after a lock: the lock that applies, nvidia-smi's lines, no file changed.

    The lock record's uptime, which status shows, differs from run to run. It is needed because
    status is what the user reads after the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    system = s.system(reference())
    s.launch(system, *LOCK_4)
    with open(system.path("/" + RECORD), encoding="ascii") as f:
        record = json.load(f)
    shown = texts.RECORD_DONE.format(text=record["text"], uptime=record["uptime"])
    masked = texts.RECORD_DONE.format(text=record["text"], uptime="<uptime>")
    s.check("on the terminal", s.launch(system, "status"), volatile=[(shown, masked)])


@scenario("status-driver", "status, the driver loaded and the link not locked: no nvidia-smi")
def _(s):
    """Checks status with the driver loaded and no lock: no nvidia-smi.

    It is needed because nvidia-smi wakes the GPU, which on an unlocked link can reset the computer.
    It runs once, from main().

    Args:
        s: the Scenario.
    """
    s.check("on the terminal", s.egpuctl(reference(driver=True), "status"))


# -- system --prepare and --restore

def fresh(system):
    """Makes the reference's files as before any prepare: no block file, no parameters in GRUB's.

    GRUB's menu is built without the parameters too; the kernel's command line keeps them, as
    prepare doesn't read it. It is needed for prepare's scenarios on a fresh computer. It is used as
    a change for reference().

    Args:
        system: the FakeSystem to change.
    """
    system.set_block_file(None)
    system.set_file("/etc/default/grub", fakesys.grub_file(params=False))
    system.rebuild_menu()


# system --prepare.
PREPARE = ("system", "--prepare")

# system --restore.
RESTORE = ("system", "--restore")


@scenario("prepare", "system --prepare: on the reference, on a fresh computer, and with grub-mkconfig")
def _(s):
    """Checks system --prepare, on the terminal and with --json.

    It is needed because prepare changes how the computer boots. It runs once, from main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("the reference", reference()),
        ("fresh", reference(fresh)),
        ("grub-mkconfig", reference(fresh, without("update-grub"))),
    ):
        run_modes(s, build, PREPARE, ("terminal", "json"), label=label)


@scenario("prepare-fails", "system --prepare without /etc/default/grub, or without its line: failures")
def _(s):
    """Checks system --prepare without the GRUB file, or without its line.

    It is needed because prepare must stop where it can't add the parameters. It runs once,
    from main().

    Args:
        s: the Scenario.
    """
    for label, change in (
        ("no GRUB file", lambda system: system.set_file("/etc/default/grub", None)),
        ("no GRUB_CMDLINE_LINUX_DEFAULT", lambda system: system.set_file("/etc/default/grub", "GRUB_TIMEOUT=5\n")),
    ):
        run_modes(s, reference(fresh, change), PREPARE, ("terminal", "json"), label=label)


@scenario("restore", "system --restore: on the reference")
def _(s):
    """Checks system --restore, on the reference.

    It is needed because restore changes how the computer boots. It runs once, from main().

    Args:
        s: the Scenario.
    """
    s.check("the reference", s.egpuctl(reference(), *RESTORE))


# -- the command line

@scenario("cli", "the command line: grammar errors, help and unknown commands (S3)")
def _(s):
    """Checks the command line: grammar errors and their exit codes, help and unknown commands.

    egpuctl takes its arguments by a fixed grammar (S3), so a word too many fails. Its help
    shows in the expected files by its name, as the cli test checks it. It is needed because a
    mistyped command must change nothing. It runs once, from main().

    Args:
        s: the Scenario.
    """
    system = s.system(reference())
    known = {
        "egpuctl help": s.launch(system, "help").out,
        "egpuctl link help": s.launch(system, "link", "help").out,
    }
    for label, args in (
        ("link --lock 5", ("link", "--lock", "5")),
        ("an unknown command", ("frobnicate",)),
        ("no command", ()),
        ("the help command", ("help",)),
        ("-h", ("-h",)),
        ("--help", ("--help",)),
        ("a word too many", ("link", "--lock", "4", "extra")),
    ):
        s.check(label, s.egpuctl(reference(), *args), known=known)
        if args[:1] == ("link",):
            s.check(f"{label}, --json", s.egpuctl(reference(), *args, "--json"), json_mode=True)


def main():
    """Runs the scenarios side by side, then prints their lines in order, and sums up.

    The slow ones start first. Trouble in the harness itself fails the scenario it happens in,
    not the rest. An expected file that no check has is then a failure, except with --update-all,
    which removes it. Either update changes the files only once every check has passed, so that they
    never hold half an update. It is needed because most of a scenario's time is egpuctl's waits,
    so one after the other they would take far longer. It runs once, as the script starts.
    """
    results = {}
    lock = threading.Lock()

    def go(index, key, name, function):
        """Runs one scenario, and keeps it under its index.

        It is needed as the work of one thread. It is used once per scenario.

        Args:
            index: the scenario's place in the order they print in.
            key: the first part of its checks' file names.
            name: its name.
            function: its function.
        """
        s = Scenario(key, name)
        try:
            function(s)
        except Exception as e:
            # The harness's own trouble fails this scenario, not the rest.
            s.bad("the harness itself", "".join(traceback.format_exception(e)))
        finally:
            shutil.rmtree(s.folder, ignore_errors=True)
        with lock:
            results[index] = s

    os.makedirs(EXPECTED, exist_ok=True)
    # The slow ones first, so that they don't finish last.
    ordered = sorted(enumerate(scenarios), key=lambda item: not item[1][3])
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for index, (key, name, function, _) in ordered:
            pool.submit(go, index, key, name, function)
    failed = False
    for index in range(len(scenarios)):
        s = results[index]
        print(f"== {s.name}")
        for verdict, what, detail in s.lines:
            if verdict == "ok":
                ok(what)
            else:
                failed = True
                fail(what, detail)
    stale = sorted(name for name in os.listdir(EXPECTED) if name not in used)
    if stale and MODE != "update-all":
        print("== expected files that no check has")
        for name in stale:
            fail(f"{name}: no check has it", "--update-all removes it, once every check passes")
        failed = True
    if MODE != "check" and (pending or stale):
        print("== the expected files")
        if failed:
            fail("none written anew or removed", "a check failed: once it passes, run the harness again")
        else:
            for path, text in sorted(pending):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                ok(f"{os.path.basename(path)}: written anew")
            for name in stale:
                os.remove(os.path.join(EXPECTED, name))
                ok(f"{name}: removed")
    finish()


main()
