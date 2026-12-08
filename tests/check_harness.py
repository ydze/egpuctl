"""Compares egpuctl with v4, each run on its own copy of a simulated laptop: the harness.

Each scenario builds this laptop in some state, runs v4 on one copy and egpuctl on another, and
compares what each did: its exit code, what it printed, its timeline and every file of the fake
system afterwards. It is needed because v4 is the source of truth for what egpuctl does: where
the two differ, and the difference isn't one of the deliberate changes under Feature parity in
docs/parity.md, egpuctl is wrong. It runs as CTest's test harness, in every build.

v4 runs unchanged, as the user runs it with sudo: by its own path, with a clean environment
(sudo's has no INVOCATION_ID, which would make v4 act as a service). The fake system
(fakesystem/) mounts its fakes over the real paths, v4's setpci, logger and dmesg among them
(v4tools.py), and hardware.py serves the devices' registers and power/control: it plays the
hardware's part, the retrain, a lock the hardware ignores, a GPU that dies, a box that comes
back, a write the kernel refuses, the driver's changes as it loads.

The timeline is everything a run did, in order: each message it logged, each program it ran,
each write to a register or a power/control, and what the hardware did, as hardware.py saw it.
What egpuctl must do is worked out from what v4 did, with the deliberate changes, named where a
scenario relies on one; anything else that differs fails. Always: egpuctl's names where v4 named
itself, egpuctl's sync right before the retrain (R4), its run lock and its lock record. On the
terminal both print their messages by the same rules, which the harness checks on v4's output
too.

For egpuctl's new parts, v4 is the reference as well: the dry run must plan exactly the writes
and programs v4's run made; the JSON lines must carry v4's messages, and the result code of v4's
stopping point; a held Ctrl+C must finish the lock as v4 does without one. Where egpuctl stops on
purpose and v4 doesn't (H1, a write the kernel refuses), the simulator shows v4 then loading the
driver on an unlocked link: a hazard, which the laptop would answer with a reset. egpuctl must
never cause one. H4: where v4 sleeps, egpuctl waits as long, and never much longer than v4. The
scenarios run side by side, as most of their time is v4's sleeps and process starts.

Usage: check_harness.py EGPUCTL V4

EGPUCTL is the egpuctl built, and V4 is v4's script, reference/egpu-linklock-v4.sh. It prints a
header per scenario, one line per check under it, then a last line that sums up. Exits with 0
when every check passed, 1 otherwise.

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
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT, SWITCH, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie

# The egpuctl built and v4's script, as CTest gives them.
egpuctl, v4 = sys.argv[1], sys.argv[2]

# group.py, which starts v4 and egpuctl in a process group of their own, as a terminal does.
GROUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakesystem", "group.py")

# How many scenarios run at once.
WORKERS = min(10, os.cpu_count() or 1)

# ---- v4 itself: what it calls itself, and the texts the harness looks for in what it did

# v4's script, from which those texts are taken.
script = open(v4, encoding="utf-8").read()


def v4_text(pattern, lines=False):
    """Gives the first group of a pattern's first match in v4's script, or stops the harness.

    It is needed so that the texts the harness looks for come from v4 itself: a v4 without one
    stops the harness at once, with the pattern. It is used for each of them.

    Args:
        pattern: the regular expression, with one group; ^ and $ match at each line.
        lines: whether . matches a line break too.

    Returns:
        The group's text.
    """
    match = re.search(pattern, script, re.M | (re.S if lines else 0))
    if match is None:
        sys.exit(f"check_harness.py: v4 has no {pattern!r}")
    return match.group(1)


# v4's CMD, as it names itself when it runs by its path, as here.
V4_CMD = f"sudo bash {os.path.basename(v4)}"

# v4's usage, which it prints for help and for a command it doesn't know.
V4_USAGE = v4_text(r"^usage\(\) \{\n  cat <<EOF\n(.*?)\nEOF$", True).replace("$CMD", V4_CMD)

# v4's warning when the link is still training after its wait.
STILL_TRAINING = v4_text(r'wait_training \|\| warn "(Link was still training .*?)"$')

# The start of v4's warning when it can't keep a device awake.
AWAKE_FAILED = v4_text(r'warn "(Could not disable runtime suspend on )\$dev"')

# v4's warning when a setpci write fails: its groups are the device, the write and setpci's output.
SETPCI_FAILED = re.compile(re.escape(v4_text(r'warn "(setpci -s )\$1 \$2 failed: \$out"')) + r"(\S+) (\S+) failed: (.*)", re.S)

# v4's warning when nvidia-smi isn't installed.
SMI_MISSING = v4_text(r'warn "(nvidia-smi not found; clocks untouched)"')

# The step in which v4's status showed its automatic setup.
SETUP_STEP = "== " + v4_text(r'step "(Automatic setup)"')

# The last line of v4's closing text after prepare, which points to install.
AUTOMATICALLY = v4_text(r"^(   To have that happen automatically instead:  \$CMD install)$")

# What v4's undo says when it removed its copy in /usr/local/sbin.
REMOVED_COPY = "== " + v4_text(r'step "(Removed )\$INSTALL_BIN"') + "/usr/local/sbin/egpu-linklock"

# v4's failure when the GPU stops answering after the driver loaded.
LOST_AFTER_LOAD = v4_text(r'check_alive \|\| die "(The GPU stopped answering .*?)"$')

# The end of v4's failure for several GPUs, which names EGPU_GPU.
SEVERAL = v4_text(r'(Choose one: sudo EGPU_GPU=<address> \.\.\.)"')


def as_egpuctl(text):
    """Gives a text of v4's as egpuctl words it.

    The changes are those under Feature parity: the commands named inside messages, the
    program's name and the journal's tag. egpuctl's commands go where v4 named its own: system
    --prepare for install and prepare, link --lock 4 for run 4 none; and egpuctl's tag goes in
    the reset hints and in the search for the driver's messages. It is needed for everything
    egpuctl must say where v4 said it. It is used for every message and closing text of v4's.

    Args:
        text: v4's text.

    Returns:
        The text in egpuctl's words.
    """
    return (text.replace(f"'{V4_CMD} install' (or 'prepare')", "'sudo egpuctl system --prepare'").replace(f"{V4_CMD} install", "sudo egpuctl system --prepare").replace(f"{V4_CMD} run 4 none", "sudo egpuctl link --lock 4").replace(V4_CMD, "sudo egpuctl").replace("|egpu-linklock'", "|egpuctl'").replace("-t egpu-linklock   (how far this script got)", "-t egpuctl   (how far egpuctl got)"))


def as_egpuctl_args(args, dry=False):
    """Gives v4's command line as egpuctl takes it.

    run GEN none becomes link --lock GEN, prepare system --prepare, uninstall and undo system
    --restore, and with dry their plans, with --plan; the options after them stay as they are.
    Any other command line stays as it is. It is needed so that each scenario gives v4's command
    line, and egpuctl's comes from it. It is used for every run of egpuctl.

    Args:
        args: v4's arguments.
        dry: whether to give the plan's command line.

    Returns:
        egpuctl's arguments, as a tuple.

    Raises:
        Inconsistent: for v4's run with clocks other than none, which link --lock doesn't take.
    """
    command, *rest = args or ("",)
    if command == "run":
        gen, clocks_, *rest = rest
        if clocks_ != "none":
            raise Inconsistent(f"egpuctl has no counterpart of v4's run {gen} {clocks_}: link --lock takes no clocks")
        return ("link", *(("--plan", "lock") if dry else ("--lock",)), gen, *rest)
    if command in ("prepare", "uninstall", "undo"):
        word = "prepare" if command == "prepare" else "restore"
        return ("system", *(("--plan", word) if dry else ("--" + word,)), *rest)
    return tuple(args)


# The result codes (Interface): v4's stopping points, each as (a pattern of its message in
# egpuctl's words, the code).
CODES = [
    (r"Please run with sudo\.", "not-root"),
    (r"Kernel lockdown is on", "lockdown"),
    (r"Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running", "busy"),
    (r"The NVIDIA driver is already loaded", "driver-already-loaded"),
    (r"No NVIDIA GPU on the PCI bus", "no-gpu"),
    (r"Several NVIDIA GPUs found", "several-gpus"),
    (r"GPU address '.*' not found", "gpu-not-found"),
    (r"The GPU is already bound to", "gpu-bound"),
    (r"Cannot read the PCIe capability of", "port-unreadable"),
    (r"above the GPU is a .*, not an eGPU switch port", "not-switch-port"),
    (r"Gen\d is above what this link supports", "gen-too-high"),
    (r"Could not write Link Control 2 on|Could not trigger link retraining on", "write-failed"),
    (r"The GPU did not come back after retraining", "gpu-lost-after-retrain"),
    (r"the lock did not take", "lock-not-taken"),
    (r"Loading the nvidia module failed", "driver-load-failed"),
    (r"The GPU stopped answering after the driver loaded|since the lock\.", "gpu-lost-after-load"),
    (r"since the checks\.|no longer answers as an NVIDIA GPU|is no longer the port above", "gpu-changed"),
    (r"^Stopped by SIG", "interrupted"),
    (r"must be|doesn't take|is given twice|--gpu needs|^egpuctl \S+ needs|takes one action|--plan needs", "bad-arguments"),
    (r"/etc/default/grub not found", "grub-file-missing"),
    (r"No GRUB_CMDLINE_LINUX_DEFAULT line", "no-grub-cmdline"),
    (r"Neither update-grub nor grub-mkconfig found", "no-grub-tool"),
    (r"Updating GRUB failed", "grub-update-failed"),
]


def code_of(text):
    """Gives the result code of a failure, by its message.

    It is needed for the result line egpuctl must print with --json where v4 failed. It is used
    by result_of().

    Args:
        text: the failure's message, in egpuctl's words.

    Returns:
        The code, or a text that names no code, so that the check fails.
    """
    for pattern, code in CODES:
        if re.search(pattern, text):
            return code
    return "(no code for this failure)"


# ---- egpuctl's own words, where it does what v4 didn't (texts.h)

# What the titles of a plan's steps end with.
DRY = " (dry run)"

# A plan's last line, and the text of its result.
DRY_DONE = "Dry run: nothing was changed."

# What the plan says after the retrain's write, of the checks that follow it; {} is the speed.
CHECK_LOCK = "Would then wait for the link to train and check that the GPU answers, at {} or below"

# What the plan says at the end of step 4, of the checks once the driver is loaded.
CHECK_DRIVER = "Would then keep the path awake, restore the lock and turn ASPM off again where the driver changed them, and check that the GPU still answers"

# What the plan says of the clocks, which link --lock leaves alone.
KEEP_CLOCKS = "Would leave clocks and power at driver defaults"

# The lock record's path.
RECORD_FILE = "/run/egpuctl/state.json"

# What the plan says of the lock record, at its end.
WOULD_RECORD = f"Would record how the run ended in {RECORD_FILE}"

# What status says when this boot has no lock record.
NO_RECORD = "In this boot: no lock recorded ('sudo egpuctl link --lock 4' locks the link and loads the driver)"

# What status says when the lock still applies.
APPLIES = "The lock still applies: the same GPU, and Link Control 2 still holds it"

# What status says when it doesn't run nvidia-smi because the link isn't locked.
NOT_LOCKED = "nvidia-smi not run: the link isn't locked, so waking the GPU could reset the laptop"

# The failure while another egpuctl holds the run lock (H7).
BUSY = "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished."

# The failure when the GPU went away or came back after the checks (H1).
GPU_GONE = f"The GPU {GPU} went away or came back since the checks. Nothing more is written, and the driver was NOT loaded. Run it again once the box has settled."

# The failure after a Ctrl+C held through the lock (R3).
STOPPED_LOCK = "Stopped by SIGINT, held until the lock was done: the link is locked, but the driver was NOT loaded."

# The failure after a Ctrl+C held while the driver loads (R3).
STOPPED_DRIVER = "Stopped by SIGINT, held until the driver was checked: the link is locked and the driver is loaded, but persistence mode and the clocks were not set."

# The warning when udevadm settle runs past its time limit (R1).
SETTLE_STOPPED = "udevadm did not finish within 15 s and was stopped"

# What restore says of v4's copy in /usr/local/sbin, which it keeps.
KEPT_COPY = "Kept /usr/local/sbin/egpu-linklock, which egpu-linklock installed: delete it by hand once you no longer need it"

# Each generation's speed, as the plan names it.
SPEEDS = {
    1: "2.5GT/s (Gen1)",
    2: "5GT/s (Gen2)",
    3: "8GT/s (Gen3)",
    4: "16GT/s (Gen4)",
    5: "32GT/s (Gen5)",
}

# The deliberate changes, by their row under Feature parity. egpuctl's names where v4 named
# itself, in every run.
NAMES = "egpuctl's names"

# The journal synced right before the retrain, so that a reset there leaves step 3 in it.
R4 = "R4: the journal synced before the retrain"

# The run lock and the lock record, in every run past the preflight.
RECORD = "the run lock and the lock record"

# The check of the block, with modprobe --show-depends.
CHECKED = "the block's check with modprobe --show-depends"

# The softdep file, which prepare writes and v4 never did.
SOFTDEP_ADDED = "prepare's softdep file"

# The check of the block: modprobe's dry run for each of v4's modules, where the block file has
# v4's line. The fake modprobe answers it as kmod would (kmod.py); this laptop has no softdep in
# the harness, so the block works.
BLOCK_CHECK = [("call", "modprobe", "--show-depends", module) for module in v4_text(r"^NV_MODULES=\(([^)]*)\)").split()]

# What link --lock and status say when the block works.
WORKS = "The block works: modprobe would load none of nvidia, nvidia_modeset, nvidia_drm and nvidia_uvm (modprobe --show-depends)"

# v4's warning when the block file isn't in place, in egpuctl's words.
NOT_BLOCKED = as_egpuctl(v4_text(r'modconf_active \|\| warn "(.*)"$').replace("$CMD", V4_CMD))

# The start of what status says when the block file is in place.
BLOCK_IN_PLACE = "Block for apps / nvidia-modprobe: in place ("

# The softdep file, by its path from the fake system's root.
SOFTDEP = "etc/modprobe.d/egpuctl-softdep.conf"


def with_block_check(events, changes):
    """Gives egpuctl's events, worked out from v4's, with the check of the block where it comes.

    The check comes before the GPU's line in the checks, unless v4 warned that the block file
    isn't in place; or, with the driver loaded and both blocks in place, before v4's third
    explanation. It is needed because v4 had no such check. It is used by expect_run() and
    dry_run().

    Args:
        events: the events, worked out from v4's.
        changes: the deliberate changes the run shows, to which CHECKED is added where the check
            comes.

    Returns:
        The events, with the check where it comes.
    """
    at = index_of(events, lambda e: e[0] == "msg" and (re.match(r"GPU \S+ \(functions: ", e[3]) is not None or e[3].startswith("FAIL: The NVIDIA driver is already loaded") and "so the link can't be changed safely" in e[3]))
    if at is None or warning(NOT_BLOCKED) in events[:at]:
        return events
    changes.append(CHECKED)
    return events[:at] + BLOCK_CHECK + events[at:]

# ---- running v4 or egpuctl on a simulated laptop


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
    """What one run of v4 or egpuctl did, as launch() gives it.

    Attributes:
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

    It is needed so that the writes in the timeline read as setpci's. It is used by timeline()
    and l1ss_control().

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
    power/control, a program's call, a setpci, a hazard, trouble in the harness, or what the
    hardware did. It is needed because the timeline is what the harness compares. It is used by
    launch() for every run.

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
                elif "setpci" in marker:
                    events.append(("setpci", marker["setpci"], marker["op"]))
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


# What everything() leaves out: what the tests themselves keep in the fake system.
SKIPPED = (
    "calls",
    "programs",
    "usr/bin",
    "v4bin",
    "run/mount",
    "hardware.json",
    "hardware.out.json",
    "hardware.err",
    "program.pid",
)


def everything(system):
    """Gives every file of the fake system, by its path from the root, but those in SKIPPED.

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


def launch(system, who, args, stdout=subprocess.PIPE, prefix=(), environment=()):
    """Runs v4 or egpuctl on a fake system, and gives back what it did.

    It runs in a process group of its own, as a terminal runs it (group.py), with a clean
    environment; v4 has its programs as installed in the fake system, and mktemp's folder in it.
    It is needed for every run the harness compares. It is used by Scenario.launch().

    Args:
        system: the FakeSystem to run on.
        who: "v4" or "egpuctl".
        args: the arguments.
        stdout: where its stdout goes, as subprocess.run() takes it: by default it is given back.
        prefix: what goes before the command, such as unshare's to run as a user but root.
        environment: variables to set, as "NAME=value" strings.

    Returns:
        A Run.
    """
    program = [v4] if who == "v4" else [egpuctl]
    if who == "v4":
        # Its programs, as installed in the fake system (add_v4_path()), and mktemp's folder.
        variables = [
            f"PATH={system.path('/v4bin')}",
            "LC_ALL=C",
            *environment,
            f"TMPDIR={system.path('/tmp')}",
        ]
    else:
        variables = ["PATH=/usr/bin", "LC_ALL=C", *environment]
    command = [
        *prefix,
        "/usr/bin/python3",
        "-IBS",
        GROUP,
        system.path("/program.pid"),
        "/usr/bin/env",
        "-i",
        "--default-signal=INT,TERM,HUP,QUIT",
        *variables,
        *program,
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
    return Run(p.returncode, p.stdout or b"", p.stderr, events, times, before, everything(system), report, took, started, ended, trouble)


# ---- what a run printed, from what it logged: the same rules for v4 (its log, step, warn and
# die) and egpuctl (output.c)

def messages(events):
    """Gives the messages among the events of a timeline.

    It is needed where only what a run said counts. It is used for the terminal's output, the
    JSON and the result.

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

    The rules are output.c's, and those of v4's log, step, warn and die. It is needed to work out
    what a run must print. It is used to check v4's runs, and for what egpuctl's must print.

    Args:
        events: a timeline.

    Returns:
        A tuple (stdout, stderr), as bytes.
    """
    out, err = [], []
    for event in messages(events):
        severity, text = event[2], text_of(event)
        if severity == "notice":
            out.append(f"\n{text}\n" if text.startswith("== ") else f"  {text}\n")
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

    Each is one JSON line, up to the result line, the last: a failure's message becomes the
    result line. A step titled N/5 has its number, and the others 0. It is needed to work out
    what egpuctl must print with --json. It is used by compare().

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
        if severity == "notice" and text.startswith("== "):
            numbered = re.fullmatch(r"(\d)/\d (.*)", text[3:], re.S)
            n, title = (int(numbered.group(1)), numbered.group(2)) if numbered else (0, text[3:])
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


def msg(severity, text):
    """Gives a message of egpuctl's, as its timeline holds it.

    The journal's text has WARN: before a warning and FAIL: before a failure. It is needed for
    the messages egpuctl must log. It is used by info(), warning() and failure(), and where v4's
    messages are put in egpuctl's words.

    Args:
        severity: the syslog severity: "notice", "warning" or "err".
        text: the message's text.

    Returns:
        A tuple ("msg", "egpuctl", severity, the journal's text).
    """
    prefix = {"warning": "WARN: ", "err": "FAIL: "}.get(severity, "")
    return ("msg", "egpuctl", severity, prefix + text)


def info(text):
    """Gives an info message of egpuctl's, as its timeline holds it.

    It is needed so that a list of events reads as what egpuctl says. It is used for every info
    egpuctl must log where v4 logged none, or other words.

    Args:
        text: the message's text.

    Returns:
        The message.
    """
    return msg("notice", text)


def warning(text):
    """Gives a warning of egpuctl's, as its timeline holds it.

    It is needed so that a list of events reads as what egpuctl says. It is used for every
    warning egpuctl must log where v4 logged none, or other words.

    Args:
        text: the warning's text.

    Returns:
        The message.
    """
    return msg("warning", text)


def failure(text):
    """Gives a failure of egpuctl's, as its timeline holds it.

    It is needed so that a list of events reads as what egpuctl says. It is used for every
    failure egpuctl must log where v4 logged none, or other words.

    Args:
        text: the failure's text.

    Returns:
        The message.
    """
    return msg("err", text)


# The programs egpuctl runs to sync the journal: right before the retrain (R4), and after a
# failure.
SYNC = [("call", "journalctl", "--sync"), ("call", "sync")]


def render(event):
    """Gives an event as the differences show it.

    It is needed so that a timeline that differs reads as what happened. It is used by compare().

    Args:
        event: the event.

    Returns:
        One line, or a message's lines, those after the first indented.
    """
    kind = event[0]
    if kind == "msg":
        return f"{event[2]:<8} {event[3]}".replace("\n", "\n" + " " * 9)
    if kind == "write":
        _, device, register, old, wrote, now = event
        if now == "refused":
            return f"write    {device} {register} {old} -> {wrote}, refused: an I/O error"
        back = "" if now == wrote else f", reads back {now}"
        return f"write    {device} {register} {old} -> {wrote}{back}"
    if kind == "power":
        return f"write    {event[1]} power/control {event[2]} -> {event[3]}"
    if kind == "call":
        return "run      " + " ".join(shlex.quote(part) for part in event[1:])
    if kind == "setpci":
        return f"setpci   -s {event[1]} {event[2]}"
    return f"{kind:<8} {' '.join(event[1:])}"


# ---- what egpuctl must do, worked out from what v4 did

@dataclasses.dataclass
class Expected:
    """What egpuctl must do, worked out from what v4 did.

    Attributes:
        rc: the exit code.
        events: the timeline.
        closing: the text v4 printed after its messages, which egpuctl prints after its own, on
            stdout, on the terminal.
        result: the result line with --json, as (ok, code, text).
        files: every file of the fake system afterwards, or None if not worked out.
        record: the lock record's members, if it writes one, or None.
        changes: the deliberate changes from v4 it shows.
        total: the number of numbered steps, in the JSON's step lines.
        out_first: what it prints on stdout before its messages, on the terminal.
        err_first: what it prints on stderr before its messages, on the terminal.
    """
    rc: int
    events: list
    closing: str = ""
    result: tuple = (True, "done", "")
    files: dict = None
    record: dict = None
    changes: list = dataclasses.field(default_factory=lambda: [NAMES])
    total: int = 5
    out_first: bytes = b""
    err_first: bytes = b""


class Inconsistent(Exception):
    """What v4 printed isn't what its timeline says: the harness lost something.

    The scenario fails with it, as with any trouble in the harness itself.
    """


# What bash prints on stderr itself, a redirection that failed say: "v4: line N: why".
SHELL_ERROR = re.compile(rb"^" + re.escape(v4.encode()) + rb": line \d+: .*\n", re.M)


def v4_said(run, err_too=True, shell_errors=False):
    """Gives v4's closing text: what it printed on stdout after its messages, in egpuctl's words.

    v4's stdout must be its messages, then that. It is needed because egpuctl must print the
    same closing text, and because what v4 printed checks the harness's timeline. It is used by
    expect_from() and expect_status().

    Args:
        run: v4's Run.
        err_too: whether v4's stderr must be its messages only.
        shell_errors: whether bash's own errors are between them on stderr, at least one.

    Returns:
        The closing text, without the line breaks around it.

    Raises:
        Inconsistent: when v4's stdout or stderr isn't what its timeline says.
    """
    out, err = terminal(run.events)
    if not run.out.startswith(out):
        raise Inconsistent("v4's stdout isn't its messages: " + "\n".join(differences("stdout", out.decode().splitlines(), run.out.decode(errors="replace").splitlines())))
    v4_err = SHELL_ERROR.sub(b"", run.err) if shell_errors else run.err
    if shell_errors and v4_err == run.err:
        raise Inconsistent("v4's stderr has no error of bash's own")
    if err_too and v4_err != err:
        raise Inconsistent("v4's stderr isn't its messages: " + "\n".join(differences("stderr", err.decode().splitlines(), run.err.decode(errors="replace").splitlines())))
    rest = run.out[len(out):].decode()
    return as_egpuctl(rest.removeprefix("\n").removesuffix("\n"))


def result_of(events, done_text):
    """Gives the result line of a run: its failure, or done.

    It is needed for what egpuctl must print with --json, and for its exit code. It is used
    wherever an Expected is worked out.

    Args:
        events: the run's timeline.
        done_text: the result's text when nothing failed.

    Returns:
        A tuple (ok, code, text).
    """
    for event in messages(events):
        if event[2] == "err":
            return False, code_of(text_of(event)), text_of(event)
    return True, "done", done_text


def expect_from(run, closing=None, err_too=True, shell_errors=False):
    """Gives what egpuctl must do where v4 did a run, before what is particular to a command.

    That is v4's events in egpuctl's words, without the setpci v4 runs and egpuctl doesn't, and
    v4's files but those in its TMPDIR. It is needed as the start of every Expected worked out
    from v4. It is used by expect_run(), expect_status(), expect_blocks() and the command line's
    scenario.

    Args:
        run: v4's Run.
        closing: the closing text, or None for v4's, in egpuctl's words.
        err_too: as v4_said() takes it.
        shell_errors: as v4_said() takes it.

    Returns:
        An Expected.
    """
    events = []
    for event in run.events:
        if event[0] == "msg":
            events.append(msg(event[2], as_egpuctl(text_of(event))))
        elif event[0] != "setpci":
            events.append(event)
    said = v4_said(run, err_too, shell_errors)
    files = {path: state for path, state in run.files.items() if not path.startswith("tmp/")}
    return Expected(run.rc, events, said if closing is None else closing, files=files)


def index_of(events, wanted, start=0):
    """Gives the index of the first event that a predicate matches.

    It is needed to find where egpuctl's events differ from v4's. It is used throughout.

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


def is_step(event, number):
    """Tells whether an event is the title of one of link --lock's five steps.

    It is needed to find the steps in a timeline. It is used throughout.

    Args:
        event: the event.
        number: the step's number.

    Returns:
        True if it is.
    """
    return event[0] == "msg" and re.match(rf"== {number}/5 ", event[3]) is not None


def is_write(event, device, register, bits=0):
    """Tells whether an event is a write to a device's register, with any of some bits set.

    It is needed to find the lock's writes and the retrain in a timeline. It is used throughout.

    Args:
        event: the event.
        device: the device's address.
        register: the register, as hardware.py names it, such as "CAP_EXP+30.w".
        bits: the bits, of which the value written must have one set; 0 for any value.

    Returns:
        True if it is.
    """
    return (event[0] == "write" and event[1] == device and event[2] == register and (not bits or int(event[4], 16) & bits != 0))


def lock_files(files):
    """Adds the run lock egpuctl leaves in /run to a run's files.

    Its folder is root's and readable by all, and the empty lock file root's alone. It is needed
    because v4 had no run lock. It is used by expect_run() and expect_blocks().

    Args:
        files: the files, as everything() gives them, which it changes.
    """
    files["run/egpuctl"] = ("other", stat.S_IFDIR | 0o755)
    files["run/egpuctl/lock"] = ("file", stat.S_IFREG | 0o600, b"")


def expect_run(run, gen=4, clocks_="none", port=PORT, gpu=GPU, edit=None, changes=(), files=True, shell_errors=False):
    """Gives what egpuctl link --lock must do where v4's run did a run.

    The changes that are always there come first: the check of the block, the journal's sync
    before the retrain (R4), the run lock and the lock record; then edit, with its changes. It is
    needed for every scenario of link --lock. It is used by run_modes(), and by the scenario on a
    terminal.

    Args:
        run: v4's Run.
        gen: the generation locked.
        clocks_: v4's clocks argument.
        port: the port above the GPU.
        gpu: the GPU's address.
        edit: a function of the events that gives what they must be, or None.
        changes: the deliberate changes that edit makes.
        files: whether to work out the files the run leaves; without, only the lock record is.
        shell_errors: whether v4's stderr has bash's own errors, which egpuctl doesn't repeat.

    Returns:
        An Expected.
    """
    want = expect_from(run, shell_errors=shell_errors)
    events = want.events = with_block_check(want.events, want.changes)
    # R4: egpuctl syncs the journal right before the retrain, once the lock is written on both
    # and the link has finished training, so a reset there leaves step 3 in the journal. What
    # the hardware does as the GPU's Link Control 2 is written comes before it.
    three = index_of(events, lambda e: is_step(e, 3))
    if three is not None:
        written = index_of(events, lambda e: is_write(e, gpu, "CAP_EXP+30.w"), three)
        if written is not None and written + 1 < len(events):
            at = written + 1
            while at < len(events) and events[at][0] == "hw":
                at += 1
            if at < len(events) and events[at] == warning(STILL_TRAINING):
                at += 1
            events[at:at] = SYNC
            want.changes.append(R4)
    if edit is not None:
        events = want.events = edit(events)
    want.changes += changes
    want.result = result_of(events, f"Setup finished: Gen{gen} lock, clocks={clocks_}")
    want.rc = 0 if want.result[0] else 1
    preflight = any(e[0] == "msg" and re.search(r"Please run with sudo|Kernel lockdown", e[3]) for e in events)
    if not files:
        want.files = None
    elif not preflight:
        lock_files(want.files)
    if not preflight:
        want.changes.append(RECORD)
    if index_of(events, lambda e: is_step(e, 1)) is not None:
        ok_, code, text = want.result
        record = dict(v=1, version="1.0.0-dev", gpu=gpu, port=port, gen=gen, clocks=clocks_, ok=ok_, code=code, text=text)
        written = {}
        for event in events:
            if event[0] == "write" and event[2] == "CAP_EXP+30.w" and event[5] != "refused":
                written[event[1]] = int(event[4], 16)
        if port in written and gpu in written:
            record.update(port_lnkctl2=written[port], gpu_lnkctl2=written[gpu])
        want.record = record
    return want


def shown(text):
    """Gives a value as egpuctl shows what it read: control codes as ?, cut after 40 characters.

    It is needed for the plan's lines of power/control, whose old value is what the file held.
    It is used by dry_run().

    Args:
        text: the value.

    Returns:
        The value as shown.
    """
    text = "".join(c if " " <= c <= "~" else "?" for c in text)
    return text if len(text) <= 40 else text[:40] + "..."


def dry_run(run, system, gen=4, port=PORT):
    """Gives what egpuctl link --plan lock must show where v4's run did a run.

    The plan shows v4's checks as v4 made them, then for each of v4's five steps the writes v4
    made and the programs it ran, as a plan, and what v4 checked after the writes, in words. A
    plan changes nothing and runs no program but udevadm settle, and the journal's sync after a
    failure. It is needed because the plan must be exactly what the lock does. It is used by
    run_modes() for its mode "plan".

    Args:
        run: v4's Run.
        system: a fresh copy of the system v4 ran on, whose registers tell why a write failed.
        gen: the generation locked.
        port: the port above the GPU.

    Returns:
        An Expected.
    """
    events, step, operation = [], None, None
    for event in run.events:
        kind = event[0]
        if kind == "msg":
            text = as_egpuctl(text_of(event))
            heading = re.fullmatch(r"== ((\d)/5 )?(.*)", text, re.S)
            if heading:
                if step == 4:
                    events.append(info(CHECK_DRIVER))
                step = int(heading.group(2)) if heading.group(2) else 0
                events.append(msg("notice", text + DRY))
                continue
            if not step or event[2] == "err" or text == SMI_MISSING:
                events.append(msg(event[2], text))
                continue
            # What steps 1 to 3 couldn't write; the plan has none of step 4's writes.
            refused = SETPCI_FAILED.fullmatch(text)
            if refused and step in (2, 3):
                device, write = refused.group(1), refused.group(2)
                silent = system.config_bytes(device)[:2] == b"\xff\xff"
                why = "it doesn't answer" if silent else "it doesn't have that register"
                events.append(warning(f"Cannot write {device} {write}: {why}"))
            elif text.startswith(AWAKE_FAILED) and step == 1:
                device = text[len(AWAKE_FAILED):]
                events.append(info(f"Would write {device} power/control=on: unreadable -> on"))
        elif kind == "power" and step == 1:
            _, device, old, _ = event
            events.append(info(f"Would write {device} power/control=on: {shown(old)} -> on" + (" (no change)" if old == "on" else "")))
        elif kind == "setpci":
            operation = event[2]
        elif kind == "write" and step in (2, 3) and operation is not None:
            _, device, _, old, wrote, _ = event
            events.append(info(f"Would write {device} {operation}: {old} -> {wrote}" + (" (no change)" if old == wrote else "")))
            if step == 3 and device == port and operation == "CAP_EXP+10.w=0020:0020":
                events.append(info(CHECK_LOCK.format(SPEEDS[gen])))
            operation = None
        elif kind == "call" and not step:
            events.append(event)
        elif kind == "call" and step == 4 and event[1] in ("modprobe", "udevadm"):
            events.append(info("Would run " + " ".join(event[1:])))
        elif kind == "call" and step == 5 and event[1:] == ("nvidia-smi", "-pm", "1"):
            events.append(info("Would run nvidia-smi -pm 1"))
        elif kind == "call" and event[1:] in (("journalctl", "--sync"), ("sync",)) and messages(events) and messages(events)[-1][2] == "err":
            # The sync after the failure, which a plan runs too.
            events.append(event)
    failed = any(e[0] == "msg" and e[2] == "err" for e in events)
    if not failed and step == 5:
        if info("Would run nvidia-smi -pm 1") in events:
            events.append(info(KEEP_CLOCKS))
        events.append(info(WOULD_RECORD))
    changes = [NAMES, "the dry run, which plans what v4 did"]
    events = with_block_check(events, changes)
    return Expected(1 if failed else 0, events, "" if failed else "== " + DRY_DONE, result_of(events, DRY_DONE), dict(run.before), None, changes)


# ---- comparing

def file_state(state):
    """Gives a file's state as a failure shows it.

    It is needed so that a failed check of the files reads in words. It is used by compare() and
    record_problems().

    Args:
        state: the state, as everything() gives it, or None for nothing there.

    Returns:
        The state in words, with at most 200 characters of a file's bytes.
    """
    if state is None:
        return "nothing"
    if state[0] == "file":
        return f"a file, {stat.S_IMODE(state[1]):o}, {state[2]!r:.200}"
    if state[0] == "link":
        return f"a link to {state[1]}"
    return f"{state[0]}, {stat.S_IMODE(state[1]):o}"


def record_problems(want, got, run):
    """Gives how the lock record differs from what it must be.

    Its members must be the wanted ones, with the inode the simulator gave the GPU's folder at
    the start, and its times within the run; its file must be readable by all. It is needed
    because v4 wrote no record, so its members are worked out instead. It is used by compare().

    Args:
        want: the members it must have, as Expected.record holds them.
        got: its file's state, as everything() gives it, or None.
        run: egpuctl's Run.

    Returns:
        A list of problems, one per line.
    """
    if got is None or got[0] != "file":
        return [f"lock record: {file_state(got)}"]
    try:
        members = json.loads(got[2])
    except ValueError:
        return [f"lock record: not JSON: {got[2]!r:.200}"]
    problems = []
    if stat.S_IMODE(got[1]) != 0o644:
        problems.append(f"lock record: mode {stat.S_IMODE(got[1]):o}")
    inode = run.report.get("started", {}).get(want["gpu"])
    expected = dict(v=want["v"], version=want["version"], time=members.get("time"), uptime=members.get("uptime"), gpu=want["gpu"], inode=inode)
    expected.update((k, v) for k, v in want.items() if k not in expected)
    if json.dumps(members) != json.dumps(expected):
        problems.append(f"lock record: got  {members}")
        problems.append(f"lock record: want {expected}")
    for name, clock in (("time", 0), ("uptime", 1)):
        value = members.get(name)
        if not isinstance(value, int) or not (int(run.started[clock]) <= value <= int(run.ended[clock]) + 1):
            problems.append(f"lock record: {name} {value} isn't within the run")
    return problems


def differences(label, want_lines, got_lines):
    """Gives a unified diff of two texts' lines.

    It is needed so that a failed check shows only what differs. It is used by compare() and
    v4_said().

    Args:
        label: what the texts are, in the diff's header.
        want_lines: the lines expected.
        got_lines: the lines got.

    Returns:
        The diff's lines.
    """
    return list(difflib.unified_diff(want_lines, got_lines, f"{label}: want", f"{label}: got", lineterm="", n=3))


def compare(want, got, json_mode=False):
    """Gives the ways egpuctl's run differs from what it must be.

    The exit code, stdout, stderr, the timeline, the lock record and the files are compared, and
    the run must have caused no hazard. It is needed for every check of egpuctl against v4. It
    is used by Scenario.check().

    Args:
        want: the Expected.
        got: egpuctl's Run.
        json_mode: whether egpuctl ran with --json.

    Returns:
        A list of problems, one per line; empty when the run is as it must be.
    """
    problems = []
    if got.trouble:
        problems.append("the harness: " + got.trouble.strip())
    if got.rc != want.rc:
        problems.append(f"exit code: got {got.rc}, want {want.rc}")
    if json_mode:
        out, err = json_lines(want.events, want.total, want.result), b""
    else:
        out, err = terminal(want.events)
        out, err = want.out_first + out, want.err_first + err
        if want.closing:
            out += f"\n{want.closing}\n".encode()
    for name, g, w in (("stdout", got.out, out), ("stderr", got.err, err)):
        if g != w:
            problems += differences(name, w.decode(errors="replace").splitlines(), g.decode(errors="replace").splitlines())
    if got.events != want.events:
        problems += differences("timeline", [render(e) for e in want.events], [render(e) for e in got.events])
    files = dict(got.files)
    record = files.pop("run/egpuctl/state.json", None)
    if want.record:
        problems += record_problems(want.record, record, got)
    elif record != got.before.get("run/egpuctl/state.json"):
        problems.append(f"lock record: {file_state(record)}, want it as it was")
    if want.files is not None:
        wanted = {k: v for k, v in want.files.items() if k != "run/egpuctl/state.json"}
        for path in sorted(wanted.keys() | files.keys()):
            if wanted.get(path) != files.get(path):
                problems.append(f"{path}: got {file_state(files.get(path))}, want {file_state(wanted.get(path))}")
    hazards = [e for e in got.events if e[0] == "hazard"]
    if hazards:
        problems.append(f"egpuctl caused a hazard: {hazards[0][1]}")
    return problems


def gap_after(run, wanted):
    """Gives the time from an event to the next one of the program's with a time.

    What the hardware did at once doesn't count. It is needed to compare where v4 sleeps with
    where egpuctl waits (H4). It is used by Scenario.waits() and the scenario of udevadm settle.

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


# ---- the laptop, and the fakes the harness gives it

@dataclasses.dataclass
class Modprobe:
    """The fake modprobe, as a scenario wants it.

    Every module loads, as its folder appears in /sys/module, but those that fail, which print
    the output on stderr instead. As nvidia loads, it tells the simulator, which then plays the
    driver's part as the scenario says.

    Attributes:
        fails: the modules that don't load.
        output: what those print on stderr.
        exits: each call's exit code.
    """
    fails: tuple = ()
    output: str = ""
    exits: int = 0

    def fake(self):
        """Gives the fake's script.

        It is needed for every laptop the harness builds. It is used by laptop().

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


# The header nvidia-smi prints for v4's query.
SMI_HEADER = "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]"

# The values the fake nvidia-smi prints for it by default.
SMI_VALUES = "4, 4, P8, 210 MHz, 405 MHz, 9.87 W"


@dataclasses.dataclass
class Smi:
    """The fake nvidia-smi, as a scenario wants it.

    Each setting exits with its code, and each query prints its answer.

    Attributes:
        pm: the exit code of -pm, persistence mode.
        lgc: the exit code of -lgc, the graphics clocks' lock.
        pl: the exit code of -pl, the power limit.
        lmc: the exit code of -lmc, the memory clocks' lock.
        min_power: the answer to --query-gpu=power.min_limit.
        max_graphics: the answer to --query-gpu=clocks.max.graphics.
        max_memory: the answer to --query-gpu=clocks.max.memory.
        status: the answer to a query that starts with pcie., status's.
    """
    pm: int = 0
    lgc: int = 0
    pl: int = 0
    lmc: int = 0
    min_power: str = "62.50\n"
    max_graphics: str = "3090\n"
    max_memory: str = "14001\n"
    status: str = f"{SMI_HEADER}\n{SMI_VALUES}\n"

    def fake(self):
        """Gives the fake's script.

        It is needed for every laptop the harness builds with nvidia-smi. It is used by laptop().

        Returns:
            The script, bash, as FakeSystem.add_program() takes it.
        """
        answers = (
            ("power.min_limit", self.min_power),
            ("clocks.max.graphics", self.max_graphics),
            ("clocks.max.memory", self.max_memory),
            ("pcie.*", self.status),
        )
        return ("case $1 in\n" + "".join(f"    -{name}) exit {code} ;;\n" for name, code in (("pm", self.pm), ("lgc", self.lgc), ("pl", self.pl), ("lmc", self.lmc))) + "".join(f"    --query-gpu={query}) printf '%s' {shlex.quote(text)} ;;\n" for query, text in answers) + "esac\n")


class System(fakesys.FakeSystem):
    """A fake system that also gives a device's configuration space.

    The plan's warnings tell why a write failed by whether the device answers.
    """

    def config_bytes(self, address):
        """Gives a device's configuration space, as its file holds it.

        It is needed to tell a device that doesn't answer, whose space reads as all ones. It is
        used by dry_run().

        Args:
            address: the device's PCI address.

        Returns:
            The bytes.
        """
        with open(self.config_path(address), "rb") as f:
            return f.read()


def laptop(*changes, hardware=None, modprobe=Modprobe(), smi=Smi(), base=fakesys.laptop, **options):
    """Gives a build of this laptop, changed, with its hardware simulated.

    The build runs base with the options, then the changes; the fake modprobe and nvidia-smi are
    as given, and hardware.py simulates the hardware as hardware says. It is needed for every
    system the harness runs on. It is used by every scenario.

    Args:
        *changes: functions of the System, run in order after base.
        hardware: hardware.py's settings, as FakeSystem.simulate() takes them, or None for none.
        modprobe: the fake modprobe.
        smi: the fake nvidia-smi, or None for not installed.
        base: the function that builds the laptop: fakesys.laptop() or desktop().
        **options: base's arguments.

    Returns:
        A function that builds the system on the System it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as laptop() was told.

        It is needed as the build laptop() gives. It is used once per run.

        Args:
            system: the System to build on.
        """
        base(system, **options)
        system.add_v4_programs()
        system.add_program("modprobe", modprobe.fake())
        system.add_program("nvidia-smi", smi.fake() if smi else None, installed=smi is not None)
        for change in changes:
            change(system)
        system.add_v4_path()
        system.simulate(**(hardware or {}))
    return build


def registers(**fields_by_address):
    """Gives a change that sets fields of devices' registers.

    It is needed for the scenarios whose devices differ from this laptop's. It is used as a
    change for laptop().

    Args:
        **fields_by_address: for each device's address, a dict {field: value}, as
            FakeSystem.set_pcie() takes them.

    Returns:
        A function that changes the System it is given.
    """
    def change(system):
        """Sets the fields on a fake system.

        It is needed as the change registers() gives. It is used once per run.

        Args:
            system: the System to change.
        """
        for address, fields in fields_by_address.items():
            system.set_pcie(address, **fields)
    return change


def without(program):
    """Gives a change that uninstalls a fake program.

    It is needed for the scenarios without udevadm, update-grub and the like. It is used as a
    change for laptop().

    Args:
        program: the program's name.

    Returns:
        A function that changes the System it is given.
    """
    return lambda system: system.add_program(program, installed=False)


# A GPU in a slot below a root port, as in a desktop, with no switch above it: its two
# functions.
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"


def desktop(system):
    """Builds a desktop: a GPU in a slot right below a root port, with no switch above it.

    It is needed to show v4's failure for a port that isn't an eGPU's, and --force. It is used as
    laptop()'s base for that scenario.

    Args:
        system: the System to build on.
    """
    system.load_module("thunderbolt", clx=False)
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


# ---- scenarios

class Scenario:
    """One scenario: its runs, and the checks of egpuctl's runs against what v4's say.

    The scenarios run side by side, so each keeps its lines until all have run; main() then
    prints them in order.

    Attributes:
        name: the scenario's name, its header.
        lines: its checks' lines, each (verdict, what, detail), the verdict "ok" or "FAIL".
        folder: its scratch folder, which holds each of its systems.
    """

    def __init__(self, name):
        """Starts a scenario, with its scratch folder.

        It is needed for every scenario. It is used by main().

        Args:
            name: the scenario's name.
        """
        self.name, self.lines = name, []
        self.folder = tempfile.mkdtemp(prefix="egpuctl-")

    def system(self, build):
        """Builds a fresh fake system in the scenario's folder.

        It is needed so that each run has a system of its own. It is used for every run.

        Args:
            build: the build, as laptop() gives it.

        Returns:
            The System.
        """
        system = System(os.path.join(tempfile.mkdtemp(dir=self.folder), "root"))
        build(system)
        return system

    def launch(self, system, who, *args, **options):
        """Runs v4 or egpuctl on a fake system; trouble in v4's run stops the scenario.

        It is needed for every run. It is used by v4() and egpuctl(), and for the runs on a
        system built before.

        Args:
            system: the System to run on.
            who: "v4" or "egpuctl".
            *args: the arguments.
            **options: launch()'s other arguments.

        Returns:
            The Run.

        Raises:
            Inconsistent: when the harness had trouble in v4's run.
        """
        run = launch(system, who, args, **options)
        if who == "v4" and run.trouble:
            raise Inconsistent("v4's run: " + run.trouble.strip())
        return run

    def v4(self, build, *args, **options):
        """Runs v4 on a fresh fake system.

        It is needed for every run of v4's. It is used by the scenarios and run_modes().

        Args:
            build: the build of the system.
            *args: v4's arguments.
            **options: launch()'s other arguments.

        Returns:
            The Run.
        """
        return self.launch(self.system(build), "v4", *args, **options)

    def egpuctl(self, build, *args, **options):
        """Runs egpuctl on a fresh fake system.

        It is needed for every run of egpuctl's. It is used by the scenarios and run_modes().

        Args:
            build: the build of the system.
            *args: egpuctl's arguments.
            **options: launch()'s other arguments.

        Returns:
            The Run.
        """
        return self.launch(self.system(build), "egpuctl", *args, **options)

    def good(self, what):
        """Records a check that passed.

        It is needed so that the line prints with the scenario's. It is used by check() and
        expect().

        Args:
            what: the check's line.
        """
        self.lines.append(("ok", what, ""))

    def bad(self, what, detail):
        """Records a check that failed.

        It is needed so that the line prints with the scenario's. It is used by check(),
        expect(), waits() and main().

        Args:
            what: the check's line.
            detail: what went wrong, line by line.
        """
        self.lines.append(("FAIL", what, detail))

    def check(self, label, want, got, json_mode=False):
        """Checks that egpuctl's run is what it must be.

        A run that passes names the deliberate changes it shows, but egpuctl's names, which
        every run shows. It is needed for every comparison with v4. It is used by the scenarios
        and run_modes().

        Args:
            label: the check's name.
            want: the Expected.
            got: egpuctl's Run.
            json_mode: whether egpuctl ran with --json.
        """
        problems = compare(want, got, json_mode)
        if problems:
            self.bad(label, "\n".join(problems[:80]))
            return
        shown_changes = [change for change in want.changes if change != NAMES]
        self.good(f"{label}: as v4" + (f", but for {'; '.join(shown_changes)}" if shown_changes else ""))

    def expect(self, what, condition, detail=""):
        """Records a check of a condition.

        It is needed for the checks that aren't comparisons with v4. It is used by the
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

    def waits(self, v4_run, run, points):
        """Checks H4: egpuctl waits where v4 sleeps, as long, and not much longer.

        After each point, egpuctl must wait at least as long as v4's sleeps take there, and v4
        too, but egpuctl at most 0.3 s longer than v4. It is needed because a lock that waits
        too little can fail where v4's works. It is used by the scenarios with v4's sleeps.

        Args:
            v4_run: v4's Run.
            run: egpuctl's Run.
            points: the points, each (what, a predicate for an event, the time v4's sleeps take
                there).
        """
        for what, wanted, least in points:
            mine, theirs = gap_after(run, wanted), gap_after(v4_run, wanted)
            if mine is None or theirs is None:
                self.bad(f"H4: the wait after {what}", f"egpuctl {mine}, v4 {theirs}")
                continue
            self.expect(f"H4: after {what}, egpuctl waits {mine:.2f} s, v4 {theirs:.2f} s, both at least {least} s", least <= mine <= theirs + 0.3 and theirs >= least)


# The scenarios, each (name, function, slow), in the order they print in.
scenarios = []


def scenario(name, slow=False):
    """Gives a decorator that adds a function to the scenarios.

    It is needed so that each scenario is a function under its name. It is used for each of
    them.

    Args:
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
        scenarios.append((name, function, slow))
        return function
    return register


def run_modes(s, build, args, modes=("terminal",), gen=4, clocks_="none", label="", edit=None, changes=(), files=True, v4_options=None, egpuctl_args=None, reference_build=None, port=PORT, gpu=GPU, prefix=(), shell_errors=False):
    """Runs v4, then egpuctl in each mode, and checks egpuctl's runs against v4's.

    v4 runs on a system that build makes, or reference_build, then egpuctl in each mode, each on
    a fresh system, with v4's arguments in egpuctl's words. What egpuctl's runs must be is v4's
    run with the changes that are always there, then edit and changes (expect_run()). It is
    needed for every scenario of link --lock. It is used by them.

    Args:
        s: the Scenario.
        build: the build of the system egpuctl runs on.
        args: v4's arguments.
        modes: the modes: "terminal", "json" (--json) and "plan" (link --plan lock).
        gen: the generation locked.
        clocks_: v4's clocks argument.
        label: what the checks' names start with, or "".
        edit: as expect_run() takes it.
        changes: as expect_run() takes them.
        files: as expect_run() takes it.
        v4_options: launch()'s other arguments for v4's run, such as its environment.
        egpuctl_args: v4's arguments for egpuctl's runs where they differ, before
            as_egpuctl_args(), or None.
        reference_build: the build of the system v4 runs on where it differs, or None.
        port: the port above the GPU.
        gpu: the GPU's address.
        prefix: what goes before both commands, as launch() takes it.
        shell_errors: as expect_run() takes it.

    Returns:
        A tuple (v4's Run, a dict {mode: egpuctl's Run}).
    """
    reference = s.v4(reference_build or build, *args, prefix=prefix, **(v4_options or {}))
    want = expect_run(reference, gen, clocks_, port, gpu, edit, changes, files, shell_errors)
    runs = {}
    for mode in modes:
        command = as_egpuctl_args(egpuctl_args or args, dry=mode == "plan")
        flags = ["--json"] if mode == "json" else []
        got = runs[mode] = s.egpuctl(build, *command, *flags, prefix=prefix)
        name = ", ".join(part for part in (label, {"terminal": "on the terminal", "json": "--json", "plan": "--plan lock"}[mode]) if part)
        if mode == "plan":
            s.check(name, dry_run(reference, s.system(build), gen, port), got)
        else:
            s.check(name, want, got, json_mode=mode == "json")
    return reference, runs


# v4's run 4 none: the lock at Gen4, the clocks left alone.
RUN_4_NONE = ("run", "4", "none")

# Its counterpart, link --lock 4.
LOCK_4 = as_egpuctl_args(RUN_4_NONE)

# The retrain, a point of H4: the write of the port's Retrain Link bit.
RETRAIN = ("the retrain", lambda e: is_write(e, PORT, "CAP_EXP+10.w", 0x0020))

# Whether an event is the write of the GPU's Link Control 2, the lock's.
GPU_LOCK = lambda e: is_write(e, GPU, "CAP_EXP+30.w")

# What the simulator logs as it sends SIGINT to the program, as Ctrl+C would.
SIGINT = ("hw", "SIGINT to the program, as Ctrl+C sends it")


def hazards(run):
    """Gives the hazards the simulator saw in a run.

    It is needed to show that v4 caused one where egpuctl stops. It is used by the scenarios of
    H1 and of a write the kernel refuses.

    Args:
        run: a Run.

    Returns:
        A list of its hazard events.
    """
    return [e for e in run.events if e[0] == "hazard"]


def cut_at(wanted, *more):
    """Gives an edit that ends the events before the first a predicate matches, then adds more.

    It is needed where egpuctl stops and v4 goes on. It is used as expect_run()'s edit, or in
    one.

    Args:
        wanted: the predicate, a function of an event.
        *more: the events that end the timeline instead.

    Returns:
        The edit, a function of the events.
    """
    def edit(events):
        """Cuts the events as cut_at() was told.

        It is needed as the edit cut_at() gives. It is used once per run.

        Args:
            events: the events.

        Returns:
            The edited events.
        """
        at = index_of(events, wanted)
        return (events if at is None else events[:at]) + list(more)
    return edit


# -- v4's runs on this laptop

@scenario("this laptop, link --lock 4 (v4's run 4 none): as v4, and the plan is exactly v4's writes")
def _(s):
    """Checks link --lock 4 on this laptop against v4's run 4 none, with --json and the plan.

    egpuctl must also wait where v4 sleeps (H4), and take no longer in all. It is needed because
    this is the run the user makes every boot. It runs once, from main().

    Args:
        s: the Scenario.
    """
    reference, runs = run_modes(s, laptop(), RUN_4_NONE, modes=("terminal", "json", "plan"))
    s.expect("v4 locks the link and loads the driver, and the simulator sees no hazard", reference.rc == 0 and not hazards(reference), f"exit {reference.rc}")
    points = (
        (*RETRAIN, 0.4),
        ("udev's settle once the driver is loaded", lambda e: e == ("call", "udevadm", "settle", "--timeout=30"), 2.0),
    )
    s.waits(reference, runs["terminal"], points)
    s.expect(f"H4: egpuctl's whole run, {runs['terminal'].took:.1f} s, takes no longer than v4's, {reference.took:.1f} s", runs["terminal"].took <= reference.took + 0.3)


@scenario("link --lock 3 (v4's run 3 none): GEN 3, which the link trains at")
def _(s):
    """Checks link --lock 3 against v4's run 3 none, and its plan.

    The link trains at Gen3, below its Gen4. It is needed for a generation other than the one
    the user locks. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(), ("run", "3", "none"), ("terminal", "plan"), gen=3)


@scenario("ASPM on everywhere: v4's writes turn it off, link by link")
def _(s):
    """Checks a lock with ASPM on in every device, and its plan, against v4's.

    It is needed because ASPM is what the lock turns off on the path. It runs once, from main().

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
    run_modes(s, laptop(registers(**aspm)), RUN_4_NONE, ("terminal", "plan"))


def odd_power(system):
    """Sets power/control on, missing, odd and a folder, and power states but D0, and none.

    It is needed for v4's warnings about the path's power management. It is used as a change for
    laptop() in that scenario.

    Args:
        system: the System to change.
    """
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")
    system.set_folder(f"/sys/{system.devices[ROOT_PORT]}/power/control")
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, None)


@scenario("power/control on, missing, odd and a folder, power states but D0: v4's warnings")
def _(s):
    """Checks a lock with odd power/control files and power states, and its plan, against v4's.

    bash's own error before v4's warning for the folder isn't egpuctl's to repeat. It is needed
    because the lock keeps the path awake through these files. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(odd_power), RUN_4_NONE, ("terminal", "plan"), shell_errors=True, changes=["power/control: v4's warning, without bash's own error before it"])


@scenario("neither nvidia-smi nor udevadm installed: v4's warning, and no settle")
def _(s):
    """Checks a lock without nvidia-smi and without udevadm, and its plan, against v4's.

    It is needed because both are optional for the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(without("udevadm"), smi=None), RUN_4_NONE, ("terminal", "plan"))


def second_gpu(system):
    """Adds a second NVIDIA GPU, below another of the switch's downstream ports.

    It is needed for the scenario of two GPUs. It is used as a change for laptop().

    Args:
        system: the System to change.
    """
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


@scenario("two GPUs: v4 stops; --gpu picks one, as v4's EGPU_GPU did")
def _(s):
    """Checks a lock with two GPUs against v4's: without a choice it stops, and --gpu picks one.

    egpuctl's --gpu stands for v4's EGPU_GPU. It is needed because a lock must never guess the
    GPU. It runs once, from main().

    Args:
        s: the Scenario.
    """
    def naming(events):
        """Edits the events: egpuctl's failure names --gpu where v4's named EGPU_GPU.

        It is needed as the edit of the run without a choice. It is used once per run.

        Args:
            events: the events, worked out from v4's.

        Returns:
            The edited events.
        """
        return [msg(e[2], text_of(e).replace(SEVERAL, "Choose one: sudo egpuctl ... --gpu <address>")) if e[0] == "msg" else e for e in events]
    run_modes(s, laptop(second_gpu), RUN_4_NONE, ("terminal", "json"), label="no choice", edit=naming, changes=["--gpu, where v4 had EGPU_GPU"])
    run_modes(s, laptop(second_gpu), RUN_4_NONE, ("terminal", "plan"), label="--gpu", v4_options=dict(environment=[f"EGPU_GPU={GPU}"]), egpuctl_args=(*RUN_4_NONE, "--gpu", GPU), changes=["--gpu, where v4 had EGPU_GPU"])


@scenario("a root port above the GPU: v4's failure; --force goes on, as v4's EGPU_FORCE did")
def _(s):
    """Checks a lock on a desktop GPU against v4's: it stops, and with --force it goes on.

    egpuctl's --force stands for v4's EGPU_FORCE. It is needed because the lock is meant for an
    eGPU's switch port. It runs once, from main().

    Args:
        s: the Scenario.
    """
    build = laptop(base=desktop, hardware=dict(gpu=DESKTOP_GPU, port=ROOT_PORT, box=None))
    run_modes(s, build, RUN_4_NONE, label="no --force", gpu=DESKTOP_GPU, port=ROOT_PORT)
    run_modes(s, build, RUN_4_NONE, ("terminal", "plan"), label="--force", gpu=DESKTOP_GPU, port=ROOT_PORT, v4_options=dict(environment=["EGPU_FORCE=1"]), egpuctl_args=(*RUN_4_NONE, "--force"), changes=["--force, where v4 had EGPU_FORCE"])


# -- the hardware's part

@scenario("GEN 3, but the hardware ignores the lock: the link stays at Gen4, v4's failure")
def _(s):
    """Checks a lock at Gen3 that the hardware ignores against v4's: it fails.

    It is needed because a lock that doesn't take must never load the driver. It runs once,
    from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(hardware=dict(retrain="ignores")), ("run", "3", "none"), ("terminal", "json"), gen=3)


@scenario("the link trains below GEN: v4's warning, and on")
def _(s):
    """Checks a lock whose link trains at Gen3, below the Gen4 locked, against v4's.

    It is needed because a link below the lock is safe, and v4 only warned. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(hardware=dict(train_at=3)), RUN_4_NONE)


@scenario("the GPU dies at the retrain: v4's failure, and the driver isn't loaded")
def _(s):
    """Checks a lock whose GPU dies at the retrain against v4's: it fails, no driver loaded.

    It is needed because the driver must never load on a GPU that is gone. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(hardware=dict(retrain="dies")), RUN_4_NONE, ("terminal", "json"))


@scenario("the link keeps training: v4's two warnings, after its waits", slow=True)
def _(s):
    """Checks a lock whose link never finishes training against v4's, and its waits (H4).

    It is needed because v4 waits for the training twice, and egpuctl must wait as long. It runs
    once, from main(), among the first, as it is slow.

    Args:
        s: the Scenario.
    """
    reference, runs = run_modes(s, laptop(registers(**{PORT: dict(training=True)})), RUN_4_NONE)
    s.waits(reference, runs["terminal"], (("the lock's writes", GPU_LOCK, 4.0), (*RETRAIN, 4.4)))


@scenario("a retrain that takes 0.25 s: v4's polls, every 0.1 s")
def _(s):
    """Checks a lock whose retrain takes 0.25 s against v4's, and the wait after it (H4).

    It is needed because v4 polls the training, and egpuctl must wait as long. It runs once,
    from main().

    Args:
        s: the Scenario.
    """
    reference, runs = run_modes(s, laptop(hardware=dict(training_ms=250)), RUN_4_NONE)
    s.waits(reference, runs["terminal"], ((*RETRAIN, 0.6),))


# -- the driver's part

@scenario("the driver undoes the lock and turns ASPM on: v4's warnings, both restored")
def _(s):
    """Checks a lock whose driver undoes the lock and turns ASPM on against v4's.

    Both are restored once the driver is loaded. It is needed because the NVIDIA driver does
    that as it loads. It runs once, from main().

    Args:
        s: the Scenario.
    """
    driver = dict(writes=[[PORT, "CAP_EXP+30.w", 0x0044], [GPU, "CAP_EXP+30.w", 0x0005], [GPU, "CAP_EXP+10.w", 0x0042]])
    run_modes(s, laptop(hardware=dict(driver=driver)), RUN_4_NONE)


@scenario("the driver retrains the link at Gen5: v4's warning, and on")
def _(s):
    """Checks a lock whose driver retrains the link at Gen5 against v4's: a warning, and on.

    It is needed for v4's check of the speed once the driver is loaded. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(hardware=dict(driver=dict(speed=5))), RUN_4_NONE)


@scenario("the link goes down as the driver loads: v4's failure, given before step 4's writes")
def _(s):
    """Checks a lock whose link goes down as the driver loads against v4's: it fails earlier.

    egpuctl checks the target again once the driver is loaded (H1), so it fails before step 4's
    writes. It is needed because nothing must be written to a link that is gone. It runs once,
    from main().

    Args:
        s: the Scenario.
    """
    settled = ("call", "udevadm", "settle", "--timeout=30")

    def edit(events):
        """Edits the events: egpuctl fails right after udev's settle.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's.

        Returns:
            The edited events.
        """
        at = events.index(settled)
        return events[:at + 1] + [failure(LOST_AFTER_LOAD), *SYNC]
    run_modes(s, laptop(hardware=dict(driver=dict(down=True))), RUN_4_NONE, edit=edit, files=False, changes=["H1: the target checked again once the driver is loaded"])


@scenario("nvidia doesn't load: modprobe's message, then v4's failure")
def _(s):
    """Checks a lock whose nvidia module doesn't load against v4's: modprobe's message, a failure.

    It is needed because a failed load must say why. It runs once, from main().

    Args:
        s: the Scenario.
    """
    output = "modprobe: ERROR: could not insert 'nvidia': No such device\n"
    run_modes(s, laptop(modprobe=Modprobe(("nvidia",), output, 1)), RUN_4_NONE, ("terminal", "json"))


@scenario("nvidia_uvm doesn't load: modprobe's lines as one warning, v4's after it, and on")
def _(s):
    """Checks a lock whose nvidia_uvm doesn't load against v4's: warnings, and on.

    It is needed because only nvidia itself is needed for the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    output = (
        "modprobe: FATAL: Module nvidia_uvm not found in directory /lib/modules/7.2.9-1-MANJARO\n"
        "modprobe: a second line\n"
    )
    run_modes(s, laptop(modprobe=Modprobe(("nvidia_uvm",), output, 1)), RUN_4_NONE)


@scenario("modprobe fails, but the modules are there: loaded, as v4 judges it")
def _(s):
    """Checks a lock whose modprobe fails though the modules load against v4's: loaded.

    It is needed because v4 judges the load by /sys/module, not by modprobe's exit code. It runs
    once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(modprobe=Modprobe(exits=1)), RUN_4_NONE)


# -- v4's checks before anything is written

@scenario("the driver loaded already: v4's three explanations, and when it loaded")
def _(s):
    """Checks a lock with the driver loaded already against v4's, with each block missing.

    It is needed because the lock must never change the link under a loaded driver, and must
    say why the driver loaded. It runs once, from main().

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
        run_modes(s, laptop(change, driver=True), RUN_4_NONE, modes, label=label)


@scenario("no box, a GPU bound to vfio-pci, the port all ones, GEN above the port: v4's failures")
def _(s):
    """Checks a lock against v4's where its checks stop it, with --json and the plan.

    It is needed because each check must stop the lock before anything is written. It runs
    once, from main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("no box", laptop(box=False)),
        ("bound to vfio-pci", laptop(lambda system: system.bind(GPU, "vfio-pci"))),
        ("the port all ones", laptop(lambda system: system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE))),
        ("a port of Gen3", laptop(registers(**{PORT: dict(max_speed=3, speed=3)}))),
    ):
        run_modes(s, build, RUN_4_NONE, ("terminal", "json", "plan"), label=label)


@scenario("USB4 low-power states on, and no block file: v4's warnings")
def _(s):
    """Checks a lock with USB4's low-power states on and no block file against v4's: warnings.

    It is needed because both are risks v4 warned of and went on. It runs once, from main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(lambda system: system.set_block_file(None), clx=True), RUN_4_NONE, ("terminal", "plan"))


@scenario("not root, and kernel lockdown: v4's preflight, before anything")
def _(s):
    """Checks a lock not as root, and under kernel lockdown, against v4's preflight.

    It is needed because the preflight must stop it before anything else. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    run_modes(s, laptop(), RUN_4_NONE, ("terminal", "json"), label="not root", prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
    run_modes(s, laptop(lambda system: system.set_lockdown("integrity")), RUN_4_NONE, ("terminal", "json"), label="lockdown")


# L1 PM Substates Control 1 of each device, some with enable bits set.
L1SS = {GPU: 0x4000000f, GPU_AUDIO: 0x5, PORT: 0x0, ROOT_PORT: 0x3}


def l1ss_words(value):
    """Gives v4's words for a device's L1 PM Substates.

    It is needed to work out the lines that show Control 1, as egpuctl reads it, where v4 showed
    Capabilities. It is used by l1ss_control().

    Args:
        value: the register's value.

    Returns:
        The words.
    """
    return "L1 substates off" if value & 0xf == 0 else f"L1 substates ON (0x{value & 0xf:x})"


def l1ss_control(events):
    """Edits v4's events for L1 PM Substates as egpuctl does them, through Control 1.

    v4 read and wrote the Capabilities register, ECAP_L1PM+04.l, which is read-only; egpuctl
    reads Control 1, ECAP_L1PM+08.l, and writes it to turn its enable bits off, and its lines
    show Control 1. It is needed as the edit of that scenario. It is used once.

    Args:
        events: the events, worked out from v4's.

    Returns:
        The edited events.
    """
    control, edited = dict(L1SS), []
    for event in events:
        if event[0] == "write" and event[2] == "ECAP_L1PM+04.l":
            device, old = event[1], control[event[1]]
            control[device] = old & ~0xf
            edited.append(("write", device, "ECAP_L1PM+08.l", hexa(old, 4), hexa(control[device], 4), hexa(control[device], 4)))
            continue
        if event[0] == "msg":
            text = text_of(event)
            line = re.fullmatch(r"(\S+)(: .*; .*; )L1 substates .*", text)
            link = re.fullmatch(r"(link \S+ -> (\S+): .*, )L1 substates .*", text)
            if line and line.group(1) in control:
                text = line.group(1) + line.group(2) + l1ss_words(control[line.group(1)])
            elif link and link.group(2) in control:
                text = link.group(1) + l1ss_words(control[link.group(2)])
            event = msg(event[2], text)
        edited.append(event)
    return edited


@scenario("L1 PM Substates: v4 wrote the read-only Capabilities register; egpuctl turns their enable bits off")
def _(s):
    """Checks a lock with L1 PM Substates on against v4's, which wrote the wrong register.

    v4's writes to Capabilities must change nothing, and egpuctl's go to Control 1. It is needed
    because L1 substates on the path are a risk the lock removes. It runs once, from main().

    Args:
        s: the Scenario.
    """
    reference, _ = run_modes(s, laptop(registers(**{d: dict(l1ss=v) for d, v in L1SS.items()})), RUN_4_NONE, edit=l1ss_control, files=False, changes=["L1 PM Substates through Control 1, not Capabilities"])
    s.expect("v4's writes to the Capabilities register change nothing", all(e[4] != e[5] for e in reference.events if e[0] == "write" and e[2] == "ECAP_L1PM+04.l"))


@scenario("a GPU function that doesn't answer: v4's setpci fails there; egpuctl doesn't write it")
def _(s):
    """Checks a lock whose GPU audio function doesn't answer against v4's, and its plan.

    egpuctl doesn't write a register that doesn't answer (H3). It is needed because a write to
    a device that is gone can reset the laptop. It runs once, from main().

    Args:
        s: the Scenario.
    """
    def edit(events):
        """Edits the events: egpuctl's warning where v4's setpci failed.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's.

        Returns:
            The edited events.
        """
        edited = []
        for event in events:
            failed = event[0] == "msg" and SETPCI_FAILED.fullmatch(text_of(event))
            edited.append(warning(f"Cannot write {failed.group(1)} {failed.group(2)}: it doesn't answer") if failed else event)
        return edited
    silent = laptop(lambda system: system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE))
    run_modes(s, silent, RUN_4_NONE, ("terminal", "plan"), edit=edit, changes=["H3: a register that doesn't answer isn't written"])


def read_terminal(fd, chunks):
    """Reads a terminal's other side until nobody has this side open any more.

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


def on_terminal(s, build, who, args):
    """Runs v4 or egpuctl with stdout a terminal, a pty, and gives back what it did.

    v4 prints its closing text only on a terminal. It is needed for that scenario. It is used
    for both its runs.

    Args:
        s: the Scenario.
        build: the build of the system.
        who: "v4" or "egpuctl".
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
        run = s.launch(s.system(build), who, *args, stdout=slave)
    finally:
        os.close(slave)
        reader.join()
        os.close(master)
    run.out = b"".join(chunks)
    return run


@scenario("on a terminal: v4's closing text after its messages, in egpuctl's words")
def _(s):
    """Checks link --lock 4 on a terminal against v4's: its closing text, in egpuctl's words.

    It is needed because the closing text tells the user what to do next. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    reference = on_terminal(s, laptop(), "v4", RUN_4_NONE)
    want = expect_run(reference)
    s.expect("v4 has a closing text on a terminal", want.closing.startswith("== Ready."), want.closing)
    s.check("on a terminal", want, on_terminal(s, laptop(), "egpuctl", LOCK_4))


# -- egpuctl's new parts: v4 is the reference for what they keep

@scenario("Ctrl+C during the lock: v4 ends halfway; egpuctl holds it until the lock is done")
def _(s):
    """Checks a Ctrl+C during the lock's writes: v4 ends halfway, egpuctl finishes the lock (R3).

    egpuctl's run must be v4's without the Ctrl+C, up to the end of step 3. It is needed because
    a lock written on one end only can reset the laptop. It runs once, from main().

    Args:
        s: the Scenario.
    """
    hold = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="signal", signal="INT")])
    interrupted = s.v4(laptop(hardware=hold), *RUN_4_NONE)
    s.expect("v4 ends at SIGINT, with the lock written but the link not retrained", interrupted.rc == 130 and interrupted.events[-1] == SIGINT and index_of(interrupted.events, RETRAIN[1]) is None, f"exit {interrupted.rc}, last {interrupted.events[-1:]}")

    def edit(events):
        """Edits the events: the Ctrl+C after the GPU's lock, then egpuctl stops after step 3.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's run without the Ctrl+C.

        Returns:
            The edited events.
        """
        at = index_of(events, GPU_LOCK) + 1
        events = events[:at] + [SIGINT] + events[at:]
        return cut_at(lambda e: is_step(e, 4), failure(STOPPED_LOCK), *SYNC)(events)
    run_modes(s, laptop(hardware=hold), RUN_4_NONE, ("terminal", "json"), edit=edit, files=False, reference_build=laptop(), changes=["R3: Ctrl+C held from the lock's first write to the end of step 3"])


@scenario("Ctrl+C while the driver loads: v4 ends then; egpuctl holds it to the end of step 4")
def _(s):
    """Checks a Ctrl+C while the driver loads: v4 ends, egpuctl holds it to step 4's end (R3).

    egpuctl's run must be v4's without the Ctrl+C, up to the end of step 4. It is needed because
    the driver must be checked once it is loaded. It runs once, from main().

    Args:
        s: the Scenario.
    """
    hold = dict(events=[dict(on=dict(driver=["nvidia"]), do="signal", signal="INT")])
    interrupted = s.v4(laptop(hardware=hold), *RUN_4_NONE)
    s.expect("v4 ends at SIGINT, as the driver loads", interrupted.rc == 130 and interrupted.events[-1] == SIGINT, f"exit {interrupted.rc}")
    loading = (
        "call",
        "modprobe",
        "--ignore-install",
        "nvidia",
        "NVreg_DynamicPowerManagement=0x00",
    )

    def edit(events):
        """Edits the events: the Ctrl+C as nvidia loads, then egpuctl stops after step 4.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's run without the Ctrl+C.

        Returns:
            The edited events.
        """
        at = events.index(loading) + 1
        events = events[:at] + [SIGINT] + events[at:]
        return cut_at(lambda e: is_step(e, 5), failure(STOPPED_DRIVER), *SYNC)(events)
    run_modes(s, laptop(hardware=hold), RUN_4_NONE, edit=edit, files=False, reference_build=laptop(), changes=["R3: Ctrl+C held while the driver loads, to the end of step 4"])


@scenario("the box drops and comes back during the lock: v4 loads the driver on an unlocked link; egpuctl stops before the retrain")
def _(s):
    """Checks a box that drops and comes back during the lock: egpuctl stops (H1), v4 goes on.

    The simulator sees v4 load the driver on the unlocked link, a hazard. It is needed because
    that is what reset the laptop. It runs once, from main().

    Args:
        s: the Scenario.
    """
    replug = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="replug")])
    reference, _ = run_modes(s, laptop(hardware=replug), RUN_4_NONE, ("terminal", "json"), edit=cut_at(RETRAIN[1], failure(GPU_GONE), *SYNC), files=False, changes=["H1: the target checked again before the retrain"])
    s.expect("v4 goes on, and the simulator sees it load the driver on the unlocked link", bool(hazards(reference)), "no hazard")


@scenario("the kernel refuses the port's writes: v4 never notices and loads the driver; egpuctl stops at the lock")
def _(s):
    """Checks a port whose writes the kernel refuses: egpuctl stops at the lock, v4 goes on.

    The simulator sees v4 load the driver on the unlocked link, a hazard. It is needed because a
    lock that wasn't written must never load the driver. It runs once, from main().

    Args:
        s: the Scenario.
    """
    def edit(events):
        """Edits the events: egpuctl's warnings for the refused writes, then its failure.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's.

        Returns:
            The edited events.
        """
        aspm = index_of(events, lambda e: is_write(e, PORT, "CAP_EXP+10.w")) + 1
        events = events[:aspm] + [warning(f"Cannot write {PORT} CAP_EXP+10.w=0000:0003: the write failed")] + events[aspm:]
        lock = index_of(events, lambda e: is_write(e, PORT, "CAP_EXP+30.w")) + 1
        return events[:lock] + [warning(f"Cannot write {PORT} CAP_EXP+30.w=0024:002f: the write failed"), failure(f"Could not write Link Control 2 on {PORT}"), *SYNC]
    reference, _ = run_modes(s, laptop(hardware=dict(refuse=[PORT])), RUN_4_NONE, ("terminal", "json"), edit=edit, files=False, changes=["a write the kernel refuses stops the lock"])
    s.expect("v4 says it is done, and the simulator sees it load the driver on the unlocked link", reference.rc == 0 and bool(hazards(reference)), f"exit {reference.rc}")


@scenario("udevadm settle hangs: v4 waits for it; egpuctl stops it at its limit and goes on", slow=True)
def _(s):
    """Checks a udevadm settle that hangs: v4 waits, egpuctl stops it after 15 s and goes on (R1).

    It is needed because no program may hold the lock up for good. It runs once, from main(),
    among the first, as it is slow.

    Args:
        s: the Scenario.
    """
    hang = laptop(lambda system: system.add_program("udevadm", "[[ $2 == --timeout=10 ]] && exec sleep 20\n"))
    settle = ("call", "udevadm", "settle", "--timeout=10")

    def edit(events):
        """Edits the events: egpuctl's warning right after the settle it stopped.

        It is needed as the edit of this scenario. It is used once per run.

        Args:
            events: the events, worked out from v4's.

        Returns:
            The edited events.
        """
        at = events.index(settle) + 1
        return events[:at] + [warning(SETTLE_STOPPED)] + events[at:]
    reference, runs = run_modes(s, hang, RUN_4_NONE, edit=edit, changes=["R1: a time limit for every program"])
    mine, theirs = gap_after(runs["terminal"], lambda e: e == settle), gap_after(reference, lambda e: e == settle)
    s.expect(f"R1: v4 waits for it, {theirs or 0:.1f} s; egpuctl stops it after 15 s, {mine or 0:.1f} s", mine is not None and theirs is not None and 15 <= mine < 17 and theirs >= 20)


@scenario("another egpuctl holds the run lock: egpuctl stops before anything; v4 has no lock")
def _(s):
    """Checks link --lock while another egpuctl holds the run lock: it stops before anything (H7).

    v4 has no run lock and runs regardless. It is needed because two runs at once would write
    the same registers. It runs once, from main().

    Args:
        s: the Scenario.
    """
    reference = s.v4(laptop(), *RUN_4_NONE)
    s.expect("v4 runs regardless", reference.rc == 0, f"exit {reference.rc}")
    system = s.system(laptop())
    with system.hold_run_lock():
        got = s.launch(system, "egpuctl", *LOCK_4)
    want = Expected(1, [failure(BUSY), *SYNC], result=(False, "busy", BUSY), files=dict(got.before), changes=[NAMES, "H7: the run lock"])
    s.check("on the terminal", want, got)


# -- status

def expect_status(run, lock_lines, smi="none"):
    """Gives what egpuctl status must show where v4's status did a run.

    The lock record's lines go where v4 showed its automatic setup, and the block's check comes
    after the block file's line. nvidia-smi's lines become messages where v4 let it print them
    (smi "lines"); otherwise a warning takes the place of v4's nvidia-smi, as the link isn't
    locked. It is needed for every scenario of status. It is used by them.

    Args:
        run: v4's Run.
        lock_lines: the messages of the lock record.
        smi: "lines" where egpuctl runs nvidia-smi as v4 did; anything else where it doesn't.

    Returns:
        An Expected.
    """
    want = expect_from(run, closing="", err_too=True)
    events = want.events
    at = events.index(info(SETUP_STEP))
    events[at:at + 2] = [info("== Link lock"), *lock_lines]
    want.changes.append("status: the lock record for v4's automatic setup")
    block = index_of(events, lambda e: e[0] == "msg" and e[3].startswith(BLOCK_IN_PLACE))
    if block is not None:
        events[block + 1:block + 1] = [*BLOCK_CHECK, info(WORKS)]
        want.changes.append(CHECKED)
    call = index_of(events, lambda e: e[:2] == ("call", "nvidia-smi"))
    if call is not None and smi == "lines":
        events[call + 1:call + 1] = [info(line) for line in v4_said(run).splitlines()]
        want.changes.append("status: nvidia-smi's lines as messages")
    elif call is not None:
        events[call:call + 1] = [warning(NOT_LOCKED)]
        want.changes.append("status: nvidia-smi only once the link is locked")
    want.total = 0
    want.result = result_of(events, f"Status of the eGPU at {GPU}")
    want.rc = 0 if want.result[0] else 1
    return want


@scenario("status, this laptop ready to lock; no box; supergfxd; a GPU that doesn't answer")
def _(s):
    """Checks status against v4's on this laptop ready to lock, and in three other states.

    It is needed because status is what the user reads before the lock. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("ready to lock", laptop()),
        ("no box", laptop(box=False)),
        ("supergfxd enabled", laptop(lambda system: system.set_services(enabled=("supergfxd.service",)))),
        ("the GPU doesn't answer", laptop(lambda system: system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE))),
    ):
        reference = s.v4(build, "status")
        s.check(label, expect_status(reference, [info(NO_RECORD)]), s.egpuctl(build, "status"))


@scenario("status after each one's run: the lock that applies, and nvidia-smi's numbers")
def _(s):
    """Checks status after each one's lock against v4's: the lock that applies, nvidia-smi's lines.

    status must also change no file. It is needed because status is what the user reads after
    the lock. It runs once, from main().

    Args:
        s: the Scenario.
    """
    mine, theirs = s.system(laptop()), s.system(laptop())
    s.launch(theirs, "v4", *RUN_4_NONE)
    s.launch(mine, "egpuctl", *LOCK_4)
    reference = s.launch(theirs, "v4", "status")
    with open(mine.path(RECORD_FILE), encoding="ascii") as f:
        uptime = json.load(f)["uptime"]
    lines = [
        info(f"In this boot: Setup finished: Gen4 lock, clocks=none ({uptime} s after boot)"),
        info(APPLIES),
    ]
    want = expect_status(reference, lines, smi="lines")
    # v4's system has no run lock and no record, so its files aren't egpuctl's; that status
    # changes nothing is checked below.
    want.files = None
    got = s.launch(mine, "egpuctl", "status")
    s.check("on the terminal", want, got)
    s.expect("status changes no file", got.files == got.before)


@scenario("status, the driver loaded and the link not locked: v4 runs nvidia-smi, egpuctl doesn't")
def _(s):
    """Checks status with the driver loaded and no lock against v4's: no nvidia-smi.

    It is needed because nvidia-smi wakes the GPU, which on an unlocked link can reset the
    laptop. It runs once, from main().

    Args:
        s: the Scenario.
    """
    build = laptop(driver=True)
    reference = s.v4(build, "status")
    s.check("on the terminal", expect_status(reference, [info(NO_RECORD)], smi="skipped"), s.egpuctl(build, "status"))


# -- system --prepare and --restore, v4's prepare and undo

def expect_blocks(run, command):
    """Gives what system --prepare or --restore must do where v4's prepare or undo did a run.

    update-grub's lines become messages once it has finished, after one that says it runs. For
    prepare, v4's closing text loses its last line, which pointed to install, and the softdep
    file comes right after the block file; for undo, v4's copy in /usr/local/sbin is kept, and
    said so. It is needed for every scenario of prepare and restore. It is used by them.

    Args:
        run: v4's Run.
        command: v4's command, "prepare" or "undo".

    Returns:
        An Expected.

    Raises:
        Inconsistent: when v4's stderr isn't its messages, then update-grub's lines.
    """
    want = expect_from(run, err_too=False)
    events = want.events
    own_err = terminal(run.events)[1]
    if not run.err.startswith(own_err):
        raise Inconsistent("v4's stderr isn't its messages, then update-grub's lines")
    lines = run.err[len(own_err):].decode().splitlines()
    tool = index_of(events, lambda e: e[0] == "call" and e[1] in ("update-grub", "grub-mkconfig"))
    if tool is not None:
        events[tool:tool + 1] = [
            info(f"Updating the GRUB menu with {events[tool][1]}"),
            events[tool],
            *map(info, lines),
        ]
        want.changes.append("update-grub's lines as messages, after one that says it runs")
    if command == "prepare":
        closing = as_egpuctl(AUTOMATICALLY.replace("$CMD", V4_CMD))
        if want.closing.endswith("\n" + closing):
            want.closing = want.closing.removesuffix("\n" + closing)
            want.changes.append("prepare's closing text without install")
        # The softdep file comes right after the block file, as v4 never wrote it.
        block = index_of(events, lambda e: e[0] == "msg" and (e[3].startswith("Block for apps / nvidia-modprobe: already in place (") or e[3] == "Created /etc/modprobe.d/egpu-linklock.conf"))
        if block is not None:
            events.insert(block + 1, info(f"Created /{SOFTDEP}"))
            want.files[SOFTDEP] = ("file", stat.S_IFREG | 0o644, fakesys.SOFTDEP.encode())
            want.changes.append(SOFTDEP_ADDED)
    elif info(REMOVED_COPY) in events:
        events.remove(info(REMOVED_COPY))
        reload_ = events.index(("call", "udevadm", "control", "--reload")) + 1
        events.insert(reload_, info(KEPT_COPY))
        copy = "usr/local/sbin/egpu-linklock"
        want.files[copy] = run.before[copy]
        want.changes.append("undo keeps v4's copy in /usr/local/sbin")
    done = "Done. Reboot now." if command == "prepare" else "Done. Reboot to return to the normal setup."
    want.total = 0
    want.result = result_of(events, done)
    want.rc = 0 if want.result[0] else 1
    if not any(e[0] == "msg" and re.search(r"Please run with sudo|Kernel lockdown", e[3]) for e in events):
        lock_files(want.files)
        want.changes.append("the run lock")
    return want


def fresh(system):
    """Makes this laptop as it was before v4's prepare: no block file, no parameters.

    The menu is built without them. It is needed for prepare's scenarios on a fresh laptop. It
    is used as a change for laptop().

    Args:
        system: the System to change.
    """
    system.set_block_file(None)
    system.set_file("/etc/default/grub", fakesys.grub_file(params=False))
    system.rebuild_menu()


# v4's prepare in egpuctl's words: system --prepare.
PREPARE = as_egpuctl_args(("prepare",))


@scenario("system --prepare (v4's prepare): on this laptop as v4 left it, on a fresh one, and with grub-mkconfig")
def _(s):
    """Checks system --prepare against v4's prepare, on the terminal and with --json.

    It is needed because prepare changes how the laptop boots. It runs once, from main().

    Args:
        s: the Scenario.
    """
    for label, build in (
        ("as v4 left it", laptop()),
        ("fresh", laptop(fresh)),
        ("grub-mkconfig", laptop(fresh, without("update-grub"))),
    ):
        reference = s.v4(build, "prepare")
        want = expect_blocks(reference, "prepare")
        s.check(label, want, s.egpuctl(build, *PREPARE))
        s.check(f"{label}, --json", want, s.egpuctl(build, *PREPARE, "--json"), json_mode=True)


@scenario("system --prepare without /etc/default/grub, or without its line: v4's failures")
def _(s):
    """Checks system --prepare without the GRUB file, or without its line, against v4's.

    It is needed because prepare must stop, as v4 did, where it can't add the parameters. It
    runs once, from main().

    Args:
        s: the Scenario.
    """
    for label, change in (
        ("no GRUB file", lambda system: system.set_file("/etc/default/grub", None)),
        ("no GRUB_CMDLINE_LINUX_DEFAULT", lambda system: system.set_file("/etc/default/grub", "GRUB_TIMEOUT=5\n")),
    ):
        reference = s.v4(laptop(fresh, change), "prepare")
        want = expect_blocks(reference, "prepare")
        s.check(label, want, s.egpuctl(laptop(fresh, change), *PREPARE))
        s.check(f"{label}, --json", want, s.egpuctl(laptop(fresh, change), *PREPARE, "--json"), json_mode=True)


def boot_service(system):
    """Puts v4's boot service in place, and its copy in /usr/local/sbin, as its install left them.

    It is needed for restore's scenario with them. It is used as a change for laptop().

    Args:
        system: the System to change.
    """
    system.set_boot_service()
    system.set_file("/usr/local/sbin/egpu-linklock", script, 0o755)


@scenario("system --restore (v4's undo and uninstall): on this laptop as v4 left it, and with v4's boot service and copy")
def _(s):
    """Checks system --restore against v4's undo and uninstall, also with v4's boot service.

    It is needed because restore changes how the laptop boots. It runs once, from main().

    Args:
        s: the Scenario.
    """
    for label, build, command in (
        ("as v4 left it", laptop(), "undo"),
        ("as v4's uninstall", laptop(), "uninstall"),
        ("v4's boot service", laptop(boot_service), "undo"),
    ):
        reference = s.v4(build, command)
        restore = as_egpuctl_args((command,))
        s.check(label, expect_blocks(reference, "undo"), s.egpuctl(build, *restore))


# -- the command line

@scenario("the command line: v4's failures and exit codes, with egpuctl's help (S3)")
def _(s):
    """Checks the command line against v4's: its failures and exit codes, with egpuctl's help.

    egpuctl takes its arguments by a fixed grammar (S3), so a word too many fails, where v4
    ignored it. It is needed because a mistyped command must change nothing. It runs once, from
    main().

    Args:
        s: the Scenario.
    """
    system = s.system(laptop())
    overview = s.launch(system, "egpuctl", "help").out
    help_link = s.launch(system, "egpuctl", "link", "help").out
    # v4's run 4 fast has no counterpart, as link --lock takes no CLOCKS.
    for args in (
        ("run", "5", "none"),
        ("frobnicate",),
        (),
        ("help",),
        ("-h",),
        ("--help",),
        ("run", "4", "none", "extra"),
    ):
        mine = as_egpuctl_args(args)
        label = " ".join(args) or "no command"
        label += f" (egpuctl {' '.join(mine)})" if mine != args else ""
        reference = s.v4(laptop(), *args)
        if args[-1:] == ("extra",):
            s.expect("run 4 none extra: v4 ignores what is too many and runs", reference.rc == 0, f"exit {reference.rc}")
            text = "egpuctl link doesn't take 'extra'"
            want = Expected(1, [failure(text), *SYNC], result=(False, "bad-arguments", text), files=dict(reference.before), err_first=help_link, changes=[NAMES, "S3: arguments to a fixed grammar"])
        else:
            s.expect(f"{label}: v4 prints its usage on stdout", reference.out.startswith(V4_USAGE.encode() + b"\n"), repr(reference.out[:200]))
            want = Expected(reference.rc, [e for e in expect_from(reference, closing="").events], files=dict(reference.files), changes=[NAMES, "help: egpuctl's, not v4's usage"])
            want.result = result_of(want.events, "")
            if args in ((), ("help",), ("-h",), ("--help",)):
                # Help asked for: the overview, on stdout.
                want.rc, want.out_first = 0, overview
            elif args == ("frobnicate",):
                # A command egpuctl doesn't know: the overview, on stderr.
                want.err_first = overview
            else:
                # A mistake in link's arguments: its help, then [X].
                want.err_first = help_link
        s.check(label, want, s.egpuctl(laptop(), *mine))
        if args[:1] == ("run",):
            s.check(f"{label}, --json", want, s.egpuctl(laptop(), *mine, "--json"), json_mode=True)


@scenario("install: v4 sets up its boot service; egpuctl doesn't know it, and changes nothing")
def _(s):
    """Checks install: v4 sets up its boot service; egpuctl doesn't know it, and changes nothing.

    It is needed because the boot service is gone from egpuctl, so v4's install must change
    nothing there. It runs once, from main().

    Args:
        s: the Scenario.
    """
    reference = s.v4(laptop(), "install")
    service = (
        "etc/systemd/system/egpu-linklock.service",
        "etc/udev/rules.d/99-egpu-linklock.rules",
        "usr/local/sbin/egpu-linklock",
    )
    s.expect("v4's install writes its unit, its udev rule and its copy", reference.rc == 0 and all(path in reference.files and path not in reference.before for path in service), f"exit {reference.rc}")
    system = s.system(laptop())
    overview = s.launch(system, "egpuctl", "help").out
    got = s.launch(system, "egpuctl", "install")
    want = Expected(1, [], err_first=overview, files=dict(got.before), changes=[NAMES, "install is gone, with the boot service"])
    s.check("on the terminal", want, got)


def main():
    """Runs the scenarios side by side, then prints their lines in order, and sums up.

    The slow ones start first. Trouble in the harness itself fails the scenario it happens in,
    not the rest. It is needed because most of a scenario's time is v4's sleeps and process
    starts. It runs once, as the script starts.
    """
    results = {}
    lock = threading.Lock()

    def go(index, name, function):
        """Runs one scenario, and keeps it under its index.

        It is needed as the work of one thread. It is used once per scenario.

        Args:
            index: the scenario's place in the order they print in.
            name: its name.
            function: its function.
        """
        s = Scenario(name)
        try:
            function(s)
        except Exception as e:
            # The harness's own trouble fails this scenario, not the rest.
            s.bad("the harness itself", "".join(traceback.format_exception(e)))
        finally:
            shutil.rmtree(s.folder, ignore_errors=True)
        with lock:
            results[index] = s

    # The slow ones first, so that they don't finish last.
    ordered = sorted(enumerate(scenarios), key=lambda item: not item[1][2])
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for index, (name, function, _) in ordered:
            pool.submit(go, index, name, function)
    for index in range(len(scenarios)):
        s = results[index]
        print(f"== {s.name}")
        for verdict, what, detail in s.lines:
            if verdict == "ok":
                ok(what)
            else:
                fail(what, detail)
    finish()


main()
