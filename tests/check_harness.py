"""check_harness.py EGPUCTL V4: the comparison harness. v4 and egpuctl, each on its own copy of a
simulated laptop, compared.

Each scenario builds this laptop in some state, runs v4 on one copy and egpuctl on another, and
compares what each did: its exit code, what it printed, its timeline and every file of the fake
system afterwards. v4 runs unchanged, as the user runs it with sudo: by its own path, with a
clean environment (sudo's has no INVOCATION_ID, which would make v4 act as a service). The fake
system (fakesystem/) mounts its fakes over the real paths, v4's setpci, logger and dmesg among
them (v4tools.py), and hardware.py serves the devices' registers and power/control: it plays
the hardware's part, the retrain, a lock the hardware ignores, a GPU that dies, a box that comes
back, a write the kernel refuses, the driver's changes as it loads.

The timeline is everything a run did, in order: each message it logged, each program it ran,
each write to a register or a power/control, and what the hardware did, as hardware.py saw it.
What egpuctl must do is worked out from what v4 did, with the deliberate changes under Feature
parity in docs/DESIGN.md, named where a scenario relies on one; anything else that differs
fails. Always: egpuctl's names where v4 named itself, egpuctl's sync right before the retrain
(R4), its run lock and its lock record. On the terminal both print their messages by the same
rules, which the harness checks on v4's output too.

For egpuctl's new parts, v4 is the reference as well: the dry run must plan exactly the writes
and programs v4's run made; the JSON lines must carry v4's messages, and the result code of v4's
stopping point; a held Ctrl+C must finish the lock as v4 does without one. Where egpuctl stops on
purpose and v4 doesn't (H1, a write the kernel refuses), the simulator shows v4 then loading the
driver on an unlocked link: a hazard, which the laptop would answer with a reset. egpuctl must
never cause one. H4: where v4 sleeps, egpuctl waits as long, and never much longer than v4.

The scenarios run side by side, as most of their time is v4's sleeps and process starts.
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
from testlib import RUN, SEVERITY, SYSLOG, fail, finish, ok  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT,  # noqa: E402
                     SWITCH, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie)

egpuctl, v4 = sys.argv[1], sys.argv[2]
GROUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakesystem", "group.py")
WORKERS = min(10, os.cpu_count() or 1)

# ---- v4 itself: what it calls itself, and the texts the harness looks for in what it did

script = open(v4, encoding="utf-8").read()


def v4_text(pattern, lines=False):
    """The first group of PATTERN in v4's script"""
    match = re.search(pattern, script, re.M | (re.S if lines else 0))
    if match is None:
        sys.exit(f"check_harness.py: v4 has no {pattern!r}")
    return match.group(1)


V4_CMD = f"sudo bash {os.path.basename(v4)}"   # v4's CMD, for a copy run by its path
V4_USAGE = v4_text(r"^usage\(\) \{\n  cat <<EOF\n(.*?)\nEOF$", True).replace("$CMD", V4_CMD)
STILL_TRAINING = v4_text(r'wait_training \|\| warn "(Link was still training .*?)"$')
AWAKE_FAILED = v4_text(r'warn "(Could not disable runtime suspend on )\$dev"')
SETPCI_FAILED = re.compile(re.escape(v4_text(r'warn "(setpci -s )\$1 \$2 failed: \$out"'))
                           + r"(\S+) (\S+) failed: (.*)", re.S)
SMI_MISSING = v4_text(r'warn "(nvidia-smi not found; clocks untouched)"')
SETUP_STEP = "== " + v4_text(r'step "(Automatic setup)"')
AUTOMATICALLY = v4_text(r"^(   To have that happen automatically instead:  \$CMD install)$")
REMOVED_COPY = "== " + v4_text(r'step "(Removed )\$INSTALL_BIN"') + "/usr/local/sbin/egpu-linklock"
LOST_AFTER_LOAD = v4_text(r'check_alive \|\| die "(The GPU stopped answering .*?)"$')
SEVERAL = v4_text(r'(Choose one: sudo EGPU_GPU=<address> \.\.\.)"')


def as_egpuctl(text):
    """v4's TEXT as egpuctl words it (Feature parity: commands named inside messages, program
    name, journal tag): egpuctl's commands where v4 named its own, system --prepare for install
    and prepare, link --lock 4 for run 4 none (since step 18), and egpuctl's tag in the reset
    hints and in the search for the driver's messages"""
    return (text.replace(f"'{V4_CMD} install' (or 'prepare')", "'sudo egpuctl system --prepare'")
            .replace(f"{V4_CMD} install", "sudo egpuctl system --prepare")
            .replace(f"{V4_CMD} run 4 none", "sudo egpuctl link --lock 4")
            .replace(V4_CMD, "sudo egpuctl")
            .replace("|egpu-linklock'", "|egpuctl'")
            .replace("-t egpu-linklock   (how far this script got)",
                     "-t egpuctl   (how far egpuctl got)"))


def as_egpuctl_args(args, dry=False):
    """v4's command line ARGS as egpuctl takes it since step 18: run GEN none as link --lock GEN,
    prepare as system --prepare, uninstall and undo as system --restore, with DRY their plans,
    --plan; the options after them as they are. Any other as it is."""
    command, *rest = args or ("",)
    if command == "run":
        gen, clocks_, *rest = rest
        if clocks_ != "none":
            raise Inconsistent(f"egpuctl has no run {gen} {clocks_} since step 18")
        return ("link", *(("--plan", "lock") if dry else ("--lock",)), gen, *rest)
    if command in ("prepare", "uninstall", "undo"):
        word = "prepare" if command == "prepare" else "restore"
        return ("system", *(("--plan", word) if dry else ("--" + word,)), *rest)
    return tuple(args)


# The result codes (Interface): v4's stopping points, by its message as egpuctl words it
CODES = [
    (r"Please run with sudo\.", "not-root"),
    (r"Kernel lockdown is on", "lockdown"),
    (r"Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system "
     r"--prepare or system --restore is running", "busy"),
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
    (r"since the checks\.|no longer answers as an NVIDIA GPU|is no longer the port above",
     "gpu-changed"),
    (r"^Stopped by SIG", "interrupted"),
    (r"must be|doesn't take|is given twice|--gpu needs|^egpuctl \S+ needs|takes one action|"
     r"--plan needs", "bad-arguments"),
    (r"/etc/default/grub not found", "grub-file-missing"),
    (r"No GRUB_CMDLINE_LINUX_DEFAULT line", "no-grub-cmdline"),
    (r"Neither update-grub nor grub-mkconfig found", "no-grub-tool"),
    (r"Updating GRUB failed", "grub-update-failed"),
]


def code_of(text):
    for pattern, code in CODES:
        if re.search(pattern, text):
            return code
    return "(no code for this failure)"


# ---- egpuctl's own words, where it does what v4 didn't (texts.h)

DRY = " (dry run)"
DRY_DONE = "Dry run: nothing was changed."
CHECK_LOCK = ("Would then wait for the link to train and check that the GPU answers, at {} or "
              "below")
CHECK_DRIVER = ("Would then keep the path awake, restore the lock and turn ASPM off again where "
                "the driver changed them, and check that the GPU still answers")
KEEP_CLOCKS = "Would leave clocks and power at driver defaults"
RECORD_FILE = "/run/egpuctl/state.json"
WOULD_RECORD = f"Would record how the run ended in {RECORD_FILE}"
NO_RECORD = ("In this boot: no lock recorded ('sudo egpuctl link --lock 4' locks the link and "
             "loads the driver)")
APPLIES = "The lock still applies: the same GPU, and Link Control 2 still holds it"
NOT_LOCKED = "nvidia-smi not run: the link isn't locked, so waking the GPU could reset the laptop"
BUSY = ("Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system "
        "--prepare or system --restore is running. Try again once it has finished.")
GPU_GONE = (f"The GPU {GPU} went away or came back since the checks. Nothing more is written, "
            "and the driver was NOT loaded. Run it again once the box has settled.")
STOPPED_LOCK = ("Stopped by SIGINT, held until the lock was done: the link is locked, but the "
                "driver was NOT loaded.")
STOPPED_DRIVER = ("Stopped by SIGINT, held until the driver was checked: the link is locked and "
                  "the driver is loaded, but persistence mode and the clocks were not set.")
SETTLE_STOPPED = "udevadm did not finish within 15 s and was stopped"
KEPT_COPY = ("Kept /usr/local/sbin/egpu-linklock, which egpu-linklock installed: delete it by "
             "hand once you no longer need it")
SPEEDS = {1: "2.5GT/s (Gen1)", 2: "5GT/s (Gen2)", 3: "8GT/s (Gen3)", 4: "16GT/s (Gen4)",
          5: "32GT/s (Gen5)"}

# The deliberate changes, by their row under Feature parity
NAMES = "egpuctl's names"
R4 = "R4: the journal synced before the retrain"
RECORD = "the run lock and the lock record"
CHECKED = "the block's check with modprobe --show-depends"
SOFTDEP_ADDED = "prepare's softdep file"

# Since step 17: whether the block works, modprobe's dry run for each of v4's modules, where the
# block file has v4's line. The fake modprobe answers it as kmod would (kmod.py); this laptop has
# no softdep in the harness, so the block works. And the softdep file, which prepare writes.
BLOCK_CHECK = [("call", "modprobe", "--show-depends", module)
               for module in v4_text(r"^NV_MODULES=\(([^)]*)\)").split()]
WORKS = ("The block works: modprobe would load none of nvidia, nvidia_modeset, nvidia_drm and "
         "nvidia_uvm (modprobe --show-depends)")
NOT_BLOCKED = as_egpuctl(v4_text(r'modconf_active \|\| warn "(.*)"$').replace("$CMD", V4_CMD))
BLOCK_IN_PLACE = "Block for apps / nvidia-modprobe: in place ("
SOFTDEP = "etc/modprobe.d/egpuctl-softdep.conf"


def with_block_check(events, changes):
    """EVENTS, egpuctl's run worked out from v4's, with the block's check where run makes it:
    before the GPU's line in the checks, unless v4 warned that the block file isn't in place;
    or, with the driver loaded and both blocks in place, before v4's third explanation. CHANGES
    gets its name where it is."""
    at = index_of(events, lambda e: e[0] == "msg" and (
        re.match(r"GPU \S+ \(functions: ", e[3]) is not None
        or e[3].startswith("FAIL: The NVIDIA driver is already loaded")
        and "so the link can't be changed safely" in e[3]))
    if at is None or warning(NOT_BLOCKED) in events[:at]:
        return events
    changes.append(CHECKED)
    return events[:at] + BLOCK_CHECK + events[at:]

# ---- running v4 or egpuctl on a simulated laptop


def clocks():
    """Unix time and the time since boot, the two clocks of the lock record"""
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


@dataclasses.dataclass
class Run:
    """What one run did"""
    rc: int
    out: bytes
    err: bytes
    events: list       # the timeline: one tuple of strings per event
    times: list        # when each event happened, by the monotonic clock, as hardware.py saw it;
                       # None for a message
    before: dict       # every file of the fake system before the run
    files: dict        # and afterwards
    report: dict       # hardware.py's report: the inode numbers of the device folders
    took: float
    started: tuple     # clocks() as it started, and as it ended
    ended: tuple
    trouble: str       # what went wrong in the harness itself, or ""


def hexa(value, width):
    return f"{value:0{2 * width}x}"


def timeline(log):
    """The events in the test's journal, OUT of run.sh: messages and hardware.py's markers"""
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
                    events.append(("write", marker["write"], marker["reg"],
                                   hexa(marker["old"], width), hexa(marker["wrote"], width), now))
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


# What everything() leaves out: what the tests themselves keep in the fake system
SKIPPED = ("calls", "programs", "usr/bin", "v4bin", "run/mount", "hardware.json",
           "hardware.out.json", "hardware.err", "program.pid")


def everything(system):
    """Every file of the fake system, by its path from the root: ("file", mode, bytes),
    ("link", target) or ("other", mode)"""
    found = {}
    for folder, folders, files in os.walk(system.root):
        folders[:] = [name for name in sorted(folders)
                      if os.path.relpath(os.path.join(folder, name), system.root) not in SKIPPED]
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
    """Runs v4 (WHO "v4") or egpuctl with ARGS on SYSTEM, in a process group of its own, as a
    terminal runs it, with a clean environment and ENVIRONMENT, after PREFIX"""
    program = [v4] if who == "v4" else [egpuctl]
    if who == "v4":
        # Its programs, as installed in the fake system (add_v4_path()), and mktemp's folder
        variables = [f"PATH={system.path('/v4bin')}", "LC_ALL=C", *environment,
                     f"TMPDIR={system.path('/tmp')}"]
    else:
        variables = ["PATH=/usr/bin", "LC_ALL=C", *environment]
    command = [*prefix, "/usr/bin/python3", "-IBS", GROUP, system.path("/program.pid"),
               "/usr/bin/env", "-i", "--default-signal=INT,TERM,HUP,QUIT", *variables, *program,
               *args]
    fakesys.forget_calls(system.root)
    before = everything(system)
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        log = os.path.join(tmp, "journal.log")
        started, start = clocks(), time.monotonic()
        p = subprocess.run(["bash", RUN, system.root, log] + command, stdout=stdout,
                           stderr=subprocess.PIPE, cwd=tmp)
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
    return Run(p.returncode, p.stdout or b"", p.stderr, events, times, before, everything(system),
               report, took, started, ended, trouble)


# ---- what a run printed, from what it logged: the same rules for v4 (its log, step, warn and
# die) and egpuctl (output.c)

def messages(events):
    return [e for e in events if e[0] == "msg"]


def text_of(event):
    """A message's text, without the journal's WARN: or FAIL:"""
    _, _, severity, text = event
    prefix = {"warning": "WARN: ", "err": "FAIL: "}.get(severity, "")
    return text[len(prefix):] if text.startswith(prefix) else text


def terminal(events):
    """What the messages among EVENTS print on the terminal: (stdout, stderr)"""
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
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def json_lines(events, total, result):
    """What egpuctl prints with --json for EVENTS, then RESULT, (ok, code, text): one JSON line
    each, up to the result line, the last"""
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
            break   # the failure: the result line
    ok_, code, text = result
    lines.append(json_line("result", ok=ok_, code=code, text=text))
    return "".join(lines).encode()


def msg(severity, text):
    prefix = {"warning": "WARN: ", "err": "FAIL: "}.get(severity, "")
    return ("msg", "egpuctl", severity, prefix + text)


def info(text):
    return msg("notice", text)


def warning(text):
    return msg("warning", text)


def failure(text):
    return msg("err", text)


SYNC = [("call", "journalctl", "--sync"), ("call", "sync")]


def render(event):
    """One event, as the differences show it"""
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
    """What egpuctl must do: exit with RC, with EVENTS; on the terminal ERR_FIRST before its
    messages on stderr, and CLOSING after them on stdout, the text v4 printed after its messages;
    with --json the result line RESULT, (ok, code, text), with TOTAL numbered steps. FILES:
    every file of the fake system afterwards, or None if not worked out, and RECORD the lock
    record's members, if it writes one. CHANGES: the deliberate changes from v4 it shows."""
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
    """What v4 printed isn't what its timeline says: the harness lost something"""


# What bash prints on stderr itself, a redirection that failed say: "v4: line N: why"
SHELL_ERROR = re.compile(rb"^" + re.escape(v4.encode()) + rb": line \d+: .*\n", re.M)


def v4_said(run, err_too=True, shell_errors=False):
    """v4's closing text: what it printed on stdout after its messages, in egpuctl's words. v4's
    stdout must be its messages, then that; with ERR_TOO, its stderr its messages only, and with
    SHELL_ERRORS bash's own errors between them, at least one."""
    out, err = terminal(run.events)
    if not run.out.startswith(out):
        raise Inconsistent("v4's stdout isn't its messages: " + "\n".join(differences(
            "stdout", out.decode().splitlines(), run.out.decode(errors="replace").splitlines())))
    v4_err = SHELL_ERROR.sub(b"", run.err) if shell_errors else run.err
    if shell_errors and v4_err == run.err:
        raise Inconsistent("v4's stderr has no error of bash's own")
    if err_too and v4_err != err:
        raise Inconsistent("v4's stderr isn't its messages: " + "\n".join(differences(
            "stderr", err.decode().splitlines(), run.err.decode(errors="replace").splitlines())))
    rest = run.out[len(out):].decode()
    return as_egpuctl(rest.removeprefix("\n").removesuffix("\n"))


def result_of(events, done_text):
    """The result line of a run with EVENTS: its failure, or DONE_TEXT"""
    for event in messages(events):
        if event[2] == "err":
            return False, code_of(text_of(event)), text_of(event)
    return True, "done", done_text


def expect_from(run, closing=None, err_too=True, shell_errors=False):
    """What egpuctl must do where v4 did RUN, before what is particular to a command: v4's events
    in egpuctl's words, without the setpci v4 runs and egpuctl doesn't; v4's files but its
    TMPDIR's"""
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
    for i in range(start, len(events)):
        if wanted(events[i]):
            return i
    return None


def is_step(event, number):
    return event[0] == "msg" and re.match(rf"== {number}/5 ", event[3]) is not None


def is_write(event, device, register, bits=0):
    return (event[0] == "write" and event[1] == device and event[2] == register
            and (not bits or int(event[4], 16) & bits != 0))


def lock_files(files):
    """The run lock egpuctl leaves in /run: its folder, root's and readable by all, and the
    empty lock file, root's alone"""
    files["run/egpuctl"] = ("other", stat.S_IFDIR | 0o755)
    files["run/egpuctl/lock"] = ("file", stat.S_IFREG | 0o600, b"")


def expect_run(run, gen=4, clocks_="none", port=PORT, gpu=GPU, edit=None, changes=(),
               files=True, shell_errors=False):
    """What egpuctl link --lock must do where v4's run did RUN: the always-on changes, then EDIT, a
    function of the events that gives what they must be with CHANGES. Without FILES, the files
    the run leaves aren't worked out, but for the lock record. SHELL_ERRORS: v4's stderr has
    bash's own errors, which egpuctl doesn't repeat."""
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
    preflight = any(e[0] == "msg" and re.search(r"Please run with sudo|Kernel lockdown", e[3])
                    for e in events)
    if not files:
        want.files = None
    elif not preflight:
        lock_files(want.files)
    if not preflight:
        want.changes.append(RECORD)
    if index_of(events, lambda e: is_step(e, 1)) is not None:
        ok_, code, text = want.result
        record = dict(v=1, version="1.0.0-dev", gpu=gpu, port=port, gen=gen, clocks=clocks_,
                      ok=ok_, code=code, text=text)
        written = {}
        for event in events:
            if event[0] == "write" and event[2] == "CAP_EXP+30.w" and event[5] != "refused":
                written[event[1]] = int(event[4], 16)
        if port in written and gpu in written:
            record.update(port_lnkctl2=written[port], gpu_lnkctl2=written[gpu])
        want.record = record
    return want


def shown(text):
    """A value as egpuctl shows what it read: control codes as ?, cut after 40 characters"""
    text = "".join(c if " " <= c <= "~" else "?" for c in text)
    return text if len(text) <= 40 else text[:40] + "..."


def dry_run(run, system, gen=4, port=PORT):
    """What egpuctl link --plan lock must show where v4's run did RUN: its checks as v4 made them,
    then for each of v4's five steps the writes v4 made and the programs it ran, as a plan; what
    v4 checked after the writes, said in words. A dry run changes nothing and runs no program but
    udevadm settle, and the journal's sync after a failure."""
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
            events.append(info(f"Would write {device} power/control=on: {shown(old)} -> on"
                               + (" (no change)" if old == "on" else "")))
        elif kind == "setpci":
            operation = event[2]
        elif kind == "write" and step in (2, 3) and operation is not None:
            _, device, _, old, wrote, _ = event
            events.append(info(f"Would write {device} {operation}: {old} -> {wrote}"
                               + (" (no change)" if old == wrote else "")))
            if step == 3 and device == port and operation == "CAP_EXP+10.w=0020:0020":
                events.append(info(CHECK_LOCK.format(SPEEDS[gen])))
            operation = None
        elif kind == "call" and not step:
            events.append(event)
        elif kind == "call" and step == 4 and event[1] in ("modprobe", "udevadm"):
            events.append(info("Would run " + " ".join(event[1:])))
        elif kind == "call" and step == 5 and event[1:] == ("nvidia-smi", "-pm", "1"):
            events.append(info("Would run nvidia-smi -pm 1"))
        elif kind == "call" and event[1:] in (("journalctl", "--sync"), ("sync",)) \
                and messages(events) and messages(events)[-1][2] == "err":
            events.append(event)   # the sync after the failure
    failed = any(e[0] == "msg" and e[2] == "err" for e in events)
    if not failed and step == 5:
        if info("Would run nvidia-smi -pm 1") in events:
            events.append(info(KEEP_CLOCKS))
        events.append(info(WOULD_RECORD))
    changes = [NAMES, "the dry run, which plans what v4 did"]
    events = with_block_check(events, changes)
    return Expected(1 if failed else 0, events, "" if failed else "== " + DRY_DONE,
                    result_of(events, DRY_DONE), dict(run.before), None, changes)


# ---- comparing

def file_state(state):
    if state is None:
        return "nothing"
    if state[0] == "file":
        return f"a file, {stat.S_IMODE(state[1]):o}, {state[2]!r:.200}"
    if state[0] == "link":
        return f"a link to {state[1]}"
    return f"{state[0]}, {stat.S_IMODE(state[1]):o}"


def record_problems(want, got, run):
    """How the lock record GOT, its file's state, differs from what WANT's members say, with the
    inode the simulator gave the GPU's folder at the start, and its times within the run"""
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
    expected = dict(v=want["v"], version=want["version"], time=members.get("time"),
                    uptime=members.get("uptime"), gpu=want["gpu"], inode=inode)
    expected.update((k, v) for k, v in want.items() if k not in expected)
    if json.dumps(members) != json.dumps(expected):
        problems.append(f"lock record: got  {members}")
        problems.append(f"lock record: want {expected}")
    for name, clock in (("time", 0), ("uptime", 1)):
        value = members.get(name)
        if not isinstance(value, int) or not (int(run.started[clock]) <= value
                                              <= int(run.ended[clock]) + 1):
            problems.append(f"lock record: {name} {value} isn't within the run")
    return problems


def differences(label, want_lines, got_lines):
    return list(difflib.unified_diff(want_lines, got_lines, f"{label}: want", f"{label}: got",
                                     lineterm="", n=3))


def compare(want, got, json_mode=False):
    """The ways GOT, egpuctl's run, differs from WANT"""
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
            problems += differences(name, w.decode(errors="replace").splitlines(),
                                    g.decode(errors="replace").splitlines())
    if got.events != want.events:
        problems += differences("timeline", [render(e) for e in want.events],
                                [render(e) for e in got.events])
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
                problems.append(f"{path}: got {file_state(files.get(path))}, want "
                                f"{file_state(wanted.get(path))}")
    hazards = [e for e in got.events if e[0] == "hazard"]
    if hazards:
        problems.append(f"egpuctl caused a hazard: {hazards[0][1]}")
    return problems


def gap_after(run, wanted):
    """The time from the first event WANTED matches to the next one of the program's with a
    time, past what the hardware did at once"""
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
    """The fake modprobe: every module loads, as its folder appears in /sys/module, but those in
    FAILS, which print OUTPUT on stderr instead; each call exits with EXITS. As nvidia loads, it
    tells the simulator, which then plays the driver's part as the scenario says."""
    fails: tuple = ()
    output: str = ""
    exits: int = 0

    def fake(self):
        text = "[[ $1 == --ignore-install ]] || exit 1\n"
        if self.fails:
            text += (f"case $2 in {'|'.join(self.fails)}) printf '%s' {shlex.quote(self.output)}"
                     f" >&2; exit {self.exits} ;; esac\n")
        return (text + 'if [[ $2 == nvidia && -e $hub ]]; then printf "driver\\0nvidia" > "$hub";'
                " fi\n"
                'mkdir -m 755 "/sys/module/$2"\n'
                f"exit {self.exits}\n")


SMI_HEADER = ("pcie.link.gen.current, pcie.link.width.current, pstate, "
              "clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]")
SMI_VALUES = "4, 4, P8, 210 MHz, 405 MHz, 9.87 W"


@dataclasses.dataclass
class Smi:
    """The fake nvidia-smi: each setting exits with its code, each query prints its answer"""
    pm: int = 0
    lgc: int = 0
    pl: int = 0
    lmc: int = 0
    min_power: str = "62.50\n"
    max_graphics: str = "3090\n"
    max_memory: str = "14001\n"
    status: str = f"{SMI_HEADER}\n{SMI_VALUES}\n"

    def fake(self):
        answers = (("power.min_limit", self.min_power), ("clocks.max.graphics", self.max_graphics),
                   ("clocks.max.memory", self.max_memory), ("pcie.*", self.status))
        return ("case $1 in\n"
                + "".join(f"    -{name}) exit {code} ;;\n" for name, code in
                          (("pm", self.pm), ("lgc", self.lgc), ("pl", self.pl), ("lmc", self.lmc)))
                + "".join(f"    --query-gpu={query}) printf '%s' {shlex.quote(text)} ;;\n"
                          for query, text in answers)
                + "esac\n")


class System(fakesys.FakeSystem):
    def config_bytes(self, address):
        with open(self.config_path(address), "rb") as f:
            return f.read()


def laptop(*changes, hardware=None, modprobe=Modprobe(), smi=Smi(), base=fakesys.laptop,
           **options):
    """A build: this laptop (BASE, fakesys.laptop() with OPTIONS), then CHANGES, each a function
    of the system; its hardware simulated as HARDWARE says (hardware.py), with the fake modprobe
    and nvidia-smi as MODPROBE and SMI say, SMI None for not installed"""
    def build(system):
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
    """A change: the device registers in FIELDS_BY_ADDRESS, {address: {field: value}}"""
    def change(system):
        for address, fields in fields_by_address.items():
            system.set_pcie(address, **fields)
    return change


def without(program):
    return lambda system: system.add_program(program, installed=False)


# A GPU in a slot below a root port, as in a desktop: no switch above it
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"


def desktop(system):
    system.load_module("thunderbolt", clx=False)
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport",
                      pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True,
                                **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA,
                      pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel",
                      pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


# ---- scenarios

class Scenario:
    """One scenario: its runs, and the checks of egpuctl's runs against what v4's say"""

    def __init__(self, name):
        self.name, self.lines = name, []
        self.folder = tempfile.mkdtemp(prefix="egpuctl-")

    def system(self, build):
        system = System(os.path.join(tempfile.mkdtemp(dir=self.folder), "root"))
        build(system)
        return system

    def launch(self, system, who, *args, **options):
        run = launch(system, who, args, **options)
        if who == "v4" and run.trouble:
            raise Inconsistent("v4's run: " + run.trouble.strip())
        return run

    def v4(self, build, *args, **options):
        return self.launch(self.system(build), "v4", *args, **options)

    def egpuctl(self, build, *args, **options):
        return self.launch(self.system(build), "egpuctl", *args, **options)

    def good(self, what):
        self.lines.append(("ok", what, ""))

    def bad(self, what, detail):
        self.lines.append(("FAIL", what, detail))

    def check(self, label, want, got, json_mode=False):
        """egpuctl's run GOT is what WANT says"""
        problems = compare(want, got, json_mode)
        if problems:
            self.bad(label, "\n".join(problems[:80]))
            return
        shown_changes = [change for change in want.changes if change != NAMES]
        self.good(f"{label}: as v4" + (f", but for {'; '.join(shown_changes)}"
                                       if shown_changes else ""))

    def expect(self, what, condition, detail=""):
        if condition:
            self.good(what)
        else:
            self.bad(what, detail)

    def waits(self, v4_run, run, points):
        """H4: after each of POINTS, (what, a predicate for an event, the time v4's sleeps take
        there), egpuctl waits at least that long, and v4 too, but egpuctl not much longer"""
        for what, wanted, least in points:
            mine, theirs = gap_after(run, wanted), gap_after(v4_run, wanted)
            if mine is None or theirs is None:
                self.bad(f"H4: the wait after {what}", f"egpuctl {mine}, v4 {theirs}")
                continue
            self.expect(f"H4: after {what}, egpuctl waits {mine:.2f} s, v4 {theirs:.2f} s, "
                        f"both at least {least} s", least <= mine <= theirs + 0.3
                        and theirs >= least)


scenarios = []


def scenario(name, slow=False):
    def register(function):
        scenarios.append((name, function, slow))
        return function
    return register


def run_modes(s, build, args, modes=("terminal",), gen=4, clocks_="none", label="", edit=None,
              changes=(), files=True, v4_options=None, egpuctl_args=None, reference_build=None,
              port=PORT, gpu=GPU, prefix=(), shell_errors=False):
    """v4's run with ARGS on a system BUILD makes (REFERENCE_BUILD, if given), then egpuctl's
    with EGPUCTL_ARGS (or ARGS), in egpuctl's words (as_egpuctl_args()), in each of MODES, each
    on a fresh system: "terminal", "json" and "plan" (link --plan lock). What egpuctl's must be
    is v4's run with the always-on changes, then EDIT and CHANGES (expect_run()). Gives v4's run
    and egpuctl's, by mode."""
    reference = s.v4(reference_build or build, *args, prefix=prefix, **(v4_options or {}))
    want = expect_run(reference, gen, clocks_, port, gpu, edit, changes, files, shell_errors)
    runs = {}
    for mode in modes:
        command = as_egpuctl_args(egpuctl_args or args, dry=mode == "plan")
        flags = ["--json"] if mode == "json" else []
        got = runs[mode] = s.egpuctl(build, *command, *flags, prefix=prefix)
        name = ", ".join(part for part in (label, {"terminal": "on the terminal", "json": "--json",
                                                   "plan": "--plan lock"}[mode]) if part)
        if mode == "plan":
            s.check(name, dry_run(reference, s.system(build), gen, port), got)
        else:
            s.check(name, want, got, json_mode=mode == "json")
    return reference, runs


RUN_4_NONE = ("run", "4", "none")
LOCK_4 = as_egpuctl_args(RUN_4_NONE)   # link --lock 4
RETRAIN = ("the retrain", lambda e: is_write(e, PORT, "CAP_EXP+10.w", 0x0020))
GPU_LOCK = lambda e: is_write(e, GPU, "CAP_EXP+30.w")   # noqa: E731
SIGINT = ("hw", "SIGINT to the program, as Ctrl+C sends it")


def hazards(run):
    return [e for e in run.events if e[0] == "hazard"]


def cut_at(wanted, *more):
    """An edit: the events up to the first that WANTED matches, without it, then MORE"""
    def edit(events):
        at = index_of(events, wanted)
        return (events if at is None else events[:at]) + list(more)
    return edit


# -- v4's runs on this laptop

@scenario("this laptop, link --lock 4 (v4's run 4 none): as v4, and the plan is exactly v4's "
          "writes")
def _(s):
    reference, runs = run_modes(s, laptop(), RUN_4_NONE, modes=("terminal", "json", "plan"))
    s.expect("v4 locks the link and loads the driver, and the simulator sees no hazard",
             reference.rc == 0 and not hazards(reference), f"exit {reference.rc}")
    s.waits(reference, runs["terminal"], (
        (*RETRAIN, 0.4),
        ("udev's settle once the driver is loaded",
         lambda e: e == ("call", "udevadm", "settle", "--timeout=30"), 2.0)))
    s.expect(f"H4: egpuctl's whole run, {runs['terminal'].took:.1f} s, takes no longer than "
             f"v4's, {reference.took:.1f} s", runs["terminal"].took <= reference.took + 0.3)


@scenario("link --lock 3 (v4's run 3 none): GEN 3, which the link trains at")
def _(s):
    run_modes(s, laptop(), ("run", "3", "none"), ("terminal", "plan"), gen=3)


@scenario("ASPM on everywhere: v4's writes turn it off, link by link")
def _(s):
    aspm = {PORT: dict(aspm=2), GPU: dict(aspm=3), GPU_AUDIO: dict(aspm=2), SWITCH: dict(aspm=1),
            ROOT_PORT: dict(aspm=2)}
    run_modes(s, laptop(registers(**aspm)), RUN_4_NONE, ("terminal", "plan"))


def odd_power(system):
    """power/control on, missing, odd and a folder; power states but D0, and none"""
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")
    system.set_folder(f"/sys/{system.devices[ROOT_PORT]}/power/control")
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, None)


@scenario("power/control on, missing, odd and a folder, power states but D0: v4's warnings")
def _(s):
    run_modes(s, laptop(odd_power), RUN_4_NONE, ("terminal", "plan"), shell_errors=True,
              changes=["power/control: v4's warning, without bash's own error before it"])


@scenario("neither nvidia-smi nor udevadm installed: v4's warning, and no settle")
def _(s):
    run_modes(s, laptop(without("udevadm"), smi=None), RUN_4_NONE, ("terminal", "plan"))


def second_gpu(system):
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA,
                      pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


@scenario("two GPUs: v4 stops; --gpu picks one, as v4's EGPU_GPU did")
def _(s):
    def naming(events):
        return [msg(e[2], text_of(e).replace(SEVERAL, "Choose one: sudo egpuctl ... --gpu "
                                                      "<address>")) if e[0] == "msg" else e
                for e in events]
    run_modes(s, laptop(second_gpu), RUN_4_NONE, ("terminal", "json"), label="no choice",
              edit=naming, changes=["--gpu, where v4 had EGPU_GPU"])
    run_modes(s, laptop(second_gpu), RUN_4_NONE, ("terminal", "plan"), label="--gpu",
              v4_options=dict(environment=[f"EGPU_GPU={GPU}"]),
              egpuctl_args=(*RUN_4_NONE, "--gpu", GPU), changes=["--gpu, where v4 had EGPU_GPU"])


@scenario("a root port above the GPU: v4's failure; --force goes on, as v4's EGPU_FORCE did")
def _(s):
    build = laptop(base=desktop, hardware=dict(gpu=DESKTOP_GPU, port=ROOT_PORT, box=None))
    run_modes(s, build, RUN_4_NONE, label="no --force", gpu=DESKTOP_GPU, port=ROOT_PORT)
    run_modes(s, build, RUN_4_NONE, ("terminal", "plan"), label="--force", gpu=DESKTOP_GPU,
              port=ROOT_PORT, v4_options=dict(environment=["EGPU_FORCE=1"]),
              egpuctl_args=(*RUN_4_NONE, "--force"), changes=["--force, where v4 had EGPU_FORCE"])


# -- the hardware's part

@scenario("GEN 3, but the hardware ignores the lock: the link stays at Gen4, v4's failure")
def _(s):
    run_modes(s, laptop(hardware=dict(retrain="ignores")), ("run", "3", "none"),
              ("terminal", "json"), gen=3)


@scenario("the link trains below GEN: v4's warning, and on")
def _(s):
    run_modes(s, laptop(hardware=dict(train_at=3)), RUN_4_NONE)


@scenario("the GPU dies at the retrain: v4's failure, and the driver isn't loaded")
def _(s):
    run_modes(s, laptop(hardware=dict(retrain="dies")), RUN_4_NONE, ("terminal", "json"))


@scenario("the link keeps training: v4's two warnings, after its waits", slow=True)
def _(s):
    reference, runs = run_modes(s, laptop(registers(**{PORT: dict(training=True)})), RUN_4_NONE)
    s.waits(reference, runs["terminal"], (("the lock's writes", GPU_LOCK, 4.0), (*RETRAIN, 4.4)))


@scenario("a retrain that takes 0.25 s: v4's polls, every 0.1 s")
def _(s):
    reference, runs = run_modes(s, laptop(hardware=dict(training_ms=250)), RUN_4_NONE)
    s.waits(reference, runs["terminal"], ((*RETRAIN, 0.6),))


# -- the driver's part

@scenario("the driver undoes the lock and turns ASPM on: v4's warnings, both restored")
def _(s):
    driver = dict(writes=[[PORT, "CAP_EXP+30.w", 0x0044], [GPU, "CAP_EXP+30.w", 0x0005],
                          [GPU, "CAP_EXP+10.w", 0x0042]])
    run_modes(s, laptop(hardware=dict(driver=driver)), RUN_4_NONE)


@scenario("the driver retrains the link at Gen5: v4's warning, and on")
def _(s):
    run_modes(s, laptop(hardware=dict(driver=dict(speed=5))), RUN_4_NONE)


@scenario("the link goes down as the driver loads: v4's failure, given before step 4's writes")
def _(s):
    settled = ("call", "udevadm", "settle", "--timeout=30")

    def edit(events):
        at = events.index(settled)
        return events[:at + 1] + [failure(LOST_AFTER_LOAD), *SYNC]
    run_modes(s, laptop(hardware=dict(driver=dict(down=True))), RUN_4_NONE, edit=edit,
              files=False, changes=["H1: the target checked again once the driver is loaded"])


@scenario("nvidia doesn't load: modprobe's message, then v4's failure")
def _(s):
    output = "modprobe: ERROR: could not insert 'nvidia': No such device\n"
    run_modes(s, laptop(modprobe=Modprobe(("nvidia",), output, 1)), RUN_4_NONE,
              ("terminal", "json"))


@scenario("nvidia_uvm doesn't load: modprobe's lines as one warning, v4's after it, and on")
def _(s):
    output = ("modprobe: FATAL: Module nvidia_uvm not found in directory "
              "/lib/modules/7.2.9-1-MANJARO\nmodprobe: a second line\n")
    run_modes(s, laptop(modprobe=Modprobe(("nvidia_uvm",), output, 1)), RUN_4_NONE)


@scenario("modprobe fails, but the modules are there: loaded, as v4 judges it")
def _(s):
    run_modes(s, laptop(modprobe=Modprobe(exits=1)), RUN_4_NONE)


# -- v4's checks before anything is written

@scenario("the driver loaded already: v4's three explanations, and when it loaded")
def _(s):
    for label, change in (
            ("both blocks in place", lambda system: None),
            ("no block file", lambda system: system.set_block_file(None)),
            ("no boot blacklist",
             lambda system: system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")),
            ("the kernel log doesn't say when",
             lambda system: system.set_kernel_log(fakesys.kernel_log(*fakesys.BOOT_LOG)))):
        modes = ("terminal", "json") if label == "both blocks in place" else ("terminal",)
        run_modes(s, laptop(change, driver=True), RUN_4_NONE, modes, label=label)


@scenario("no box, a GPU bound to vfio-pci, the port all ones, GEN above the port: v4's failures")
def _(s):
    for label, build in (
            ("no box", laptop(box=False)),
            ("bound to vfio-pci", laptop(lambda system: system.bind(GPU, "vfio-pci"))),
            ("the port all ones",
             laptop(lambda system: system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE))),
            ("a port of Gen3", laptop(registers(**{PORT: dict(max_speed=3, speed=3)})))):
        run_modes(s, build, RUN_4_NONE, ("terminal", "json", "plan"), label=label)


@scenario("USB4 low-power states on, and no block file: v4's warnings")
def _(s):
    run_modes(s, laptop(lambda system: system.set_block_file(None), clx=True), RUN_4_NONE,
              ("terminal", "plan"))


@scenario("not root, and kernel lockdown: v4's preflight, before anything")
def _(s):
    run_modes(s, laptop(), RUN_4_NONE, ("terminal", "json"), label="not root",
              prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
    run_modes(s, laptop(lambda system: system.set_lockdown("integrity")), RUN_4_NONE,
              ("terminal", "json"), label="lockdown")


L1SS = {GPU: 0x4000000f, GPU_AUDIO: 0x5, PORT: 0x0, ROOT_PORT: 0x3}


def l1ss_words(value):
    return "L1 substates off" if value & 0xf == 0 else f"L1 substates ON (0x{value & 0xf:x})"


def l1ss_control(events):
    """An edit: v4's L1 PM Substates as egpuctl does them, through Control 1, ECAP_L1PM+08.l,
    where v4 read and wrote the Capabilities register, +04.l, read-only: its words for what
    Control 1 holds, and the writes that turn its enable bits off"""
    control, edited = dict(L1SS), []
    for event in events:
        if event[0] == "write" and event[2] == "ECAP_L1PM+04.l":
            device, old = event[1], control[event[1]]
            control[device] = old & ~0xf
            edited.append(("write", device, "ECAP_L1PM+08.l", hexa(old, 4),
                           hexa(control[device], 4), hexa(control[device], 4)))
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


@scenario("L1 PM Substates: v4 wrote the read-only Capabilities register; egpuctl turns their "
          "enable bits off")
def _(s):
    reference, _ = run_modes(s, laptop(registers(**{d: dict(l1ss=v) for d, v in L1SS.items()})),
                             RUN_4_NONE, edit=l1ss_control, files=False,
                             changes=["L1 PM Substates through Control 1, not Capabilities"])
    s.expect("v4's writes to the Capabilities register change nothing",
             all(e[4] != e[5] for e in reference.events
                 if e[0] == "write" and e[2] == "ECAP_L1PM+04.l"))


@scenario("a GPU function that doesn't answer: v4's setpci fails there; egpuctl doesn't write it")
def _(s):
    def edit(events):
        edited = []
        for event in events:
            failed = event[0] == "msg" and SETPCI_FAILED.fullmatch(text_of(event))
            edited.append(warning(f"Cannot write {failed.group(1)} {failed.group(2)}: it doesn't "
                                  "answer") if failed else event)
        return edited
    silent = laptop(lambda system: system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE))
    run_modes(s, silent, RUN_4_NONE, ("terminal", "plan"), edit=edit,
              changes=["H3: a register that doesn't answer isn't written"])


def read_terminal(fd, chunks):
    """Reads FD, a terminal's other side, until nobody has this side open any more"""
    while True:
        try:
            data = os.read(fd, 4096)
        except OSError:   # EIO: every process has closed it
            return
        if not data:
            return
        chunks.append(data)


def on_terminal(s, build, who, args):
    """A run with stdout a terminal (a pty), its bytes as written"""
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
    reference = on_terminal(s, laptop(), "v4", RUN_4_NONE)
    want = expect_run(reference)
    s.expect("v4 has a closing text on a terminal", want.closing.startswith("== Ready."),
             want.closing)
    s.check("on a terminal", want, on_terminal(s, laptop(), "egpuctl", LOCK_4))


# -- egpuctl's new parts: v4 is the reference for what they keep

@scenario("Ctrl+C during the lock: v4 ends halfway; egpuctl holds it until the lock is done")
def _(s):
    hold = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="signal", signal="INT")])
    interrupted = s.v4(laptop(hardware=hold), *RUN_4_NONE)
    s.expect("v4 ends at SIGINT, with the lock written but the link not retrained",
             interrupted.rc == 130 and interrupted.events[-1] == SIGINT
             and index_of(interrupted.events, RETRAIN[1]) is None,
             f"exit {interrupted.rc}, last {interrupted.events[-1:]}")

    def edit(events):
        at = index_of(events, GPU_LOCK) + 1
        events = events[:at] + [SIGINT] + events[at:]
        return cut_at(lambda e: is_step(e, 4), failure(STOPPED_LOCK), *SYNC)(events)
    run_modes(s, laptop(hardware=hold), RUN_4_NONE, ("terminal", "json"), edit=edit,
              files=False, reference_build=laptop(),
              changes=["R3: Ctrl+C held from the lock's first write to the end of step 3"])


@scenario("Ctrl+C while the driver loads: v4 ends then; egpuctl holds it to the end of step 4")
def _(s):
    hold = dict(events=[dict(on=dict(driver=["nvidia"]), do="signal", signal="INT")])
    interrupted = s.v4(laptop(hardware=hold), *RUN_4_NONE)
    s.expect("v4 ends at SIGINT, as the driver loads", interrupted.rc == 130
             and interrupted.events[-1] == SIGINT, f"exit {interrupted.rc}")
    loading = ("call", "modprobe", "--ignore-install", "nvidia",
               "NVreg_DynamicPowerManagement=0x00")

    def edit(events):
        at = events.index(loading) + 1
        events = events[:at] + [SIGINT] + events[at:]
        return cut_at(lambda e: is_step(e, 5), failure(STOPPED_DRIVER), *SYNC)(events)
    run_modes(s, laptop(hardware=hold), RUN_4_NONE, edit=edit, files=False,
              reference_build=laptop(),
              changes=["R3: Ctrl+C held while the driver loads, to the end of step 4"])


@scenario("the box drops and comes back during the lock: v4 loads the driver on an unlocked "
          "link; egpuctl stops before the retrain")
def _(s):
    replug = dict(events=[dict(on=dict(write=[GPU, "CAP_EXP+30.w"]), do="replug")])
    reference, _ = run_modes(s, laptop(hardware=replug), RUN_4_NONE, ("terminal", "json"),
                             edit=cut_at(RETRAIN[1], failure(GPU_GONE), *SYNC), files=False,
                             changes=["H1: the target checked again before the retrain"])
    s.expect("v4 goes on, and the simulator sees it load the driver on the unlocked link",
             bool(hazards(reference)), "no hazard")


@scenario("the kernel refuses the port's writes: v4 never notices and loads the driver; egpuctl "
          "stops at the lock")
def _(s):
    def edit(events):
        aspm = index_of(events, lambda e: is_write(e, PORT, "CAP_EXP+10.w")) + 1
        events = events[:aspm] + [warning(f"Cannot write {PORT} CAP_EXP+10.w=0000:0003: the "
                                          "write failed")] + events[aspm:]
        lock = index_of(events, lambda e: is_write(e, PORT, "CAP_EXP+30.w")) + 1
        return events[:lock] + [
            warning(f"Cannot write {PORT} CAP_EXP+30.w=0024:002f: the write failed"),
            failure(f"Could not write Link Control 2 on {PORT}"), *SYNC]
    reference, _ = run_modes(s, laptop(hardware=dict(refuse=[PORT])), RUN_4_NONE,
                             ("terminal", "json"), edit=edit, files=False,
                             changes=["a write the kernel refuses stops the lock"])
    s.expect("v4 says it is done, and the simulator sees it load the driver on the unlocked link",
             reference.rc == 0 and bool(hazards(reference)), f"exit {reference.rc}")


@scenario("udevadm settle hangs: v4 waits for it; egpuctl stops it at its limit and goes on",
          slow=True)
def _(s):
    hang = laptop(lambda system: system.add_program(
        "udevadm", "[[ $2 == --timeout=10 ]] && exec sleep 20\n"))
    settle = ("call", "udevadm", "settle", "--timeout=10")

    def edit(events):
        at = events.index(settle) + 1
        return events[:at] + [warning(SETTLE_STOPPED)] + events[at:]
    reference, runs = run_modes(s, hang, RUN_4_NONE, edit=edit,
                                changes=["R1: a time limit for every program"])
    mine, theirs = gap_after(runs["terminal"], lambda e: e == settle), gap_after(
        reference, lambda e: e == settle)
    s.expect(f"R1: v4 waits for it, {theirs or 0:.1f} s; egpuctl stops it after 15 s, "
             f"{mine or 0:.1f} s", mine is not None and theirs is not None
             and 15 <= mine < 17 and theirs >= 20)


@scenario("another egpuctl holds the run lock: egpuctl stops before anything; v4 has no lock")
def _(s):
    reference = s.v4(laptop(), *RUN_4_NONE)
    s.expect("v4 runs regardless", reference.rc == 0, f"exit {reference.rc}")
    system = s.system(laptop())
    with system.hold_run_lock():
        got = s.launch(system, "egpuctl", *LOCK_4)
    want = Expected(1, [failure(BUSY), *SYNC], result=(False, "busy", BUSY),
                    files=dict(got.before), changes=[NAMES, "H7: the run lock"])
    s.check("on the terminal", want, got)


# -- status

def expect_status(run, lock_lines, smi="none"):
    """What egpuctl status must show where v4's did RUN: the lock record, LOCK_LINES, where v4
    showed its automatic setup; nvidia-smi's lines as messages where v4 let it print (SMI
    "lines"), or a warning instead where the link isn't locked (SMI "skipped")"""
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
    for label, build in (
            ("ready to lock", laptop()),
            ("no box", laptop(box=False)),
            ("supergfxd enabled",
             laptop(lambda system: system.set_services(enabled=("supergfxd.service",)))),
            ("the GPU doesn't answer",
             laptop(lambda system: system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)))):
        reference = s.v4(build, "status")
        s.check(label, expect_status(reference, [info(NO_RECORD)]), s.egpuctl(build, "status"))


@scenario("status after each one's run: the lock that applies, and nvidia-smi's numbers")
def _(s):
    mine, theirs = s.system(laptop()), s.system(laptop())
    s.launch(theirs, "v4", *RUN_4_NONE)
    s.launch(mine, "egpuctl", *LOCK_4)
    reference = s.launch(theirs, "v4", "status")
    with open(mine.path(RECORD_FILE), encoding="ascii") as f:
        uptime = json.load(f)["uptime"]
    lines = [info(f"In this boot: Setup finished: Gen4 lock, clocks=none ({uptime} s after boot)"),
             info(APPLIES)]
    want = expect_status(reference, lines, smi="lines")
    want.files = None   # v4's system has no run lock and no record; status changes nothing
    got = s.launch(mine, "egpuctl", "status")
    s.check("on the terminal", want, got)
    s.expect("status changes no file", got.files == got.before)


@scenario("status, the driver loaded and the link not locked: v4 runs nvidia-smi, egpuctl doesn't")
def _(s):
    build = laptop(driver=True)
    reference = s.v4(build, "status")
    s.check("on the terminal", expect_status(reference, [info(NO_RECORD)], smi="skipped"),
            s.egpuctl(build, "status"))


# -- system --prepare and --restore, v4's prepare and undo

def expect_blocks(run, command):
    """What egpuctl system --prepare or --restore must do where v4's prepare or undo (COMMAND)
    did RUN: update-grub's lines as messages once it has finished, after one that says it runs;
    for prepare, v4's closing text without its last line, which pointed to install; for undo,
    v4's copy kept, and said so"""
    want = expect_from(run, err_too=False)
    events = want.events
    own_err = terminal(run.events)[1]
    if not run.err.startswith(own_err):
        raise Inconsistent("v4's stderr isn't its messages, then update-grub's lines")
    lines = run.err[len(own_err):].decode().splitlines()
    tool = index_of(events, lambda e: e[0] == "call" and e[1] in ("update-grub", "grub-mkconfig"))
    if tool is not None:
        events[tool:tool + 1] = [info(f"Updating the GRUB menu with {events[tool][1]}"),
                                 events[tool], *map(info, lines)]
        want.changes.append("update-grub's lines as messages, after one that says it runs")
    if command == "prepare":
        closing = as_egpuctl(AUTOMATICALLY.replace("$CMD", V4_CMD))
        if want.closing.endswith("\n" + closing):
            want.closing = want.closing.removesuffix("\n" + closing)
            want.changes.append("prepare's closing text without install")
        # Since step 17, the softdep file right after the block file, which v4 never wrote
        block = index_of(events, lambda e: e[0] == "msg" and (
            e[3].startswith("Block for apps / nvidia-modprobe: already in place (")
            or e[3] == "Created /etc/modprobe.d/egpu-linklock.conf"))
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
    done = "Done. Reboot now." if command == "prepare" else ("Done. Reboot to return to the "
                                                             "normal setup.")
    want.total = 0
    want.result = result_of(events, done)
    want.rc = 0 if want.result[0] else 1
    if not any(e[0] == "msg" and re.search(r"Please run with sudo|Kernel lockdown", e[3])
               for e in events):
        lock_files(want.files)
        want.changes.append("the run lock")
    return want


def fresh(system):
    """This laptop before v4's prepare: no block file, no parameters, a menu without them"""
    system.set_block_file(None)
    system.set_file("/etc/default/grub", fakesys.grub_file(params=False))
    system.rebuild_menu()


PREPARE = as_egpuctl_args(("prepare",))   # system --prepare


@scenario("system --prepare (v4's prepare): on this laptop as v4 left it, on a fresh one, and "
          "with grub-mkconfig")
def _(s):
    for label, build in (("as v4 left it", laptop()), ("fresh", laptop(fresh)),
                         ("grub-mkconfig", laptop(fresh, without("update-grub")))):
        reference = s.v4(build, "prepare")
        want = expect_blocks(reference, "prepare")
        s.check(label, want, s.egpuctl(build, *PREPARE))
        s.check(f"{label}, --json", want, s.egpuctl(build, *PREPARE, "--json"), json_mode=True)


@scenario("system --prepare without /etc/default/grub, or without its line: v4's failures")
def _(s):
    for label, change in (
            ("no GRUB file", lambda system: system.set_file("/etc/default/grub", None)),
            ("no GRUB_CMDLINE_LINUX_DEFAULT",
             lambda system: system.set_file("/etc/default/grub", "GRUB_TIMEOUT=5\n"))):
        reference = s.v4(laptop(fresh, change), "prepare")
        want = expect_blocks(reference, "prepare")
        s.check(label, want, s.egpuctl(laptop(fresh, change), *PREPARE))
        s.check(f"{label}, --json", want, s.egpuctl(laptop(fresh, change), *PREPARE, "--json"),
                json_mode=True)


def boot_service(system):
    """v4's boot service, and its copy in /usr/local/sbin, as its install left them"""
    system.set_boot_service()
    system.set_file("/usr/local/sbin/egpu-linklock", script, 0o755)


@scenario("system --restore (v4's undo and uninstall): on this laptop as v4 left it, and with "
          "v4's boot service and copy")
def _(s):
    for label, build, command in (("as v4 left it", laptop(), "undo"),
                                  ("as v4's uninstall", laptop(), "uninstall"),
                                  ("v4's boot service", laptop(boot_service), "undo")):
        reference = s.v4(build, command)
        restore = as_egpuctl_args((command,))
        s.check(label, expect_blocks(reference, "undo"), s.egpuctl(build, *restore))


# -- the command line

@scenario("the command line: v4's failures and exit codes, with egpuctl's help (S3)")
def _(s):
    system = s.system(laptop())
    overview = s.launch(system, "egpuctl", "help").out
    help_link = s.launch(system, "egpuctl", "link", "help").out
    # v4's run 4 fast has no counterpart since step 18: link --lock takes no CLOCKS
    for args in (("run", "5", "none"), ("frobnicate",), (), ("help",), ("-h",), ("--help",),
                 ("run", "4", "none", "extra")):
        mine = as_egpuctl_args(args)
        label = " ".join(args) or "no command"
        label += f" (egpuctl {' '.join(mine)})" if mine != args else ""
        reference = s.v4(laptop(), *args)
        if args[-1:] == ("extra",):
            s.expect("run 4 none extra: v4 ignores what is too many and runs",
                     reference.rc == 0, f"exit {reference.rc}")
            text = "egpuctl link doesn't take 'extra'"
            want = Expected(1, [failure(text), *SYNC], result=(False, "bad-arguments", text),
                            files=dict(reference.before), err_first=help_link,
                            changes=[NAMES, "S3: arguments to a fixed grammar"])
        else:
            s.expect(f"{label}: v4 prints its usage on stdout", reference.out.startswith(
                V4_USAGE.encode() + b"\n"), repr(reference.out[:200]))
            want = Expected(reference.rc, [e for e in expect_from(reference, closing="").events],
                            files=dict(reference.files),
                            changes=[NAMES, "help: egpuctl's, not v4's usage"])
            want.result = result_of(want.events, "")
            if args in ((), ("help",), ("-h",), ("--help",)):
                want.rc, want.out_first = 0, overview    # the overview, on stdout
            elif args == ("frobnicate",):
                want.err_first = overview                # the overview, on stderr
            else:
                want.err_first = help_link               # the command's help, then [X]
        s.check(label, want, s.egpuctl(laptop(), *mine))
        if args[:1] == ("run",):
            s.check(f"{label}, --json", want, s.egpuctl(laptop(), *mine, "--json"),
                    json_mode=True)


@scenario("install: v4 sets up its boot service; egpuctl doesn't know it (since step 18), and "
          "changes nothing")
def _(s):
    reference = s.v4(laptop(), "install")
    service = ("etc/systemd/system/egpu-linklock.service", "etc/udev/rules.d/99-egpu-linklock.rules",
               "usr/local/sbin/egpu-linklock")
    s.expect("v4's install writes its unit, its udev rule and its copy", reference.rc == 0
             and all(path in reference.files and path not in reference.before for path in service),
             f"exit {reference.rc}")
    system = s.system(laptop())
    overview = s.launch(system, "egpuctl", "help").out
    got = s.launch(system, "egpuctl", "install")
    want = Expected(1, [], err_first=overview, files=dict(got.before),
                    changes=[NAMES, "install is gone, with the boot service"])
    s.check("on the terminal", want, got)


def main():
    results = {}
    lock = threading.Lock()

    def go(index, name, function):
        s = Scenario(name)
        try:
            function(s)
        except Exception as e:   # the harness's own trouble fails the scenario, not the rest
            s.bad("the harness itself", "".join(traceback.format_exception(e)))
        finally:
            shutil.rmtree(s.folder, ignore_errors=True)
        with lock:
            results[index] = s

    ordered = sorted(enumerate(scenarios), key=lambda item: not item[1][2])   # slow ones first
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
