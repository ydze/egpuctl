"""check_clock.py EGPUCTL: egpuctl clock --lock CLOCKS and clock --unlock on fake systems (since
step 19), and their plans, on the terminal and with --json.

The fake nvidia-smi answers --query-supported-clocks with the laptop's own list, as its driver
printed it on Dec 3 (fakesystem/supported-clocks.csv), or as a scenario says; it answers -lmc,
-lgc, -rmc and -rgc as a scenario says. stdout, stderr, the journal and the programs called are
compared byte for byte. Afterwards every file of the fake system must be as it was, but for the
run lock and the clock record in /run/egpuctl, whose members are compared too.

The scenarios: v4's preflight; each check before nvidia-smi runs, which leave everything as it
was; low on the laptop's list, on lists in another order, and on lists egpuctl can't read, which
change nothing; none and --unlock; nvidia-smi refusing a clock, which the record keeps; since
step 20 Ctrl+C and termination signals held from the first change to the end (R3); the run lock
(H7), which a plan doesn't take; and a clock record that can't be written.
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
from testlib import check, fail, finish, ok, result, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import EXP_AT, GPU, PORT  # noqa: E402

egpuctl = sys.argv[1]
LINK_STATUS = EXP_AT + 0x12   # where the fakes have it
SYNC = [("journalctl", ["--sync"]), ("sync", [])]
RECORD_FILE = "/run/egpuctl/clocks.json"
DRY_DONE = "Dry run: nothing was changed."


def smi(*args):
    """A call of nvidia-smi for the eGPU"""
    return ("nvidia-smi", ["-i", GPU, *args])


QUERY = smi("--query-supported-clocks=memory,graphics", "--format=csv,noheader,nounits")
LOCK_MEMORY = smi("-lmc", "405,405")
LOCK_GRAPHICS = smi("-lgc", "180,180")
RESET_MEMORY = smi("-rmc")
RESET_GRAPHICS = smi("-rgc")

# What nvidia-smi prints where it succeeds, the laptop's on Dec 4 word for word; egpuctl shows its
# lines as they are, whatever they say
SET_MEMORY = f'Memory clocks set to "(memClkMin 405, memClkMax 405)" for GPU 00000000:{GPU[5:]}'
SET_GRAPHICS = f'GPU clocks set to "(gpuClkMin 180, gpuClkMax 180)" for GPU 00000000:{GPU[5:]}'
ALL_DONE = "All done."

# What clock says
CHECKS = "Checks"
GPU_OK = f"GPU {GPU}: the driver is loaded, and the link is locked"
LOWEST = "The lowest clocks the driver lists: memory 405 MHz, and graphics 180 MHz with it"
LOW_DONE = "Clocks locked low: memory 405 MHz, graphics 180 MHz"
NONE_DONE = "Clocks back at the driver's defaults"
UNTOUCHED = "; clocks untouched"
NOT_LOCKED = (f"The link of the GPU {GPU} isn't locked, so waking the GPU could reset the laptop;"
              " clocks untouched.")
BUSY = ("busy", "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, "
                "system --prepare or system --restore is running. Try again once it has "
                "finished.")


# ---- the messages, as (kind, text), and what output.c makes of them

def step(title):
    return ("step", title)


def info(text):
    return ("info", text)


def warn(text):
    return ("warn", text)


def line(event, **members):
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, done):
    """What egpuctl prints and logs for EVENTS, then the failure FAILS, (result code, message);
    or else the result DONE, its text; or else a plan's end: (stdout, stderr, journal)"""
    out, err, journal = [], [], []
    for kind, text in events:
        if kind == "step":
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n== {text}\n")
            journal.append(f"egpuctl user.notice == {text}")
        elif kind == "info":
            out.append(line("info", text=text) if json_mode else f"  {text}\n")
            journal.append(f"egpuctl user.notice {text}")
        else:
            (out if json_mode else err).append(line("warn", text=text) if json_mode
                                               else f"  [!] {text}\n")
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
    """A bash command that prints TEXT exactly"""
    return "printf '%s' " + shlex.quote(text)


def fake_smi(clocks=None, query=0, lmc=None, lgc=None, rmc=None, rgc=None):
    """The fake nvidia-smi: for the query, CLOCKS (the laptop's list if None, or bash code), then
    exit QUERY; for -lmc, -lgc, -rmc and -rgc, bash code, by default what nvidia-smi prints when
    it succeeds. Anything else fails."""
    clocks = printing(fakesys.supported_clocks()) if clocks is None else clocks
    answers = {
        "-lmc": lmc if lmc is not None else printing(f"{SET_MEMORY}\n{ALL_DONE}\n"),
        "-lgc": lgc if lgc is not None else printing(f"{SET_GRAPHICS}\n{ALL_DONE}\n"),
        "-rmc": rmc if rmc is not None else printing(f"{ALL_DONE}\n"),
        "-rgc": rgc if rgc is not None else printing(f"{ALL_DONE}\n"),
    }
    script = ['case $3 in',
              f'    --query-supported-clocks=*) {clocks}; exit {query} ;;']
    for option, code in answers.items():
        script.append(f'    {option}) {code} ;;')
    script += ['    *) echo "fake nvidia-smi: what is $*?" >&2; exit 99 ;;', 'esac']
    return "\n".join(script) + "\n"


def laptop(locked=True, driver=True, **smi_changes):
    """This laptop with the driver loaded and the link locked, as link --lock leaves it, and the
    fake nvidia-smi as SMI_CHANGES say (fake_smi())"""
    def build(system):
        fakesys.laptop(system, driver=driver, locked=locked)
        system.add_program("nvidia-smi", fake_smi(**smi_changes))
    return build


def then(build, *changes):
    """BUILD, then each of CHANGES, a function of the system"""
    def both(system):
        build(system)
        for change in changes:
            change(system)
    return both


def everything(system):
    """Every file of the fake system, with its kind, permissions and data; but the programs'
    calls, and /run/mount, where mount keeps notes of its own (libmount's utab)"""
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
    """The run lock as egpuctl leaves it: its folder, root's and readable by all, with the lock
    file in it, empty and root's alone"""
    folder = os.path.join(system.run, "egpuctl")
    return {folder: ("other", stat.S_IFDIR | 0o755),
            os.path.join(folder, "lock"): ("file", stat.S_IFREG | 0o600, b"")}


def record_state(got, want, started, ended):
    """The state the clock record's file must be in: root's and readable by all, one line with
    WANT's members in egpuctl's order, and a time and an uptime of the command, between STARTED
    and ENDED, (Unix time, time since boot), taken from GOT, the file's state, where they lie
    there"""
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
    return ("file", stat.S_IFREG | 0o644,
            (json.dumps(members, separators=(",", ":")) + "\n").encode())


def clocks_now():
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


def recorded(system, clocks="low", ok_=True, code="done", text=LOW_DONE):
    """A clock record's members but its times, as clock writes it on SYSTEM"""
    members = dict(gpu=GPU, inode=system.inode(GPU), clocks=clocks)
    if clocks == "low":
        members.update(memory=405, graphics=180)
    members.update(ok=ok_, code=code, text=text)
    return members


# ---- the scenarios

scenarios = 0


def scenario(name, build, action, events, calls=(), fails=None, done=None, record=None,
             locks=None, args=(), prefix=(), changes=None, outputs=(False, True)):
    """Runs egpuctl clock ACTION ARGS, ACTION being its words such as ("--lock", "low"), on a fake
    system that BUILD makes, on the terminal and with --json (OUTPUTS), each on a fresh system.
    Expects EVENTS, then the failure FAILS, (result code, message), or the result DONE, or a
    plan's end; CALLS, then the journal's sync after a failure. Afterwards every file must be as
    it was, but for the run lock, which a command that changes something takes (LOCKS, by default
    unless it is a plan or stops before it), the clock record with RECORD(system)'s members if
    given, and CHANGES(system), {path: state}."""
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
            command = [*prefix, egpuctl, "clock", *action, *args] + (["--json"] if json_mode
                                                                      else [])
            started = clocks_now()
            check(label, command, 1 if fails else 0, out, err, journal, root=system.root,
                  calls=list(calls) + (SYNC if fails else []))
            ended = clocks_now()
            now = everything(system)
            path = system.path(RECORD_FILE)
            if record is not None:
                after[path] = record_state(now.get(path), record(system), started, ended)
            scenarios += 1
            if now != after:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys()
                               if now.get(p) != after.get(p))
                detail = [f"{p}: got {now.get(os.path.join(system.root, p))!r:.300}, want "
                          f"{after.get(os.path.join(system.root, p))!r:.300}" for p in paths]
                fail(f"{label}: the files afterwards", "\n".join(detail))
            else:
                ok(f"{label}: the files afterwards")


def low_lines(memory=(SET_MEMORY, ALL_DONE), graphics=(SET_GRAPHICS, ALL_DONE)):
    """What clock --lock low shows once it has the lowest pair: nvidia-smi's lines for each
    clock, then egpuctl's"""
    return [*map(info, memory), info("Memory clock locked at 405 MHz"),
            *map(info, graphics), info("Graphics clock locked at 180 MHz")]


LOW_BEGIN = [step(CHECKS), info(GPU_OK), step("Clocks: low"), info(LOWEST)]
LOW = LOW_BEGIN + low_lines() + [info(LOW_DONE)]
LOW_CALLS = [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, *SYNC]
NONE_BEGIN = [step(CHECKS), info(GPU_OK), step("Clocks: none")]
NONE = NONE_BEGIN + [info(ALL_DONE), info("Memory clock back at the driver's defaults"),
                     info(ALL_DONE), info("Graphics clock back at the driver's defaults"),
                     info(NONE_DONE)]
NONE_CALLS = [*SYNC, RESET_MEMORY, RESET_GRAPHICS, *SYNC]

print("== v4's preflight: root, then kernel lockdown, before anything")
scenario("not root", laptop(), ("--lock", "low"), [], fails=("not-root", "Please run with sudo."),
         locks=False, prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
scenario("lockdown", then(laptop(), lambda s: s.set_lockdown("integrity")), ("--unlock",), [],
         fails=("lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks "
                            "PCI register writes."), locks=False)

print("== low on this laptop: its driver's list, then the memory clock and the graphics clock")
scenario("--lock low", laptop(), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE,
         record=recorded)
scenario("--lock low --gpu", laptop(), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE,
         record=recorded, args=("--gpu", GPU))
scenario("--lock low over an earlier record", then(laptop(), lambda s: s.set_clock_record(
             fakesys.clock_record(clocks="none", memory=None, graphics=None, text=NONE_DONE))),
         ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE, record=recorded)
for name, clocks in (
        ("the lowest pair first", "405, 180\n14001, 3090\n405, 885\n"),
        ("a lower graphics clock with a higher memory clock", "810, 100\n405, 180\n405, 187"),
        ("a lower graphics clock with a higher memory clock after", "405, 187\n405, 180\n810, 100"),
        ("leading zeros", "0405, 0180\n"),
        ("its stderr isn't read", "echo 'a warning' >&2; " + printing("405, 180\n"))):
    script = clocks if "echo" in clocks else printing(clocks)
    scenario(f"--lock low: {name}", laptop(clocks=script), ("--lock", "low"), LOW, LOW_CALLS,
             done=LOW_DONE, record=recorded)

print("== the driver's list, read before anything changes: one egpuctl can't read changes nothing")


def args_show(text):
    """TEXT as args_show() shows it: printable ASCII as it is, any other byte as '?', and after
    40 characters "...\""""
    shown = "".join(c if " " <= c <= "~" else "?" for c in text[:40])
    return shown + ("..." if len(text) > 40 else "")


LONG_LINE = "405, [N/A]\x1b[31m and more than forty characters"
NO_DEVICES = "No devices were found"
for name, clocks, query, shown, why in (
        ("nvidia-smi fails", printing(NO_DEVICES + "\n"), 6, [info(NO_DEVICES)],
         "Could not read the clocks the driver supports (nvidia-smi --query-supported-clocks)"),
        ("an empty list", "", 0, [], "The driver lists no clocks it supports"),
        ("a list with units",
         printing("memory [MHz], graphics [MHz]\n14001 MHz, 3090 MHz\n405 MHz, 180 MHz\n"), 0, [],
         "The list of the clocks the driver supports has a line egpuctl can't read, "
         "'memory [MHz], graphics [MHz]'"),
        ("a bad line after good ones", printing(f"405, 180\n{LONG_LINE}\n"), 0, [],
         "The list of the clocks the driver supports has a line egpuctl can't read, "
         f"'{args_show(LONG_LINE)}'"),
        ("a list longer than egpuctl reads, 64 KiB",
         "for i in $(seq 7300); do echo '405, 180'; done", 0, [],
         "The list of the clocks the driver supports is longer than egpuctl reads")):
    scenario(f"--lock low: {name}", laptop(clocks=clocks, query=query), ("--lock", "low"),
             [step(CHECKS), info(GPU_OK), step("Clocks: low"), *shown], [QUERY],
             fails=("clocks-unreadable", why + UNTOUCHED))

print("== nvidia-smi refuses a clock: both clocks or neither, so both go back to the defaults")
REFUSED = (f"Setting locked memory clocks is not supported for GPU 00000000:{GPU[5:]}.",
           "Treating as warning and moving on.", ALL_DONE)
PUTTING_BACK = "; putting both clocks back to the driver's defaults"
MEMORY_FAILED = warn("Could not lock the memory clock at 405 MHz" + PUTTING_BACK)
GRAPHICS_FAILED = warn("Could not lock the graphics clock at 180 MHz" + PUTTING_BACK)
MEMORY_BACK = [info(ALL_DONE), info("Memory clock back at the driver's defaults")]
GRAPHICS_BACK = [info(ALL_DONE), info("Graphics clock back at the driver's defaults")]
MEMORY_NOT_BACK = warn("Could not put the memory clock back to the driver's defaults")
GRAPHICS_NOT_BACK = warn("Could not put the graphics clock back to the driver's defaults")
UNDONE = ("clocks-not-set", "Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); "
                            "both are back at the driver's defaults")
NOT_UNDONE = ("clocks-not-set", "Could not lock the clocks low (memory 405 MHz, graphics 180 "
                                "MHz), nor put both back to the driver's defaults: 'sudo egpuctl "
                                "clock --unlock' tries again")
MEMORY_LOCKED = [info(SET_MEMORY), info(ALL_DONE), info("Memory clock locked at 405 MHz")]


def failed_low(fails):
    """The record of a clock --lock low that failed with FAILS"""
    return lambda s: recorded(s, ok_=False, code=fails[0], text=fails[1])


scenario("--lock low: -lmc fails, so -lgc doesn't run, and both go back",
         laptop(lmc=printing("\n".join(REFUSED) + "\n") + "; exit 3"), ("--lock", "low"),
         LOW_BEGIN + [*map(info, REFUSED), MEMORY_FAILED, *MEMORY_BACK, *GRAPHICS_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE,
         record=failed_low(UNDONE))
scenario("--lock low: -lgc fails, and both go back",
         laptop(lgc="echo 'Unable to set GPU clocks' >&2; exit 2"), ("--lock", "low"),
         LOW_BEGIN + [*MEMORY_LOCKED, info("Unable to set GPU clocks"), GRAPHICS_FAILED,
                      *MEMORY_BACK, *GRAPHICS_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE,
         record=failed_low(UNDONE))
scenario("--lock low: a signal ends -lmc, and both go back", laptop(lmc="kill -KILL $$"),
         ("--lock", "low"), LOW_BEGIN + [MEMORY_FAILED, *MEMORY_BACK, *GRAPHICS_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE,
         record=failed_low(UNDONE))
scenario("--lock low: -lgc fails, and -rgc too",
         laptop(lgc="exit 2", rgc="exit 1"), ("--lock", "low"),
         LOW_BEGIN + [*MEMORY_LOCKED, GRAPHICS_FAILED, *MEMORY_BACK, GRAPHICS_NOT_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS],
         fails=NOT_UNDONE, record=failed_low(NOT_UNDONE))
scenario("--lock low: -lmc fails, and -rmc too, but -rgc still runs",
         laptop(lmc="exit 3", rmc="exit 3"), ("--lock", "low"),
         LOW_BEGIN + [MEMORY_FAILED, MEMORY_NOT_BACK, *GRAPHICS_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, RESET_MEMORY, RESET_GRAPHICS], fails=NOT_UNDONE,
         record=failed_low(NOT_UNDONE))

print("== none and --unlock: both clocks back at the driver's defaults")
none_record = lambda s: recorded(s, clocks="none", text=NONE_DONE)  # noqa: E731
scenario("--unlock", laptop(), ("--unlock",), NONE, NONE_CALLS, done=NONE_DONE,
         record=none_record)
scenario("--lock none", laptop(), ("--lock", "none"), NONE, NONE_CALLS, done=NONE_DONE,
         record=none_record)
scenario("--unlock over a record of low",
         then(laptop(), lambda s: s.set_clock_record(fakesys.clock_record())), ("--unlock",),
         NONE, NONE_CALLS, done=NONE_DONE, record=none_record)
RESET_FAILED = ("clocks-not-set", "Could not put both clocks back to the driver's defaults")
NOT_SUPPORTED = "Resetting memory locked clocks is not supported"
scenario("--unlock: -rmc fails, -rgc still runs",
         laptop(rmc=printing(NOT_SUPPORTED + "\n") + "; exit 3"), ("--unlock",),
         NONE_BEGIN + [info(NOT_SUPPORTED),
                       warn("Could not put the memory clock back to the driver's defaults"),
                       info(ALL_DONE), info("Graphics clock back at the driver's defaults")],
         [*SYNC, RESET_MEMORY, RESET_GRAPHICS], fails=RESET_FAILED,
         record=lambda s: recorded(s, clocks="none", ok_=False, code=RESET_FAILED[0],
                                   text=RESET_FAILED[1]))
scenario("--unlock: -rgc fails", laptop(rgc="exit 1"), ("--unlock",),
         NONE_BEGIN + [info(ALL_DONE), info("Memory clock back at the driver's defaults"),
                       warn("Could not put the graphics clock back to the driver's defaults")],
         [*SYNC, RESET_MEMORY, RESET_GRAPHICS], fails=RESET_FAILED,
         record=lambda s: recorded(s, clocks="none", ok_=False, code=RESET_FAILED[0],
                                   text=RESET_FAILED[1]))

print("== R3 since step 20: Ctrl+C and termination signals held from the first change to the end")
# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited; and then with SIGHUP ignored, as nohup does it
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")
HELD_LOW = "{} came while egpuctl set the clocks; held until both were locked"
HELD_NONE = "{} came while egpuctl set the clocks; held until both were back at the driver's defaults"
MEMORY_SET = printing(f"{SET_MEMORY}\n{ALL_DONE}\n")


def sending(name, script):
    """An answer of the fake nvidia-smi that first sends egpuctl, its parent, the signal NAME,
    such as INT, then does SCRIPT"""
    return f"kill -{name} $PPID; {script}"


scenario("--lock low: Ctrl+C during -lmc, held: -lgc runs, then a warning",
         laptop(lmc=sending("INT", MEMORY_SET)), ("--lock", "low"),
         LOW_BEGIN + low_lines() + [warn(HELD_LOW.format("SIGINT")), info(LOW_DONE)], LOW_CALLS,
         done=LOW_DONE, record=recorded, prefix=DEFAULT_SIGNALS)
scenario("--lock low: SIGTERM during -lgc, held: the same",
         laptop(lgc=sending("TERM", printing(f"{SET_GRAPHICS}\n{ALL_DONE}\n"))), ("--lock", "low"),
         LOW_BEGIN + low_lines() + [warn(HELD_LOW.format("SIGTERM")), info(LOW_DONE)], LOW_CALLS,
         done=LOW_DONE, record=recorded, prefix=DEFAULT_SIGNALS)
scenario("--lock low: SIGHUP during -lmc, ignored as under nohup: nothing said",
         laptop(lmc=sending("HUP", MEMORY_SET)), ("--lock", "low"), LOW, LOW_CALLS, done=LOW_DONE,
         record=recorded, prefix=NOHUP)
scenario("--lock low: Ctrl+C during -lmc, then -lgc fails: both go back, the signal dropped",
         laptop(lmc=sending("INT", MEMORY_SET), lgc="exit 2"), ("--lock", "low"),
         LOW_BEGIN + [*MEMORY_LOCKED, GRAPHICS_FAILED, *MEMORY_BACK, *GRAPHICS_BACK],
         [QUERY, *SYNC, LOCK_MEMORY, LOCK_GRAPHICS, RESET_MEMORY, RESET_GRAPHICS], fails=UNDONE,
         record=failed_low(UNDONE), prefix=DEFAULT_SIGNALS)
scenario("--unlock: Ctrl+C during -rmc, held: -rgc runs, then a warning",
         laptop(rmc=sending("INT", printing(f"{ALL_DONE}\n"))), ("--unlock",),
         NONE[:-1] + [warn(HELD_NONE.format("SIGINT")), info(NONE_DONE)], NONE_CALLS,
         done=NONE_DONE, record=none_record, prefix=DEFAULT_SIGNALS)

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    laptop(clocks=sending("INT", printing(fakesys.supported_clocks())))(system)
    want_after = everything(system)
    want_after.update(lock_files(system))
    got = run([*DEFAULT_SIGNALS, egpuctl, "clock", "--lock", "low"], system.root)
    untouched = everything(system) == want_after
if (got[0], got[4]) == (128 + signal.SIGINT, [QUERY]) and untouched:
    ok("Ctrl+C before the first change, during the driver's list: egpuctl ends at once, and "
       "nothing is written but the run lock")
else:
    fail("Ctrl+C before the first change", f"got {got!r:.600}, files as expected: {untouched}")

print("== the checks: nvidia-smi only where status would run it; a failure changes nothing")
NO_GPU = ("no-gpu",
          "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")


def no_smi(system):
    system.add_program("nvidia-smi", installed=False)


def gpu_silent(system):
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


def port_link_down(system):
    system.patch_config(PORT, LINK_STATUS, 2, 0x1044)   # Gen4 x4, slot clock, no link active


for name, build, fails in (
        ("the driver isn't loaded", laptop(driver=False),
         ("driver-not-loaded", "The NVIDIA driver isn't loaded, so there are no clocks to set: "
                               "'sudo egpuctl link --lock 4' locks the link and loads it.")),
        ("nvidia-smi isn't installed", then(laptop(), no_smi),
         ("no-nvidia-smi", "nvidia-smi not found; clocks untouched")),
        ("no box", then(lambda s: fakesys.laptop(s, box=False, driver=True),
                        lambda s: s.add_program("nvidia-smi", fake_smi())), NO_GPU),
        ("the GPU reads as all ones", then(laptop(), gpu_silent),
         ("gpu-not-answering", f"The GPU {GPU} doesn't answer on the bus; clocks untouched.")),
        ("the port reports its link down", then(laptop(), port_link_down),
         ("gpu-not-answering", f"The GPU {GPU} doesn't answer on the bus; clocks untouched.")),
        ("the link isn't locked", laptop(locked=False), ("link-not-locked", NOT_LOCKED))):
    for action in (("--lock", "low"), ("--unlock",), ("--plan", "lock", "low")):
        scenario(f"{name}: {' '.join(action)}", build, action, [step(CHECKS + (
                     " (dry run)" if action[0] == "--plan" else ""))], fails=fails)
scenario("--gpu an address not on the bus", laptop(), ("--lock", "low"), [step(CHECKS)],
         fails=("gpu-not-found", "GPU address '0000:04:00.0' not found"),
         args=("--gpu", "0000:04:00.0"))

print("== the plans: every check, the driver's list, the calls they would make; no change")
WOULD_RECORD = info(f"Would record the clocks in {RECORD_FILE}")
PLAN_LOW = [step(CHECKS + " (dry run)"), info(GPU_OK), step("Clocks: low (dry run)"), info(LOWEST),
            info(f"Would run nvidia-smi -i {GPU} -lmc 405,405"),
            info(f"Would run nvidia-smi -i {GPU} -lgc 180,180"),
            info("Would put both clocks back to the driver's defaults (-rmc, -rgc) if either "
                 "can't be locked"), WOULD_RECORD]
scenario("--plan lock low", laptop(), ("--plan", "lock", "low"), PLAN_LOW, [QUERY])
PLAN_NONE = [step(CHECKS + " (dry run)"), info(GPU_OK), step("Clocks: none (dry run)"),
             info(f"Would run nvidia-smi -i {GPU} -rmc"),
             info(f"Would run nvidia-smi -i {GPU} -rgc"), WOULD_RECORD]
scenario("--plan unlock", laptop(), ("--plan", "unlock"), PLAN_NONE)
scenario("--plan lock none", laptop(), ("--plan", "lock", "none"), PLAN_NONE)
scenario("--plan lock low: a list egpuctl can't read", laptop(clocks=""),
         ("--plan", "lock", "low"),
         [step(CHECKS + " (dry run)"), info(GPU_OK), step("Clocks: low (dry run)")], [QUERY],
         fails=("clocks-unreadable", "The driver lists no clocks it supports" + UNTOUCHED))

print("== the run lock (H7): taken before anything; a plan takes none")
held = []   # run locks taken, as another egpuctl would hold them


def holding(system):
    held.append(system.hold_run_lock())


for action in (("--lock", "low"), ("--unlock",)):
    scenario(f"{' '.join(action)} while another egpuctl holds the run lock: busy",
             then(laptop(), holding), action, [], fails=BUSY, locks=True)
scenario("--plan lock low while another egpuctl holds it: as ever", then(laptop(), holding),
         ("--plan", "lock", "low"), PLAN_LOW, [QUERY], locks=True)
for holder in held:
    holder.close()

print("== a clock record that can't be written: a warning; the result stands")


def record_folder(system):
    os.makedirs(system.path(RECORD_FILE))


scenario("--unlock, the record's path a folder", then(laptop(), record_folder), ("--unlock",),
         NONE[:-1] + [info(NONE_DONE), warn(f"Could not write the clock record {RECORD_FILE}: "
                                            "Is a directory")],
         NONE_CALLS, done=NONE_DONE)

print(f"  ({scenarios} runs)")
finish()
