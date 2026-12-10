"""Checks egpuctl clock --lock CLOCKS and clock --unlock on fake systems, and their plans.

It runs each on fake systems, on the terminal and with --json, and compares stdout, stderr, the
journal and the programs called byte for byte. Afterwards every file of the fake system must be
as it was, but for the run lock and the clock record in /run/egpuctl, whose members are compared
too. It is needed because clock changes the GPU's clocks through nvidia-smi as root, after the
link's lock, and must change both clocks or neither, keep a record the tray reads, and change
nothing when a check fails. It runs as CTest's test clock, in every build.

The fake nvidia-smi answers --query-supported-clocks with the laptop's own list, as its driver
printed it on Dec 3 (fakesystem/supported-clocks.csv), or as a scenario says; it answers -lmc,
-lgc, -rmc and -rgc as a scenario says.

The scenarios: the preflight; each check before nvidia-smi runs, which leave everything as it
was; low on the laptop's list, on lists in another order, and on lists egpuctl can't read, which
change nothing; none and --unlock; nvidia-smi refusing a clock, which the record keeps; Ctrl+C
and termination signals held from the first change to the end (R3); the run lock (H7), which a
plan doesn't take; and a clock record that can't be written.

Usage: check_clock.py EGPUCTL

EGPUCTL is the egpuctl built. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import shlex
import signal
import stat
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import check, fail, finish, ok, result, run
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import EXP_AT, GPU, PORT

# The egpuctl built, as CTest gives it.
egpuctl = sys.argv[1]

# Where the fakes have the Link Status register.
LINK_STATUS = EXP_AT + 0x12

# The programs egpuctl runs to get the journal onto the disk: when it fails, and before each change.
SYNC = [("journalctl", ["--sync"]), ("sync", [])]

# The clock record's path.
RECORD_FILE = "/run/egpuctl/clocks.json"

# A plan's last line.
DRY_DONE = "Dry run: nothing was changed."


def smi(*args):
    """Gives a call of nvidia-smi for the eGPU, as the fakes record it.

    It is needed so that every call egpuctl must make names the GPU as it does, with -i first.
    It is used for each call the checks expect.

    Args:
        *args: the arguments after -i and the GPU's address.

    Returns:
        A tuple (name, arguments).
    """
    return ("nvidia-smi", ["-i", GPU, *args])


# The query of the clocks the driver supports.
QUERY = smi("--query-supported-clocks=memory,graphics", "--format=csv,noheader,nounits")

# The lock of the memory clock at the lowest the driver lists.
LOCK_MEMORY = smi("-lmc", "405,405")

# The lock of the graphics clock at the lowest the driver lists with it.
LOCK_GRAPHICS = smi("-lgc", "180,180")

# The reset of the memory clock to the driver's defaults.
RESET_MEMORY = smi("-rmc")

# The reset of the graphics clock to the driver's defaults.
RESET_GRAPHICS = smi("-rgc")

# What nvidia-smi prints where it succeeds, the laptop's on Dec 4 word for word; egpuctl shows its
# lines as they are, whatever they say.
SET_MEMORY = f'Memory clocks set to "(memClkMin 405, memClkMax 405)" for GPU 00000000:{GPU[5:]}'

# What nvidia-smi prints when it has locked the graphics clock.
SET_GRAPHICS = f'GPU clocks set to "(gpuClkMin 180, gpuClkMax 180)" for GPU 00000000:{GPU[5:]}'

# nvidia-smi's last line when it succeeds.
ALL_DONE = "All done."

# The title of clock's first step.
CHECKS = "Checks"

# What clock says when its checks pass.
GPU_OK = f"GPU {GPU}: the driver is loaded, and the link is locked"

# What clock says of the lowest clocks on the laptop's list.
LOWEST = "The lowest clocks the driver lists: memory 405 MHz, and graphics 180 MHz with it"

# The result of clock --lock low.
LOW_DONE = "Clocks locked low: memory 405 MHz, graphics 180 MHz"

# The result of clock --unlock and --lock none.
NONE_DONE = "Clocks back at the driver's defaults"

# The end of a failure that changed nothing.
UNTOUCHED = "; clocks untouched"

# The failure when the link isn't locked.
NOT_LOCKED = f"The link of the GPU {GPU} isn't locked, so waking the GPU could reset the laptop; clocks untouched."

# The failure while another egpuctl holds the run lock: (result code, message).
BUSY = ("busy", "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished.")


# ---- the messages, as (kind, text), and what output.c makes of them

def step(title):
    """Gives a step's message, as expected() takes it.

    It is needed so that a list of messages reads as what clock shows. It is used for every step
    a check expects.

    Args:
        title: the step's title.

    Returns:
        A tuple ("step", title).
    """
    return ("step", title)


def info(text):
    """Gives an info message, as expected() takes it.

    It is needed so that a list of messages reads as what clock shows. It is used for every info
    a check expects.

    Args:
        text: the message's text.

    Returns:
        A tuple ("info", text).
    """
    return ("info", text)


def warn(text):
    """Gives a warning, as expected() takes it.

    It is needed so that a list of messages reads as what clock shows. It is used for every
    warning a check expects.

    Args:
        text: the warning's text.

    Returns:
        A tuple ("warn", text).
    """
    return ("warn", text)


def line(event, **members):
    """Gives a JSON line as egpuctl prints it, without the result line's members.

    It is needed so that the JSON a check expects is egpuctl's byte for byte. It is used by
    expected() for every message in JSON mode.

    Args:
        event: the event's name.
        **members: its members after "v" and "event", in order.

    Returns:
        The line, with its line break.
    """
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, done):
    """Gives what egpuctl prints and logs for messages, then a failure, a result or a plan's end.

    A step's number and total are 0 in JSON, as clock's steps have none. It is needed so that a
    check gives the messages once, and gets the terminal's, the JSON's and the journal's from
    them. It is used by scenario() for every run.

    Args:
        events: the messages, as step(), info() and warn() give them.
        json_mode: whether egpuctl runs with --json.
        fails: the failure it ends with, a tuple (result code, message), or None.
        done: the text of its result when it succeeds, or None for a plan's end.

    Returns:
        A tuple (stdout, as bytes; stderr, as bytes; the journal).
    """
    out, err, journal = [], [], []
    for kind, text in events:
        if kind == "step":
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n== {text}\n")
            journal.append(f"egpuctl user.notice == {text}")
        elif kind == "info":
            out.append(line("info", text=text) if json_mode else f"  {text}\n")
            journal.append(f"egpuctl user.notice {text}")
        else:
            (out if json_mode else err).append(line("warn", text=text) if json_mode else f"  [!] {text}\n")
            journal.append(f"egpuctl user.warning WARN: {text}")
    if fails is not None:
        code, text = fails
        if json_mode:
            out.append(result(False, code, text).decode())
        else:
            err.append(f"\n[X] {text}\n")
        journal.append(f"egpuctl user.err FAIL: {text}")
    elif done is not None:
        if json_mode:
            out.append(result(True, "done", done).decode())
    elif json_mode:
        out.append(result(True, "done", DRY_DONE).decode())
    else:
        out.append(f"\n== {DRY_DONE}\n")
    return "".join(out).encode(), "".join(err).encode(), journal


# ---- the fake system

def printing(text):
    """Gives a bash command that prints a text exactly.

    It is needed for the fake nvidia-smi's answers, which must reach egpuctl byte for byte. It is
    used for every answer that prints something.

    Args:
        text: the text.

    Returns:
        The command.
    """
    return "printf '%s' " + shlex.quote(text)


def fake_smi(clocks=None, query=0, lmc=None, lgc=None, rmc=None, rgc=None):
    """Gives the script of the fake nvidia-smi: its answer to each option clock uses.

    Any other option fails. It is needed so that each scenario says only the answers that differ
    from a run that succeeds. It is used by laptop() for every fake system with nvidia-smi.

    Args:
        clocks: bash code that prints the list of supported clocks, or None for the laptop's.
        query: the exit code of the query.
        lmc: bash code for -lmc, or None for what nvidia-smi prints when it succeeds.
        lgc: bash code for -lgc, or None for that.
        rmc: bash code for -rmc, or None for that.
        rgc: bash code for -rgc, or None for that.

    Returns:
        The script.
    """
    clocks = printing(fakesys.supported_clocks()) if clocks is None else clocks
    answers = {
        "-lmc": lmc if lmc is not None else printing(f"{SET_MEMORY}\n{ALL_DONE}\n"),
        "-lgc": lgc if lgc is not None else printing(f"{SET_GRAPHICS}\n{ALL_DONE}\n"),
        "-rmc": rmc if rmc is not None else printing(f"{ALL_DONE}\n"),
        "-rgc": rgc if rgc is not None else printing(f"{ALL_DONE}\n"),
    }
    script = ['case $3 in', f'    --query-supported-clocks=*) {clocks}; exit {query} ;;']
    for option, code in answers.items():
        script.append(f'    {option}) {code} ;;')
    script += ['    *) echo "fake nvidia-smi: what is $*?" >&2; exit 99 ;;', 'esac']
    return "\n".join(script) + "\n"


def laptop(locked=True, driver=True, **smi_changes):
    """Gives a builder of this laptop, as link --lock leaves it, with the fake nvidia-smi.

    It is needed as the system clock runs on. It is used for nearly every scenario.

    Args:
        locked: whether the link is locked.
        driver: whether the driver is loaded.
        **smi_changes: the fake nvidia-smi's answers, as fake_smi() takes them.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds this laptop with the fake nvidia-smi on a fake system.

        It is needed as the builder laptop() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system, driver=driver, locked=locked)
        system.add_program("nvidia-smi", fake_smi(**smi_changes))
    return build


def then(build, *changes):
    """Gives a builder that builds a system, then makes changes to it.

    It is needed to change one thing in a system a builder makes. It is used for the scenarios
    that differ from the laptop in one way.

    Args:
        build: a function that builds the system.
        *changes: functions that change it, in order.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def both(system):
        """Builds the system, then makes the changes.

        It is needed as the builder then() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        build(system)
        for change in changes:
            change(system)
    return both


def everything(system):
    """Gives every file of a fake system, with its kind, permissions and data.

    The programs' calls are left out, and /run/mount, where mount keeps notes of its own
    (libmount's utab). It is needed to show that a run changes no file but those it must. It is
    used before and after every run.

    Args:
        system: the FakeSystem.

    Returns:
        Each file's state, by its path: ("file", mode, data), ("link", target) or ("other",
        mode).
    """
    found = {}
    for folder, folders, files in os.walk(system.root):
        if folder == system.root:
            folders[:] = [name for name in folders if name != "calls"]
        if folder == system.run:
            folders[:] = [name for name in folders if name != "mount"]
        for name in folders + files:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode):
                with open(path, "rb") as f:
                    found[path] = ("file", st.st_mode, f.read())
            elif stat.S_ISLNK(st.st_mode):
                found[path] = ("link", os.readlink(path))
            else:
                found[path] = ("other", st.st_mode)
    return found


def lock_files(system):
    """Gives the run lock's files as egpuctl leaves them, in everything()'s form.

    They are its folder, root's and readable by all, with the lock file in it, empty and root's
    alone. It is needed because a command that changes something takes the run lock, and leaves
    its file (H7). It is used for every run that takes it.

    Args:
        system: the FakeSystem.

    Returns:
        The files' states, by their paths.
    """
    folder = os.path.join(system.run, "egpuctl")
    return {
        folder: ("other", stat.S_IFDIR | 0o755),
        os.path.join(folder, "lock"): ("file", stat.S_IFREG | 0o600, b""),
    }


def record_state(got, want, started, ended):
    """Gives the state the clock record's file must be in, in everything()'s form.

    It is root's and readable by all, and one line with the members in egpuctl's order, and a
    time and an uptime of the command, taken from the file where they lie between its start and
    its end. It is needed because the time and the uptime differ from run to run, while every
    other byte must be egpuctl's. It is used after every run that writes the record.

    Args:
        got: the file's state after the run, as everything() gives it, or None.
        want: the record's members but its times, as recorded() gives them.
        started: the time and the time since boot when the run started, as clocks_now() gives
            them.
        ended: the same when it ended.

    Returns:
        The state the file must be in.
    """
    found = {}
    if got is not None and got[0] == "file":
        try:
            found = json.loads(got[2])
        except ValueError:
            pass
    when = {}
    for name, start, end in (("time", started[0], ended[0]), ("uptime", started[1], ended[1])):
        value = found.get(name) if isinstance(found, dict) else None
        when[name] = value if isinstance(value, int) and int(start) <= value <= int(end) + 1 else -1
    members = dict(v=1, version="1.0.0-dev", **when)
    members.update(want)
    return ("file", stat.S_IFREG | 0o644, (json.dumps(members, separators=(",", ":")) + "\n").encode())


def clocks_now():
    """Gives the time, and the time since boot, as the clock record has them.

    It is needed to check the record's time and uptime against the run's. It is used before and
    after every run.

    Returns:
        A tuple (Unix time, seconds since boot).
    """
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


def recorded(system, clocks="low", ok_=True, code="done", text=LOW_DONE):
    """Gives a clock record's members but its times, as clock writes them on a fake system.

    It is needed so that each scenario says only how its record differs from a lock that
    succeeded. It is used for every run that writes the record.

    Args:
        system: the FakeSystem, whose GPU's inode the record holds.
        clocks: low or none.
        ok_: whether the command succeeded.
        code: its result code.
        text: its result's text.

    Returns:
        The members, in egpuctl's order.
    """
    members = dict(gpu=GPU, inode=system.inode(GPU), clocks=clocks)
    if clocks == "low":
        members.update(memory=405, graphics=180)
    members.update(ok=ok_, code=code, text=text)
    return members


# ---- the scenarios

# How many runs the scenarios have made.
scenarios = 0


def scenario(name, build, action, events, calls=(), fails=None, done=None, record=None, locks=None, args=(), prefix=(), changes=None, outputs=(False, True)):
    """Runs egpuctl clock with an action on fake systems, and checks what it did.

    It runs on the terminal and with --json, each on a fresh system; checks its output, journal
    and calls; and afterwards every file must be as it was, but for the run lock, the clock
    record and the changes given. It is needed so that every case is checked alike, in both
    modes. It is used for every case.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        action: clock's words for the action, such as ("--lock", "low").
        events: the messages it must show, as step(), info() and warn() give them.
        calls: the programs it must call, before the journal's sync after a failure.
        fails: the failure it must end with, a tuple (result code, message), or None.
        done: the text of its result when it succeeds, or None for a plan's end.
        record: a function of the system that gives the clock record's members, as recorded()
            does, or None if it writes no record.
        locks: whether it takes the run lock; by default unless it is a plan.
        args: its arguments after the action, such as ("--gpu", GPU).
        prefix: a command to run egpuctl through.
        changes: a function of the system that gives the other files it changes, {path: state},
            or None.
        outputs: the modes to run in: False for the terminal, True for --json.
    """
    global scenarios
    plan = action[0] == "--plan"
    if locks is None:
        locks = not plan
    for json_mode in outputs:
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            build(system)
            before = everything(system)
            after = dict(before)
            if locks:
                after.update(lock_files(system))
            if changes is not None:
                after.update(changes(system))
            label = f"{name}{', --json' if json_mode else ''}"
            out, err, journal = expected(events, json_mode, fails, done)
            command = [*prefix, egpuctl, "clock", *action, *args] + (["--json"] if json_mode else [])
            started = clocks_now()
            check(label, command, 1 if fails else 0, out, err, journal, root=system.root, calls=list(calls) + (SYNC if fails else []))
            ended = clocks_now()
            now = everything(system)
            path = system.path(RECORD_FILE)
            if record is not None:
                after[path] = record_state(now.get(path), record(system), started, ended)
            scenarios += 1
            if now != after:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys() if now.get(p) != after.get(p))
                detail = [f"{p}: got {now.get(os.path.join(system.root, p))!r:.300}, want {after.get(os.path.join(system.root, p))!r:.300}" for p in paths]
                fail(f"{label}: the files afterwards", "\n".join(detail))
            else:
                ok(f"{label}: the files afterwards")


def low_lines(memory=(SET_MEMORY, ALL_DONE), graphics=(SET_GRAPHICS, ALL_DONE)):
    """Gives what clock --lock low shows once it has the lowest pair.

    That is nvidia-smi's lines for each clock, then egpuctl's. It is needed so that a scenario
    can change what nvidia-smi prints. It is used for the locks that succeed.

    Args:
        memory: nvidia-smi's lines for -lmc.
        graphics: its lines for -lgc.

    Returns:
        The messages, as info() gives them.
    """
    return [
        *map(info, memory),
        info("Memory clock locked at 405 MHz"),
        *map(info, graphics),
        info("Graphics clock locked at 180 MHz"),
    ]


# What clock --lock low shows before it changes anything.
LOW_BEGIN = [step(CHECKS), info(GPU_OK), step("Clocks: low"), info(LOWEST)]

# What clock --lock low shows on the laptop.
LOW = LOW_BEGIN + low_lines() + [info(LOW_DONE)]

# The programs clock --lock low calls on the laptop.
LOW_CALLS = [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, *SYNC]

# What clock --unlock shows before it changes anything.
NONE_BEGIN = [step(CHECKS), info(GPU_OK), step("Clocks: none")]

# What clock --unlock shows on the laptop.
NONE = NONE_BEGIN + [info(ALL_DONE), info("Memory clock back at the driver's defaults"), info(ALL_DONE), info("Graphics clock back at the driver's defaults"), info(NONE_DONE)]

# The programs clock --unlock calls on the laptop.
NONE_CALLS = [*SYNC, RESET_MEMORY, RESET_GRAPHICS, *SYNC]

print("== the preflight: root, then kernel lockdown, before anything")
scenario("not root", laptop(), ("--lock", "low"), [], fails=("not-root", "Please run with sudo."), locks=False, prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
scenario("lockdown", then(laptop(), lambda s: s.set_lockdown("integrity")), ("--unlock",), [], fails=("lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks PCI register writes."), locks=False)

print("== low on this laptop: its driver's list, then the memory clock and the graphics clock")
scenario("--lock low", laptop(), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded)
scenario("--lock low --gpu", laptop(), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded, args=("--gpu", GPU))
scenario("--lock low over an earlier record", then(laptop(), lambda s: s.set_clock_record(fakesys.clock_record(clocks="none", memory=None, graphics=None, text=NONE_DONE))), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded)
# Lists in another order, or written otherwise, whose lowest pair is still 405 and 180.
for name, clocks in (
    ("the lowest pair first", "405, 180\n14001, 3090\n405, 885\n"),
    ("a lower graphics clock with a higher memory clock", "810, 100\n405, 180\n405, 187"),
    ("a lower graphics clock with a higher memory clock after", "405, 187\n405, 180\n810, 100"),
    ("leading zeros", "0405, 0180\n"),
    ("its stderr isn't read", "echo 'a warning' >&2; " + printing("405, 180\n")),
):
    script = clocks if "echo" in clocks else printing(clocks)
    scenario(f"--lock low: {name}", laptop(clocks=script), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded)

print("== the driver's list, read before anything changes: one egpuctl can't read changes nothing")


def args_show(text):
    """Gives a text as egpuctl's args_show() shows it.

    Printable ASCII stays as it is, any other byte becomes '?', and after 40 characters comes
    "...". It is needed for a failure that quotes a line egpuctl can't read. It is used for one
    scenario.

    Args:
        text: the text.

    Returns:
        The text as egpuctl shows it.
    """
    shown = "".join(c if " " <= c <= "~" else "?" for c in text[:40])
    return shown + ("..." if len(text) > 40 else "")


# A line egpuctl can't read, with a control code, longer than egpuctl quotes.
LONG_LINE = "405, [N/A]\x1b[31m and more than forty characters"

# What nvidia-smi prints when it finds no GPU.
NO_DEVICES = "No devices were found"
# Lists egpuctl can't read: the fake's answer, its exit code, what clock shows of it, and the
# failure's text.
for name, clocks, query, shown, why in (
    ("nvidia-smi fails", printing(NO_DEVICES + "\n"), 6, [info(NO_DEVICES)], "Could not read the clocks the driver supports (nvidia-smi --query-supported-clocks)"),
    ("an empty list", "", 0, [], "The driver lists no clocks it supports"),
    ("a list with units", printing("memory [MHz], graphics [MHz]\n14001 MHz, 3090 MHz\n405 MHz, 180 MHz\n"), 0, [], "The list of the clocks the driver supports has a line egpuctl can't read, 'memory [MHz], graphics [MHz]'"),
    ("a bad line after good ones", printing(f"405, 180\n{LONG_LINE}\n"), 0, [], f"The list of the clocks the driver supports has a line egpuctl can't read, '{args_show(LONG_LINE)}'"),
    ("a list longer than egpuctl reads, 64 KiB", "for i in $(seq 7300); do echo '405, 180'; done", 0, [], "The list of the clocks the driver supports is longer than egpuctl reads"),
):
    scenario(f"--lock low: {name}", laptop(clocks=clocks, query=query), ("--lock", "low"), [step(CHECKS), info(GPU_OK), step("Clocks: low"), *shown], [QUERY], fails=("clocks-unreadable", why + UNTOUCHED))

print("== nvidia-smi refuses a clock: both clocks or neither, so both go back to the defaults")
# What nvidia-smi prints when it refuses to lock the memory clock.
REFUSED = (
    f"Setting locked memory clocks is not supported for GPU 00000000:{GPU[5:]}.",
    "Treating as warning and moving on.",
    ALL_DONE,
)

# The end of a warning that a clock couldn't be locked.
PUTTING_BACK = "; putting both clocks back to the driver's defaults"

# The warning when the memory clock couldn't be locked.
MEMORY_FAILED = warn("Could not lock the memory clock at 405 MHz" + PUTTING_BACK)

# The warning when the graphics clock couldn't be locked.
GRAPHICS_FAILED = warn("Could not lock the graphics clock at 180 MHz" + PUTTING_BACK)

# What clock shows when the memory clock is back at the driver's defaults.
MEMORY_BACK = [info(ALL_DONE), info("Memory clock back at the driver's defaults")]

# What clock shows when the graphics clock is back at the driver's defaults.
GRAPHICS_BACK = [info(ALL_DONE), info("Graphics clock back at the driver's defaults")]

# The warning when the memory clock couldn't be put back.
MEMORY_NOT_BACK = warn("Could not put the memory clock back to the driver's defaults")

# The warning when the graphics clock couldn't be put back.
GRAPHICS_NOT_BACK = warn("Could not put the graphics clock back to the driver's defaults")

# The failure when a clock couldn't be locked, and both are back.
UNDONE = ("clocks-not-set", "Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); both are back at the driver's defaults")

# The failure when a clock couldn't be locked, nor both put back.
NOT_UNDONE = ("clocks-not-set", "Could not lock the clocks low (memory 405 MHz, graphics 180 MHz), nor put both back to the driver's defaults: 'sudo egpuctl clock --unlock' tries again")

# What clock shows when it has locked the memory clock.
MEMORY_LOCKED = [info(SET_MEMORY), info(ALL_DONE), info("Memory clock locked at 405 MHz")]


def failed_low(fails):
    """Gives the record of a clock --lock low that failed, as scenario() takes it.

    It is needed because a lock that fails still writes its record, with the failure in it. It
    is used for every lock that fails after the first change.

    Args:
        fails: the failure, a tuple (result code, message).

    Returns:
        A function of the system that gives the record's members.
    """
    return lambda s: recorded(s, ok_=False, code=fails[0], text=fails[1])


scenario("--lock low: -lmc fails, so -lgc doesn't run, and both go back", laptop(lmc=printing("\n".join(REFUSED) + "\n") + "; exit 3"), ("--lock", "low"), LOW_BEGIN + [*map(info, REFUSED), MEMORY_FAILED, *MEMORY_BACK, *GRAPHICS_BACK], [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE, record=failed_low(UNDONE))
scenario("--lock low: -lgc fails, and both go back", laptop(lgc="echo 'Unable to set GPU clocks' >&2; exit 2"), ("--lock", "low"), LOW_BEGIN + [*MEMORY_LOCKED, info("Unable to set GPU clocks"), GRAPHICS_FAILED, *MEMORY_BACK, *GRAPHICS_BACK], [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE, record=failed_low(UNDONE))
scenario("--lock low: a signal ends -lmc, and both go back", laptop(lmc="kill -KILL $$"), ("--lock", "low"), LOW_BEGIN + [MEMORY_FAILED, *MEMORY_BACK, *GRAPHICS_BACK], [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE, record=failed_low(UNDONE))
scenario("--lock low: -lgc fails, and -rgc too", laptop(lgc="exit 2", rgc="exit 1"), ("--lock", "low"), LOW_BEGIN + [*MEMORY_LOCKED, GRAPHICS_FAILED, *MEMORY_BACK, GRAPHICS_NOT_BACK], [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS], fails=NOT_UNDONE, record=failed_low(NOT_UNDONE))
scenario("--lock low: -lmc fails, and -rmc too, but -rgc still runs", laptop(lmc="exit 3", rmc="exit 3"), ("--lock", "low"), LOW_BEGIN + [MEMORY_FAILED, MEMORY_NOT_BACK, *GRAPHICS_BACK], [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=NOT_UNDONE, record=failed_low(NOT_UNDONE))

print("== none and --unlock: both clocks back at the driver's defaults")


def none_record(system):
    """Gives the record of a clock --unlock or --lock none that succeeded.

    It is needed for every unlock that succeeds. It is used as scenario()'s record.

    Args:
        system: the FakeSystem.

    Returns:
        The record's members but its times.
    """
    return recorded(system, clocks="none", text=NONE_DONE)


scenario("--unlock", laptop(), ("--unlock",), NONE, NONE_CALLS, done=NONE_DONE, record=none_record)
scenario("--lock none", laptop(), ("--lock", "none"), NONE, NONE_CALLS, done=NONE_DONE, record=none_record)
scenario("--unlock over a record of low", then(laptop(), lambda s: s.set_clock_record(fakesys.clock_record())), ("--unlock",), NONE, NONE_CALLS, done=NONE_DONE, record=none_record)
# The failure when a clock couldn't be put back.
RESET_FAILED = ("clocks-not-set", "Could not put both clocks back to the driver's defaults")

# What nvidia-smi prints when it refuses to reset the memory clock.
NOT_SUPPORTED = "Resetting memory locked clocks is not supported"
scenario("--unlock: -rmc fails, -rgc still runs", laptop(rmc=printing(NOT_SUPPORTED + "\n") + "; exit 3"), ("--unlock",), NONE_BEGIN + [info(NOT_SUPPORTED), warn("Could not put the memory clock back to the driver's defaults"), info(ALL_DONE), info("Graphics clock back at the driver's defaults")], [*SYNC, RESET_MEMORY, RESET_GRAPHICS], fails=RESET_FAILED, record=lambda s: recorded(s, clocks="none", ok_=False, code=RESET_FAILED[0], text=RESET_FAILED[1]))
scenario("--unlock: -rgc fails", laptop(rgc="exit 1"), ("--unlock",), NONE_BEGIN + [info(ALL_DONE), info("Memory clock back at the driver's defaults"), warn("Could not put the graphics clock back to the driver's defaults")], [*SYNC, RESET_MEMORY, RESET_GRAPHICS], fails=RESET_FAILED, record=lambda s: recorded(s, clocks="none", ok_=False, code=RESET_FAILED[0], text=RESET_FAILED[1]))

print("== R3: Ctrl+C and termination signals held from the first change to the end")
# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited.
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")

# Runs egpuctl with SIGHUP ignored, as nohup does it.
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")

# The warning after a lock low during which a signal came, with the signal's name to fill in.
HELD_LOW = "{} came while egpuctl set the clocks; held until both were locked"

# The warning after an unlock during which a signal came.
HELD_NONE = "{} came while egpuctl set the clocks; held until both were back at the driver's defaults"

# The fake's answer to -lmc when it succeeds.
MEMORY_SET = printing(f"{SET_MEMORY}\n{ALL_DONE}\n")


def sending(name, script):
    """Gives an answer of the fake nvidia-smi that first sends egpuctl, its parent, a signal.

    It is needed to have a signal come at a known moment of the run. It is used for the checks of
    R3.

    Args:
        name: the signal's name, such as INT.
        script: what the answer does after.

    Returns:
        The answer, as bash code.
    """
    return f"kill -{name} $PPID; {script}"


scenario("--lock low: Ctrl+C during -lmc, held: -lgc runs, then a warning", laptop(lmc=sending("INT", MEMORY_SET)), ("--lock", "low"), LOW_BEGIN + low_lines() + [warn(HELD_LOW.format("SIGINT")), info(LOW_DONE)], LOW_CALLS, done=LOW_DONE, record=recorded, prefix=DEFAULT_SIGNALS)
scenario("--lock low: SIGTERM during -lgc, held: the same", laptop(lgc=sending("TERM", printing(f"{SET_GRAPHICS}\n{ALL_DONE}\n"))), ("--lock", "low"), LOW_BEGIN + low_lines() + [warn(HELD_LOW.format("SIGTERM")), info(LOW_DONE)], LOW_CALLS, done=LOW_DONE, record=recorded, prefix=DEFAULT_SIGNALS)
scenario("--lock low: SIGHUP during -lmc, ignored as under nohup: nothing said", laptop(lmc=sending("HUP", MEMORY_SET)), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded, prefix=NOHUP)
scenario("--lock low: Ctrl+C during -lmc, then -lgc fails: both go back, the signal dropped", laptop(lmc=sending("INT", MEMORY_SET), lgc="exit 2"), ("--lock", "low"), LOW_BEGIN + [*MEMORY_LOCKED, GRAPHICS_FAILED, *MEMORY_BACK, *GRAPHICS_BACK], [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE, record=failed_low(UNDONE), prefix=DEFAULT_SIGNALS)
scenario("--unlock: Ctrl+C during -rmc, held: -rgc runs, then a warning", laptop(rmc=sending("INT", printing(f"{ALL_DONE}\n"))), ("--unlock",), NONE[:-1] + [warn(HELD_NONE.format("SIGINT")), info(NONE_DONE)], NONE_CALLS, done=NONE_DONE, record=none_record, prefix=DEFAULT_SIGNALS)

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    laptop(clocks=sending("INT", printing(fakesys.supported_clocks())))(system)
    want_after = everything(system)
    want_after.update(lock_files(system))
    got = run([*DEFAULT_SIGNALS, egpuctl, "clock", "--lock", "low"], system.root)
    untouched = everything(system) == want_after
if (got[0], got[4]) == (128 + signal.SIGINT, [QUERY]) and untouched:
    ok("Ctrl+C before the first change, during the driver's list: egpuctl ends at once, and nothing is written but the run lock")
else:
    fail("Ctrl+C before the first change", f"got {got!r:.600}, files as expected: {untouched}")

print("== the checks: nvidia-smi only where status would run it; a failure changes nothing")
# The failure when no NVIDIA GPU is on the bus.
NO_GPU = ("no-gpu", "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")


def no_smi(system):
    """Takes nvidia-smi away from a fake system.

    It is needed for the check that nvidia-smi is installed. It is used with then().

    Args:
        system: the FakeSystem.
    """
    system.add_program("nvidia-smi", installed=False)


def gpu_silent(system):
    """Makes the GPU's config space read as all ones, as a GPU that doesn't answer gives.

    It is needed for the check that the GPU answers before nvidia-smi wakes it. It is used with
    then().

    Args:
        system: the FakeSystem.
    """
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


def port_link_down(system):
    """Makes the port report its link down: Gen4 x4, slot clock, no link active.

    It is needed for the check that the GPU answers before nvidia-smi wakes it. It is used with
    then().

    Args:
        system: the FakeSystem.
    """
    system.patch_config(PORT, LINK_STATUS, 2, 0x1044)


# Each check that stops clock, with the system that fails it and the failure.
for name, build, fails in (
    ("the driver isn't loaded", laptop(driver=False), ("driver-not-loaded", "The NVIDIA driver isn't loaded, so there are no clocks to set: 'sudo egpuctl link --lock 4' locks the link and loads it.")),
    ("nvidia-smi isn't installed", then(laptop(), no_smi), ("no-nvidia-smi", "nvidia-smi not found; clocks untouched")),
    ("no box", then(lambda s: fakesys.laptop(s, box=False, driver=True), lambda s: s.add_program("nvidia-smi", fake_smi())), NO_GPU),
    ("the GPU reads as all ones", then(laptop(), gpu_silent), ("gpu-not-answering", f"The GPU {GPU} doesn't answer on the bus; clocks untouched.")),
    ("the port reports its link down", then(laptop(), port_link_down), ("gpu-not-answering", f"The GPU {GPU} doesn't answer on the bus; clocks untouched.")),
    ("the link isn't locked", laptop(locked=False), ("link-not-locked", NOT_LOCKED)),
):
    for action in (("--lock", "low"), ("--unlock",), ("--plan", "lock", "low")):
        scenario(f"{name}: {' '.join(action)}", build, action, [step(CHECKS + (" (dry run)" if action[0] == "--plan" else ""))], fails=fails)
scenario("--gpu an address not on the bus", laptop(), ("--lock", "low"), [step(CHECKS)], fails=("gpu-not-found", "GPU address '0000:04:00.0' not found"), args=("--gpu", "0000:04:00.0"))

print("== the plans: every check, the driver's list, the calls they would make; no change")
# What a plan shows of the clock record it would write.
WOULD_RECORD = info(f"Would record the clocks in {RECORD_FILE}")

# What clock --plan lock low shows on the laptop.
PLAN_LOW = [
    step(CHECKS + " (dry run)"),
    info(GPU_OK),
    step("Clocks: low (dry run)"),
    info(LOWEST),
    info(f"Would run nvidia-smi -i {GPU} -lmc 405,405"),
    info(f"Would run nvidia-smi -i {GPU} -lgc 180,180"),
    info("Would put both clocks back to the driver's defaults (-rmc, -rgc) if either can't be locked"),
    WOULD_RECORD,
]
scenario("--plan lock low", laptop(), ("--plan", "lock", "low"), PLAN_LOW, [QUERY])
# What clock --plan unlock and --plan lock none show on the laptop.
PLAN_NONE = [
    step(CHECKS + " (dry run)"),
    info(GPU_OK),
    step("Clocks: none (dry run)"),
    info(f"Would run nvidia-smi -i {GPU} -rmc"),
    info(f"Would run nvidia-smi -i {GPU} -rgc"),
    WOULD_RECORD,
]
scenario("--plan unlock", laptop(), ("--plan", "unlock"), PLAN_NONE)
scenario("--plan lock none", laptop(), ("--plan", "lock", "none"), PLAN_NONE)
scenario("--plan lock low: a list egpuctl can't read", laptop(clocks=""), ("--plan", "lock", "low"), [step(CHECKS + " (dry run)"), info(GPU_OK), step("Clocks: low (dry run)")], [QUERY], fails=("clocks-unreadable", "The driver lists no clocks it supports" + UNTOUCHED))

print("== the run lock (H7): taken before anything; a plan takes none")
# The run locks taken, as another egpuctl would hold them, until the checks of the run lock end.
held = []


def holding(system):
    """Takes a fake system's run lock, as another egpuctl would hold it, and keeps it in held.

    It is needed for the checks of the run lock (H7). It is used with then().

    Args:
        system: the FakeSystem.
    """
    held.append(system.hold_run_lock())


for action in (("--lock", "low"), ("--unlock",)):
    scenario(f"{' '.join(action)} while another egpuctl holds the run lock: busy", then(laptop(), holding), action, [], fails=BUSY, locks=True)
scenario("--plan lock low while another egpuctl holds it: as ever", then(laptop(), holding), ("--plan", "lock", "low"), PLAN_LOW, [QUERY], locks=True)
for holder in held:
    holder.close()

print("== a clock record that can't be written: a warning; the result stands")


def record_folder(system):
    """Puts a folder where the clock record goes, so that it can't be written.

    It is needed to show that a record that can't be written gives a warning and leaves the
    result as it was. It is used with then().

    Args:
        system: the FakeSystem.
    """
    os.makedirs(system.path(RECORD_FILE))


scenario("--unlock, the record's path a folder", then(laptop(), record_folder), ("--unlock",), NONE[:-1] + [info(NONE_DONE), warn(f"Could not write the clock record {RECORD_FILE}: Is a directory")], NONE_CALLS, done=NONE_DONE)

print(f"  ({scenarios} runs)")
finish()
