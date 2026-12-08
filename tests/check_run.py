"""Checks egpuctl link --lock on fake systems against v4's run GEN none, and its plan.

It covers v4's checks and five steps, the dry run link --plan lock, the run lock and the lock
record. It builds this laptop in many states and runs link --lock on each, on the terminal and
with --json, each on a fresh system. stdout, stderr, the journal, the programs called and every
file of the fake system afterwards are compared byte for byte with what v4 does, apart from the
changes under Feature parity in docs/parity.md. v4's messages, its step titles, its writes in
setpci's notation, its waits, its modules and its nvidia-smi call are taken from V4 itself, with
egpuctl's commands where v4 named its own; v4 is read, never run here. It is needed because the
lock is what keeps the laptop from resetting: every write, wait and check must be v4's, and every
failure must stop the run before the driver loads. It runs as CTest's test run, in every build.

The checks, in v4's order: the command line, not root and kernel lockdown (v4's preflight),
udevadm settle, the driver loaded already (each of v4's three explanations, with the time from
the kernel log or without it), no eGPU, a GPU bound to a driver, the port above it, USB4
low-power states and the block file, and GEN above the link's speed.

link --lock: v4's five steps. What the run writes, says, runs and records is worked out here
from the fake devices' registers by v4's rules (model_run()), a model checked against this
laptop's run written out by hand; every file must then hold exactly what the run wrote, the lock
record too. Here the fake system doesn't play the hardware's part (the comparison harness,
check_harness.py, has hardware.py do that, with v4 as the reference): a register keeps what is
written to it, and the link never retrains. So fake programs stand in, inside the test's
namespace, while egpuctl waits for them. The fake journalctl, which the run starts right before
the retrain (R4), changes the fake system as the hardware or the kernel would, or sends egpuctl
a signal (R3): the link goes down, the GPU comes back or moves, the port turns into another
kind, its config file turns read-only. The fake modprobe loads nothing unless a scenario says
so, so a run that gets through step 3 stops at step 4 with v4's driver-load-failed, without step
4's waits. Where it loads the modules, their folders appear in /sys/module, and as nvidia loads
it acts as the driver might: it changes Link Control 2 or ASPM, takes the link down, brings the
GPU back, or sends a signal. The fake nvidia-smi answers step 5's call, persistence mode; the
clocks stay at driver defaults.

link --plan lock, the dry run: each write v4's five steps would make, with what is there and
what the write would leave, by the same rules (plan()); the programs they would run; and
registers that can't be written. A dry run changes no file, and runs no program but udevadm
settle, and the journal's sync after a failure.

Then the run lock (H7): a lock while another egpuctl holds it stops with busy, as does a lock,
system --prepare or system --restore started while a lock goes on; a dry run takes none. The
lock record: written from step 1 on, root's and readable by all whatever the umask, with a link
or a folder in its way; a run that stops in its checks leaves it as it was; status reads it
back. Last, v4's closing text on a terminal, R4's syncs, and R2: a run finishes when nobody
reads what it prints.

Usage: check_run.py EGPUCTL V4

EGPUCTL is the egpuctl built, and V4 is v4's script, reference/egpu-linklock-v4.sh. It prints
one line per check, then a last line that sums up. Exits with 0 when every check passed, 1
otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import dataclasses
import json
import os
import re
import shlex
import signal
import stat
import sys
import tempfile
import threading
import time
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check, check_json_lines, fail, finish, ok, result, run
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT, SWITCH, TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, VGA, Pcie

# The egpuctl built and v4's script, as CTest gives them.
egpuctl, v4 = sys.argv[1], sys.argv[2]

# This laptop's PCI path, from the GPU up.
LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]

# The GPU's functions on this laptop.
LAPTOP_FUNCTIONS = [GPU, GPU_AUDIO]

# The settle v4 runs before the checks.
SETTLE = ("udevadm", ["settle", "--timeout=10"])

# Runs egpuctl as a user other than root, inside the test's namespace.
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")

# The number of numbered steps.
STEPS = 5

# egpuctl's version, as the lock record holds it.
VERSION = "1.0.0-dev"

# The lock record's path.
RECORD_FILE = "/run/egpuctl/state.json"

# The registers run writes and checks, by setpci's names: Link Control (ASPM), Link Status,
# Link Control 2 and L1 PM Substates Control 1.
ASPM, LINK_STATUS, LNKCTL2, L1SS = "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+30.w", "ECAP_L1PM+08.l"

# ---- v4 itself: its messages and what it writes, as egpuctl must say and do them

# v4's script, from which they are taken.
script = open(v4, encoding="utf-8").read()


def from_v4(pattern, lines=False):
    """Gives the first group of a pattern's first match in v4's script, or stops the test.

    It is needed so that what egpuctl must say and do comes from v4 itself: a v4 without one
    stops the test at once, with the pattern. It is used for each of them.

    Args:
        pattern: the regular expression, with one group; ^ and $ match at each line.
        lines: whether . matches a line break too, for a group over several lines.

    Returns:
        The group's text.
    """
    match = re.search(pattern, script, re.M | (re.S if lines else 0))
    if match is None:
        sys.exit(f"check_run.py: v4 has no {pattern!r}")
    return match.group(1)


def as_egpuctl(text):
    """Gives a text of v4's as egpuctl words it (Feature parity).

    egpuctl's commands go where v4 named its own: system --prepare for v4's install and prepare,
    and link --lock 4 for its run 4 none; and egpuctl's journal tag for v4's. It is needed for
    v4's messages that name its commands. It is used for each of them.

    Args:
        text: v4's text, with $CMD where v4 named itself.

    Returns:
        The text in egpuctl's words.
    """
    return (text.replace("'$CMD install' (or 'prepare')", "'$CMD system --prepare'").replace("$CMD install", "$CMD system --prepare").replace("$CMD run 4 none", "$CMD link --lock 4").replace("$CMD", "sudo egpuctl").replace("|egpu-linklock'", "|egpuctl'"))


# v4's failure for a GEN it doesn't take.
GEN_MESSAGE = from_v4(r'die "(GEN must be 1, 2, 3 or 4)"')

# v4's failure when it doesn't run as root: (result code, message).
NOT_ROOT = ("not-root", from_v4(r'die "(Please run with sudo\.)"'))

# v4's failure under kernel lockdown.
LOCKDOWN = ("lockdown", from_v4(r'die "(Kernel lockdown is on .*?)"'))

# v4's failure when the driver is loaded and the block file isn't in place; ${when} is when it
# loaded.
LOADED_NO_BLOCK = as_egpuctl(from_v4(r'if ! modconf_active; then\n\s*die "(.*?)"$', True))

# v4's failure when the driver is loaded and the boot blacklist isn't in place.
LOADED_NO_BLACKLIST = as_egpuctl(from_v4(r'elif ! cmdline_active; then\n\s*die "(.*?)"$', True))

# v4's failure when the driver is loaded with both blocks in place: its third explanation.
LOADED = as_egpuctl(from_v4(r'^  else\n\s*die "(The NVIDIA driver .*?)"$', True))

# What v4 says of when the driver loaded, from the kernel log; ${t} is the time.
WHEN = from_v4(r'when="( \(it was loaded \$\{t\} s after boot\))"')

# v4's failure when no NVIDIA GPU is on the bus.
NO_GPU = ("no-gpu", from_v4(r'die "(No NVIDIA GPU on the PCI bus\..*?)"'))

# v4's failure when the GPU asked for isn't on the bus; $GPU is its address.
NOT_FOUND = from_v4(r"die \"(GPU address '\$GPU' not found)\"")

# v4's failure when the GPU is bound to a driver; $drv is the driver.
BOUND = as_egpuctl(from_v4(r'die "(The GPU is already bound .*?)"$'))

# v4's failure when the port's PCI Express capability can't be read; $DSP is the port.
PORT_UNREADABLE = from_v4(r'die "(Cannot read the PCIe capability of \$DSP)"')

# v4's failure when the port above the GPU isn't a switch's downstream port.
NOT_SWITCH = from_v4(r'\|\| die "(\$DSP above the GPU is a .*)"$')

# v4's warning when USB4's low-power states are on.
CLX = as_egpuctl(from_v4(r'&& warn "(USB4 low-power states .*)"$'))

# v4's warning when the block file isn't in place.
NOT_BLOCKED = as_egpuctl(from_v4(r'modconf_active \|\| warn "(.*)"$'))

# v4's line that names the GPU and its functions.
GPU_LINE = from_v4(r'log "(GPU \$GPU \(functions: .*)"$')

# v4's line that names the path from the GPU to the laptop.
PATH_LINE = from_v4(r'log "(Path from GPU to the laptop: .*)"$')

# v4's failure when GEN is above what the link supports.
GEN_TOO_HIGH = from_v4(r'die "(Gen\$gen is above what this link supports)"')

# v4's failure when Link Control 2 can't be written.
LNKCTL2_FAILED = from_v4(r'die "(Could not write Link Control 2 on \$DSP)"')

# v4's failure when the retrain can't be started.
RETRAIN_FAILED = from_v4(r'die "(Could not trigger link retraining on \$DSP)"')

# v4's warning when nvidia-smi isn't installed.
SMI_MISSING = from_v4(r'warn "(nvidia-smi not found; clocks untouched)"')

# Steps 1 to 3 as the run makes them: keep_awake()'s warnings, report_link(), and step 3's
# warnings and failures. This is v4's warning when a device can't be kept awake.
AWAKE_FAILED = from_v4(r'warn "(Could not disable runtime suspend on \$dev)"')

# v4's warning when a device on the path isn't in D0.
NOT_D0 = from_v4(r'warn "(\$dev is in power state \$s \(expected D0\))"')

# v4's report_link(), a line per link after step 2's writes.
LINK_REPORT = from_v4(r'^report_link\(\) \{ log "(.*)"; \}$')

# v4's warning when the link is still training after the lock's writes.
STILL_TRAINING = from_v4(r'wait_training \|\| warn "(Link was still training .*?)"$')

# v4's warning when the link doesn't finish training after the retrain.
TRAINING_TIMEOUT = from_v4(r'wait_training \|\| warn "(Link did not report .*?)"$')

# v4's failure when the GPU doesn't come back after the retrain.
GPU_LOST = (
    "gpu-lost-after-retrain",
    from_v4(r'check_alive \|\| die "(The GPU did not come back .*?)"$'),
)

# v4's failure when the link is above GEN after the retrain.
LOCK_NOT_TAKEN = from_v4(r'\(\( cur <= gen \)\) \|\| die "(.*)"$')

# v4's warning when the link trained below GEN.
BELOW_GEN = from_v4(r'\(\( cur == gen \)\) \|\| warn "(.*)"$')

# Step 4: load_mod()'s failures, then the checks once the driver is loaded. This is v4's failure
# when nvidia doesn't load.
LOAD_FAILED = ("driver-load-failed", from_v4(r'load_mod nvidia \S+ \|\| die "(.*?)"$'))

# v4's warning when another module doesn't load; $m is the module.
MODULE_FAILED = from_v4(r'load_mod "\$m" \|\| warn "(.*?)"$')

# v4's warning when Link Control 2 can't be read once the driver is loaded.
LNKCTL2_UNREADABLE = from_v4(r'warn "(Cannot read Link Control 2 of \$dev)"')

# v4's warning when the driver changed Link Control 2.
LNKCTL2_CHANGED = from_v4(r'warn "(The driver changed Link Control 2 on \$dev; .*?)"')

# v4's warning when the driver turned ASPM on again.
ASPM_BACK = from_v4(r'warn "(ASPM was re-enabled on \$dev; .*?)"')

# v4's failure when the GPU stops answering after the driver loaded.
GPU_LOST_AFTER_LOAD = (
    "gpu-lost-after-load",
    from_v4(r'check_alive \|\| die "(The GPU stopped answering .*?)"$'),
)

# v4's warning when the link is above GEN once the driver is loaded.
ABOVE_LOCK = from_v4(r'\(\( cur <= gen \)\) \|\| warn "(.*)"$')

# Step 5, v4's set_clocks() with CLOCKS none, and the end of the run. link --lock does what v4's
# run GEN none did, and nothing else: v4's low and p0 have no counterpart.
CLOCKS = "none"

# v4's warning when persistence mode can't be turned on.
PM_FAILED = from_v4(r'nvidia-smi -pm 1 .*\|\| warn "(.*?)"$')

# v4's line for the clocks it leaves at driver defaults.
DEFAULT_CLOCKS = from_v4(r'none\) log "(.*?)" ;;')

# v4's last line, with $gen and $clocks.
SETUP_FINISHED = from_v4(r'log "(Setup finished: .*?)"$')

# v4's closing text, which it prints when stdout is a terminal; egpuctl names itself where v4
# said "this script", with its journal tag.
READY = (from_v4(r'cat <<EOF\n\n(== Ready\..*?)\nEOF', True).replace("$TAG", "egpuctl").replace("this script", "egpuctl"))

# v4's waits in step 3: wait_training() polls Link Training POLLS times at most, POLL s apart;
# after the retrain, v4 sleeps, waits for the training, and sleeps again. A link that keeps
# training makes the run wait WAITS s in all.
POLLS = int(from_v4(r'^wait_training\(\) \{.*?i < (\d+);', True))

# How far apart the polls are, in seconds.
POLL = float(from_v4(r'^wait_training\(\) \{.*?sleep ([\d.]+)', True))

# How long v4 sleeps after the retrain's write, in seconds.
AFTER_RETRAIN = float(from_v4(r'retraining on \$DSP"\n\s*sleep ([\d.]+)', True))

# How long it sleeps after the training.
AFTER_TRAINING = float(from_v4(r'within 4 s"\n\s*sleep ([\d.]+)', True))

# The run's whole wait when the link keeps training: wait_training() twice, and both sleeps.
WAITS = 2 * POLLS * POLL + AFTER_RETRAIN + AFTER_TRAINING

# v4's step titles. This is the checks'.
STEP_CHECKS = from_v4(r'step "(Checks)"')

# The title of the state before the steps.
STEP_BEFORE = from_v4(r'step "(Before)"')

# Step 1's title: the path kept awake.
STEP_AWAKE = from_v4(r'step "1/5 (.*)"$')

# Step 2's title: ASPM off.
STEP_ASPM = from_v4(r'step "2/5 (.*)"$')

# Step 3's title, the lock, with $(gen_name "$gen").
STEP_LOCK = from_v4(r'step "3/5 (.*)"$')

# Step 4's title: the driver.
STEP_DRIVER = from_v4(r'step "4/5 (.*)"$')

# Step 5's title, the clocks, with $clocks.
STEP_CLOCKS = from_v4(r'step "5/5 (.*)"$')

# v4's writes, as it passed them to setpci: ASPM off, L1 substates off, the lock's mask and its
# value, and the retrain. This is ASPM off.
ASPM_OFF = from_v4(r'wr "\$parent" (CAP_EXP\+10\.w=\S+) ')

# L1 substates off, on Control 1, +08.l, where v4 wrote +04.l (Feature parity).
L1SS_OFF = "ECAP_L1PM+08.l=" + from_v4(r'wr "\$f" ECAP_L1PM\+04\.l=(\S+) ')

# The lock's mask on Link Control 2.
LOCK_MASK = from_v4(r"\"CAP_EXP\+30\.w=\$\(printf '%04x' \"\$want\"\):(\w+)\"")

# The bits the lock sets besides the target speed: Hardware Autonomous Speed Disable.
LOCK_BITS = int(from_v4(r"want=\$\(\( (0x\w+) \| gen \)\)"), 16)

# The retrain: the port's Retrain Link bit.
RETRAIN = from_v4(r'wr "\$DSP" (CAP_EXP\+10\.w=\S+) ')

# What v4's steps 4 and 5 run: modprobe for each module, the first with its parameter, udevadm
# settle after them, and nvidia-smi. These are the modules, in v4's order.
MODULES = from_v4(r"^NV_MODULES=\(([^)]*)\)").split()

# nvidia's parameter: runtime D3 off.
NVIDIA_PARAMETER = from_v4(r"load_mod nvidia (\S+) \|\|")

# modprobe's option that gets past the block file's install lines.
IGNORE_INSTALL = from_v4(r'modprobe (--ignore-install) "\$@"')

# The block's check, which tells whether the block works: modprobe's dry run for each of v4's
# modules.
SHOW = [("modprobe", ["--show-depends", module]) for module in MODULES]


def block_calls(system):
    """Gives the calls of the block's check on a fake system.

    The check runs where the block file has its line, as v4's modconf_active() looks for it
    (grep '^install nvidia /bin/false'); the fake modprobe's --show-depends then tells that the
    block works for each module, as kmod.py does by default. It is needed for the calls of every
    run that gets that far. It is used by checks_calls() and model_run().

    Args:
        system: the FakeSystem.

    Returns:
        A list of calls, empty when the check doesn't run.
    """
    try:
        with open(os.path.join(system.modprobe_d, fakesys.BLOCK_FILE), "rb") as f:
            text = f.read(65537)
    except OSError:
        return []
    if len(text) > 65536 or not re.search(rb"(?m)^install nvidia /bin/false", text):
        return []
    return list(SHOW)


def checks_calls(system):
    """Gives the programs link --lock's checks run on a fake system.

    v4's udevadm settle comes first, where it is installed, then the block's check. It is needed
    as scenario()'s calls by default. It is used for every scenario that passes the checks.

    Args:
        system: the FakeSystem.

    Returns:
        A list of calls.
    """
    udevadm = os.access(os.path.join(system.root, "usr", "bin", "udevadm"), os.X_OK)
    return ([SETTLE] if udevadm else []) + block_calls(system)


# The settle v4 runs after the modules.
SETTLE_AFTER_LOAD = ("udevadm", from_v4(r"udevadm (settle --timeout=30) ").split())

# nvidia-smi's arguments in step 5: persistence mode on.
PERSISTENCE = from_v4(r"nvidia-smi (-pm 1) ")

# egpuctl's own words for what is new: the dry run, --gpu, the target checked again (H1), a
# write that fails, a signal held during the lock or the driver's load (R3), and the run lock.
# This is what the titles of a plan's steps end with.
DRY = " (dry run)"

# A plan's last line, and the text of its result.
DRY_DONE = "Dry run: nothing was changed."

# The failure for several GPUs, which names --gpu where v4 named EGPU_GPU.
SEVERAL = (
    "several-gpus",
    "Several NVIDIA GPUs found (0000:03:00.0 0000:0a:00.0). Choose one: sudo egpuctl ... --gpu <address>",
)

# What the plan says at the end of step 4, of the checks once the driver is loaded.
CHECK_DRIVER = "Would then keep the path awake, restore the lock and turn ASPM off again where the driver changed them, and check that the GPU still answers"

# What the plan says of the clocks, which link --lock leaves alone.
KEEP_CLOCKS = "Would leave clocks and power at driver defaults"

# What the plan says of the lock record, at its end.
WOULD_RECORD = f"Would record how the run ended in {RECORD_FILE}"

# The end of H1's failures before the driver loads.
CHANGED_END = " Nothing more is written, and the driver was NOT loaded. Run it again once the box has settled."

# H1's failure when the GPU went away or came back after the checks.
GPU_GONE = ("gpu-changed", f"The GPU {GPU} went away or came back since the checks.{CHANGED_END}")

# H1's failure when the GPU no longer answers as an NVIDIA GPU.
GPU_SILENT = ("gpu-changed", f"The GPU {GPU} no longer answers as an NVIDIA GPU.{CHANGED_END}")

# H1's failure when the port above the GPU is another one.
PORT_MOVED = ("gpu-changed", f"{PORT} is no longer the port above the GPU {GPU}.{CHANGED_END}")

# The end of H1's failures once the driver is loaded.
LOST_END = " The driver is loaded, so the lock is lost: nothing more is written. Don't use the eGPU; reboot."

# H1's failure, the driver loaded, when the GPU went away or came back since the lock.
GPU_GONE_LOADED = (
    "gpu-lost-after-load",
    f"The GPU {GPU} went away or came back since the lock.{LOST_END}",
)

# H1's failure, the driver loaded, when the port changed since the lock.
PORT_CHANGED_LOADED = (
    "gpu-lost-after-load",
    f"{PORT}, the port above the GPU {GPU}, changed since the lock.{LOST_END}",
)

# Why a write the kernel refuses failed, in egpuctl's warning.
WRITE_REFUSED = "the write failed"

# The failure while another egpuctl holds the run lock (H7).
BUSY = (
    "busy",
    "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished.",
)

# The start of the warning when the lock record can't be written.
RECORD_WRITE_FAILED = f"Could not write the lock record {RECORD_FILE}: "


def interrupted(name):
    """Gives the failure after a signal held through the lock (R3).

    It is needed for the scenarios of a signal during the lock. It is used for each of them.

    Args:
        name: the signal's name, such as "SIGINT".

    Returns:
        The failure, as (result code, message).
    """
    return (
        "interrupted",
        f"Stopped by {name}, held until the lock was done: the link is locked, but the driver was NOT loaded.",
    )


def interrupted_loaded(name):
    """Gives the failure after a signal held while the driver loads (R3).

    It is needed for the scenario of a signal as the driver loads. It is used by model_run().

    Args:
        name: the signal's name, such as "SIGINT".

    Returns:
        The failure, as (result code, message).
    """
    return (
        "interrupted",
        f"Stopped by {name}, held until the driver was checked: the link is locked and the driver is loaded, but persistence mode and the clocks were not set.",
    )


def check_lock(speed_name):
    """Gives what the plan says after the retrain's write, of the checks that follow it.

    It is needed for every plan that gets that far. It is used by plan().

    Args:
        speed_name: the speed locked, as v4 names it.

    Returns:
        The text.
    """
    return (f"Would then wait for the link to train and check that the GPU answers, at {speed_name} or below")


def would_write(device, write, now, then):
    """Gives what the plan says of a write.

    It is needed for every write a plan shows. It is used by plan() and Registers.write().

    Args:
        device: the device's address.
        write: the write, in setpci's notation or as power/control=on.
        now: what is there.
        then: what the write would leave.

    Returns:
        The text, which says so when the write changes nothing.
    """
    return (f"Would write {device} {write}: {now} -> {then}" + (" (no change)" if now == then else ""))


def finished(gen):
    """Gives v4's last message, which is also the text of the result line and of the record.

    It is needed for every run that succeeds. It is used by model_run(), real_run() and the
    checks of the record.

    Args:
        gen: the generation locked.

    Returns:
        The text.
    """
    return SETUP_FINISHED.replace("$gen", str(gen)).replace("$clocks", CLOCKS)


# ---- run's messages, as (kind, ...), and what output.c makes of them

def step(n, title):
    """Gives a step's message, as expected() takes it.

    It is needed so that a list of messages reads as what link --lock shows. It is used for
    every step a check expects.

    Args:
        n: the step's number, 1 to 5, or 0 for one without.
        title: the step's title.

    Returns:
        A tuple ("step", n, title).
    """
    return ("step", n, title)


def info(text):
    """Gives an info message, as expected() takes it.

    It is needed so that a list of messages reads as what link --lock shows. It is used for
    every info a check expects.

    Args:
        text: the message's text.

    Returns:
        A tuple ("info", text).
    """
    return ("info", text)


def warn(text):
    """Gives a warning, as expected() takes it.

    It is needed so that a list of messages reads as what link --lock shows. It is used for
    every warning a check expects.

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


def expected(events, json_mode, fails, done=None):
    """Gives what egpuctl prints and logs for messages, then a failure, a result or a plan's end.

    A step's title shows its number as N/5 when it has one. A run that succeeds prints no
    closing text here, as stdout isn't a terminal. It is needed so that a check gives the
    messages once, and gets the terminal's, the JSON's and the journal's from them. It is used
    by scenario() and by the checks that run egpuctl themselves.

    Args:
        events: the messages, as step(), info() and warn() give them.
        json_mode: whether egpuctl runs with --json.
        fails: the failure, as (result code, message), or None.
        done: the text of a run that succeeded, or None for a plan's end.

    Returns:
        A tuple (stdout, stderr, journal): stdout and stderr as bytes, the journal as a list of
        strings.
    """
    out, err, journal = [], [], []
    for kind, *what in events:
        if kind == "step":
            n, title = what
            shown = f"{n}/{STEPS} {title}" if n else title
            out.append(line("step", n=n, total=STEPS, title=title) if json_mode else f"\n== {shown}\n")
            journal.append(f"egpuctl user.notice == {shown}")
        elif kind == "info":
            out.append(line("info", text=what[0]) if json_mode else f"  {what[0]}\n")
            journal.append(f"egpuctl user.notice {what[0]}")
        else:
            (out if json_mode else err).append(line("warn", text=what[0]) if json_mode else f"  [!] {what[0]}\n")
            journal.append(f"egpuctl user.warning WARN: {what[0]}")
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


# ---- v4's words for registers

def speed(gen):
    """Gives a generation's speed in v4's words: its gen_name().

    It is needed for the lines that show a link's speed. It is used throughout.

    Args:
        gen: the generation, 1 to 5, or another number for an unknown one.

    Returns:
        The speed's name.
    """
    return {
        1: "2.5GT/s (Gen1)",
        2: "5GT/s (Gen2)",
        3: "8GT/s (Gen3)",
        4: "16GT/s (Gen4)",
        5: "32GT/s (Gen5)",
    }.get(gen, f"unknown ({gen})")


def lnkctl2_words(value):
    """Gives what Link Control 2 holds in v4's words: its lnkctl2_line().

    It is needed for the lines that show a device's state. It is used by state_lines().

    Args:
        value: the register's value, or None when it can't be read.

    Returns:
        The words.
    """
    if value is None:
        return "LnkCtl2 unreadable"
    return (f"target {speed(value & 0xf)}, autonomous speed changes {'OFF' if value & 0x20 else 'on'}")


def aspm_words(value):
    """Gives what Link Control holds of ASPM in v4's words: its aspm_line().

    It is needed for the lines that show a device's state or a link. It is used by
    state_lines() and model_run().

    Args:
        value: the register's value, or None when it can't be read.

    Returns:
        The words.
    """
    return "ASPM ?" if value is None else ("ASPM off", "ASPM L0s", "ASPM L1", "ASPM L0s+L1")[value & 3]


def l1ss_words(value):
    """Gives what L1 PM Substates Control 1 holds in v4's words: its l1ss_line().

    It is needed for the lines that show a device's state or a link. It is used by
    state_lines() and model_run().

    Args:
        value: the register's value, or None for a device without the capability.

    Returns:
        The words.
    """
    if value is None:
        return "no L1 substates"
    return "L1 substates off" if value & 0xf == 0 else f"L1 substates ON (0x{value & 0xf:x})"


# ---- the fake devices' registers, and v4's rules over them

class Registers:
    """The fake devices' registers as the run finds them, with its writes so far.

    They come from the devices' Pcie (fakesys.py), which the fake system's config files hold.

    Attributes:
        system: the FakeSystem.
        unreadable: the (device, register) pairs that can't be read.
        absent: the devices without a PCI Express capability.
        read_only: the devices whose config file can be read, but not written.
        now: {(device, register): what it holds now}, once read.
        changed: {(device, register): what its config file holds now}, once changed.
    """

    def __init__(self, system, unreadable=(), absent=(), read_only=()):
        """Starts with the registers as the fake system holds them, nothing read yet.

        It is needed for every plan and every run worked out. It is used by plan(), before(),
        and model_run().

        Args:
            system: the FakeSystem.
            unreadable: the (device, register) pairs that can't be read.
            absent: the devices without a PCI Express capability.
            read_only: the devices whose config file can be read, but not written.
        """
        self.system = system
        self.unreadable, self.absent = set(unreadable), set(absent)
        self.read_only = set(read_only)
        self.now = {}
        self.changed = {}

    def read(self, device, name):
        """Gives what a register of a device holds now.

        It is needed for every register v4's rules look at. It is used throughout.

        Args:
            device: the device's address.
            name: the register, by setpci's name.

        Returns:
            Its value, or None if it can't be read or isn't there.
        """
        if device in self.absent or (device, name) in self.unreadable:
            return None
        if (device, name) not in self.now:
            registers = self.system.pcie[device].registers()
            self.now[device, name] = registers[name][3] if name in registers else None
        return self.now[device, name]

    def set(self, device, name, value):
        """Records that a register of a device holds a value now, and its config file too.

        It is needed for a write that was made, and for what a fake program writes. It is used
        by write() and model_run().

        Args:
            device: the device's address.
            name: the register, by setpci's name.
            value: its value.
        """
        self.now[device, name] = self.changed[device, name] = value

    def replace(self, device, lost):
        """Forgets what a device's registers held, as its config file was replaced.

        The new file has its Pcie's registers but those lost, which can't be read there. It is
        needed for the fake modprobe that replaces a config file. It is used by model_run().

        Args:
            device: the device's address.
            lost: the registers that can't be read in the new file.
        """
        for key in [key for key in self.now if key[0] == device]:
            del self.now[key]
        for key in [key for key in self.changed if key[0] == device]:
            del self.changed[key]
        self.unreadable |= {(device, name) for name in lost}

    def write(self, device, notation, dry):
        """Makes v4's wr on a device as egpuctl makes it, or in a plan shows it.

        The write sets the mask's bits of the register from the value. It is needed for every
        write of v4's steps. It is used by plan() and model_run().

        Args:
            device: the device's address.
            notation: the write, in setpci's notation, REG=VALUE:MASK.
            dry: whether it is a plan's.

        Returns:
            A tuple (whether it was made, the event that says so): in a plan the write planned,
            else None; or the warning when it can't be made.
        """
        name, change = notation.split("=")
        cannot = f"Cannot write {device} {notation}: "
        if device in self.absent:
            return False, warn(cannot + "it doesn't have that register")
        now = self.read(device, name)
        if now is None:
            return False, warn(cannot + "it doesn't answer")
        if device in self.read_only and not dry:
            return False, warn(cannot + WRITE_REFUSED)
        value, mask = (int(part, 16) for part in change.split(":"))
        then = (now & ~mask) | (value & mask)
        if not dry:
            self.set(device, name, then)
            return True, None
        self.now[device, name] = then
        digits = 8 if name.endswith(".l") else 4
        return True, info(would_write(device, notation, f"{now:0{digits}x}", f"{then:0{digits}x}"))


def state_lines(regs, path):
    """Gives v4's show_state(): the link, then the state of the port and of the GPU.

    A device's state is its Link Control 2, ASPM and L1 substates. It is needed before the
    steps, and after steps 3 and 4. It is used by before() and model_run().

    Args:
        regs: the Registers.
        path: the PCI path, from the GPU up.

    Returns:
        A list of info messages.
    """
    gpu, port = path[0], path[1]
    status = regs.read(gpu, LINK_STATUS)
    link = "unreadable" if status is None else f"{speed(status & 0xf)} x{status >> 4 & 0x3f}"

    def max_speed(device):
        """Gives a device's Max Link Speed in v4's words.

        It is needed for the link's line. It is used for the GPU and the port.

        Args:
            device: the device's address.

        Returns:
            The speed's name.
        """
        value = regs.read(device, "CAP_EXP+0c.l")
        return speed(0 if value is None else value & 0xf)

    lines = [info(f"GPU link now: {link}   (GPU max {max_speed(gpu)}, port max {max_speed(port)})")]
    for device in (port, gpu):
        lines.append(info(f"{device}: {lnkctl2_words(regs.read(device, LNKCTL2))}; {aspm_words(regs.read(device, ASPM))}; {l1ss_words(regs.read(device, L1SS))}"))
    return lines


def checks(path=LAPTOP, functions=LAPTOP_FUNCTIONS, dry=True, warnings=()):
    """Gives v4's step "Checks" when they pass.

    It is needed for every run that gets past the checks. It is used by dry_run(), real_run()
    and the scenarios that stop right after the checks.

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        dry: whether it is a plan's.
        warnings: the checks' warnings.

    Returns:
        A list of messages.
    """
    return [
        step(0, STEP_CHECKS + (DRY if dry else "")),
        *map(warn, warnings),
        info(GPU_LINE.replace("$GPU", path[0]).replace("${GPU_FUNCS[*]}", " ".join(functions))),
        info(PATH_LINE.replace("${CHAIN[*]}", " ".join(path))),
    ]


def before(system, path=LAPTOP, dry=True, unreadable=()):
    """Gives v4's step "Before": its show_state().

    It is needed for every run that gets past the checks. It is used by dry_run(), real_run()
    and the scenarios that stop right after it.

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        dry: whether it is a plan's.
        unreadable: as Registers takes it.

    Returns:
        A list of messages.
    """
    return ([step(0, STEP_BEFORE + (DRY if dry else ""))] + state_lines(Registers(system, unreadable), path))


def functions_of(system, address):
    """Gives v4's funcs_of(): a device's functions on the bus, in order.

    It is needed for the writes to every function of the GPU. It is used by plan(),
    keep_awake_events() and model_run().

    Args:
        system: the FakeSystem.
        address: one function's address.

    Returns:
        A list of addresses.
    """
    return sorted(a for a in system.devices if a[:-1] == address[:-1])


def links(system, path):
    """Gives v4's each_link(): the real links on a path.

    A real link is one below a root port or a switch's downstream port. It is needed for step 2's
    writes. It is used by plan() and model_run().

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.

    Returns:
        A list of (port, the device below it).
    """
    return [(parent, child) for child, parent in zip(path, path[1:]) if system.pcie[parent].type in (TYPE_ROOT_PORT, TYPE_DOWNSTREAM)]


def power_control(system, device):
    """Gives the path of a device's power/control in the fake system.

    It is needed for step 1's writes. It is used by plan(), keep_awake_events() and
    changed_files().

    Args:
        system: the FakeSystem.
        device: the device's address.

    Returns:
        The path.
    """
    return os.path.join(system.sys, system.devices[device], "power", "control")


def file_value(path):
    """Gives what egpuctl shows of a small sysfs file it read.

    That is the file without the line break at its end, printable ASCII as it is and any other
    byte as '?', cut after 40 characters (args_show()); or "unreadable" for one of 16 bytes or
    more, or with a NUL byte (sysfs_read()). It is needed for the plan's lines of power/control,
    and v4's warnings about power states. It is used by plan() and keep_awake_events().

    Args:
        path: the file's path.

    Returns:
        The value as shown.
    """
    with open(path, "rb") as f:
        data = f.read()
    if len(data) >= 16 or b"\0" in data:
        return "unreadable"
    text = "".join(chr(b) if 0x20 <= b <= 0x7e else "?" for b in data.removesuffix(b"\n"))
    return text if len(text) <= 40 else text[:40] + "..."


def lock_title(gen):
    """Gives step 3's title for a generation.

    It is needed for every run that gets to the lock. It is used by plan() and model_run().

    Args:
        gen: the generation locked.

    Returns:
        The title.
    """
    return STEP_LOCK.replace('$(gen_name "$gen")', speed(gen))


def lock_write(gen):
    """Gives the lock's write to Link Control 2 for a generation, in setpci's notation.

    It is needed for every run that gets to the lock. It is used by plan() and model_run().

    Args:
        gen: the generation locked.

    Returns:
        The write.
    """
    return f"CAP_EXP+30.w={LOCK_BITS | gen:04x}:{LOCK_MASK}"


def plan(system, gen=4, path=LAPTOP, smi=True, udevadm=True, unreadable=(), absent=()):
    """Gives v4's five steps on a fake system, as a dry run shows them.

    v4's writes are worked out from the fake devices' registers, with the programs v4 runs. It is
    needed for every scenario of the dry run, and for the check of the model against this
    laptop's plan. It is used by dry_run() and those checks.

    Args:
        system: the FakeSystem.
        gen: the generation locked.
        path: the PCI path, from the GPU up.
        smi: whether nvidia-smi is installed.
        udevadm: whether udevadm is installed.
        unreadable: as Registers takes it.
        absent: as Registers takes it.

    Returns:
        A tuple (events, end): end None, or the failure, as (result code, message).
    """
    events = []
    regs = Registers(system, unreadable, absent)

    def write(device, notation):
        """Plans a write, and adds what the plan says of it to the events.

        It is needed for every write of the plan. It is used for each of them.

        Args:
            device: the device's address.
            notation: the write, in setpci's notation.

        Returns:
            Whether it can be made.
        """
        made, event = regs.write(device, notation, dry=True)
        events.append(event)
        return made

    def dry(title):
        """Gives a step's title as a plan shows it.

        It is needed for every step of the plan. It is used for each of them.

        Args:
            title: the title.

        Returns:
            The title, with DRY.
        """
        return title + DRY

    # 1/5 keep_awake: power/control of the path, then of the GPU's functions
    events.append(step(1, dry(STEP_AWAKE)))
    awake = set()
    for device in path + functions_of(system, path[0]):
        control = power_control(system, device)
        if not os.path.exists(control):
            continue
        now = "on" if device in awake else file_value(control)
        awake.add(device)
        events.append(info(would_write(device, "power/control=on", now, "on")))

    # 2/5 each_link aspm_off_link
    events.append(step(2, dry(STEP_ASPM)))
    for port, child in links(system, path):
        devices = functions_of(system, child) + [port]
        for device in devices:
            write(device, ASPM_OFF)
        for device in devices:
            if regs.read(device, L1SS) is not None:
                write(device, L1SS_OFF)

    # 3/5 the lock, on the port and the GPU, then the retrain
    gpu, port = path[0], path[1]
    events.append(step(3, dry(lock_title(gen))))
    for device in (port, gpu):
        if not write(device, lock_write(gen)):
            return events, ("write-failed", LNKCTL2_FAILED.replace("$DSP", device))
    if not write(port, RETRAIN):
        return events, ("write-failed", RETRAIN_FAILED.replace("$DSP", port))
    events.append(info(check_lock(speed(gen))))

    # 4/5 the modules, then udevadm settle
    events.append(step(4, dry(STEP_DRIVER)))
    for module in MODULES:
        parameter = f" {NVIDIA_PARAMETER}" if module == MODULES[0] else ""
        events.append(info(f"Would run modprobe {IGNORE_INSTALL} {module}{parameter}"))
    if udevadm:
        events.append(info(f"Would run udevadm {' '.join(SETTLE_AFTER_LOAD[1])}"))
    events.append(info(CHECK_DRIVER))

    # 5/5 the clocks, then the lock record
    events.append(step(5, dry(STEP_CLOCKS.replace("$clocks", CLOCKS))))
    if not smi:
        events.append(warn(SMI_MISSING))
    else:
        events += [info(f"Would run nvidia-smi {PERSISTENCE}"), info(KEEP_CLOCKS)]
    events.append(info(WOULD_RECORD))
    return events, None


def training(regs, port):
    """Tells whether v4's wait_training() gives up.

    It gives up when the port's Link Training bit stays set, or its Link Status can't be read.
    It is needed for v4's warnings about the training. It is used by model_run().

    Args:
        regs: the Registers.
        port: the port's address.

    Returns:
        True if it gives up.
    """
    status = regs.read(port, LINK_STATUS)
    return status is None or bool(status & 0x0800)


def alive(system, regs, gpu, port):
    """Tells what v4's check_alive() finds: whether the GPU answers.

    The GPU must answer with NVIDIA's vendor ID, and the port report an active link if it can
    report one. It is needed after the retrain and once the driver is loaded. It is used by
    model_run().

    Args:
        system: the FakeSystem.
        regs: the Registers.
        gpu: the GPU's address.
        port: the port's address.

    Returns:
        True if the GPU answers.
    """
    capabilities = regs.read(port, "CAP_EXP+0c.l")
    if system.ids[gpu][0] != NVIDIA or capabilities is None:
        return False
    # Without Data Link Layer Link Active Reporting Capable, the port can't tell.
    if not capabilities & 0x00100000:
        return True
    status = regs.read(port, LINK_STATUS)
    # Data Link Layer Link Active.
    return status is not None and bool(status & 0x2000)


# ---- the fake modprobe and nvidia-smi of steps 4 and 5

def of(value, system):
    """Gives a value, or what it gives for a system if it is a function.

    It is needed for the fakes' settings, which may depend on the system. It is used by Load
    and model_run().

    Args:
        value: the value, or a function of the system.
        system: the FakeSystem.

    Returns:
        The value.
    """
    return value(system) if callable(value) else value


@dataclasses.dataclass
class Load:
    """What the fake modprobe does, as the driver loads.

    Every module loads, as its folder appears in /sys/module, but those that fail, which print
    the output on stderr instead. As nvidia loads, the fake acts as the driver might: it writes
    registers into config files, replaces config files, then runs a script. The run then finds a
    failure of H1, or stops at the end of step 4 for a signal the script sent.

    Attributes:
        fails: the modules that don't load.
        output: what those print on stderr.
        exits: each call's exit code.
        at_load: a function of the system that gives the registers written as nvidia loads,
            {(device, register): value}, or None.
        replace: the config files replaced as nvidia loads, {device: (bytes, the registers that
            can't be read there)}, or a function of the system that gives them, or None.
        script: the bash run as nvidia loads, or a function of the system that gives it.
        changed: the failure H1 then gives once the driver is loaded, or None.
        interrupted: the name of the signal the script sent egpuctl, or None.
    """
    fails: tuple = ()
    output: str = ""
    exits: int = 0
    at_load: object = None
    replace: object = None
    script: object = ""
    changed: tuple = None
    interrupted: str = None

    def fake(self, system):
        """Gives the fake's script; the config files it puts in place go in the fake system.

        It is needed for every run that loads the driver. It is used by real_run().

        Args:
            system: the FakeSystem.

        Returns:
            The script, bash, as FakeSystem.add_program() takes it.
        """
        text = f"[[ $1 == {IGNORE_INSTALL} ]] || exit 1\n"
        if self.fails:
            text += (f"case $2 in {'|'.join(self.fails)}) printf '%s' {shlex.quote(self.output)} >&2; exit {self.exits} ;; esac\n")
        text += 'mkdir -m 755 "/sys/module/$2"\nif [[ $2 == nvidia ]]; then\n    :\n'
        if self.at_load is not None:
            text += poke(system, self.at_load(system))
        for device, (data, _) in (of(self.replace, system) or {}).items():
            source = os.path.join(system.root, "replacements", device)
            fakesys.write_bytes(source, data)
            text += f"cat {shlex.quote(source)} > {config_file(device)}\n"
        return text + of(self.script, system) + f"fi\nexit {self.exits}\n"


@dataclasses.dataclass
class Smi:
    """What the fake nvidia-smi does in step 5, whose only call is -pm.

    Attributes:
        pm: the exit code of -pm, persistence mode.
    """
    pm: int = 0

    def fake(self):
        """Gives the fake's script.

        It is needed for every run that gets to step 5. It is used by real_run().

        Returns:
            The script, bash, as FakeSystem.add_program() takes it.
        """
        return f"case $1 in\n    -pm) exit {self.pm} ;;\nesac\n"


def smi_call(arguments):
    """Gives a call of nvidia-smi, as the fake programs record it.

    It is needed for the calls of step 5. It is used by model_run() and the check of Ctrl+C in
    step 5.

    Args:
        arguments: its arguments, as one string.

    Returns:
        A tuple ("nvidia-smi", the arguments as a list).
    """
    return ("nvidia-smi", arguments.split())


# ---- v4's rules for the whole run

@dataclasses.dataclass
class Outcome:
    """What a run does, by v4's rules, as model_run() works it out.

    Attributes:
        events: its messages after "Before".
        failure: its failure, as (code, text), or None when it succeeds.
        registers: the registers its config files hold changed, {(device, register): value}.
        awake: the devices whose power/control it writes.
        calls: the programs it runs, without the sync after a failure.
        record: its lock record's members, without time and uptime.
        modules: the modules the fake modprobe loads.
        replaced: the config files the fake modprobe replaced, {device: bytes}.
    """
    events: list
    failure: tuple
    registers: dict
    awake: list
    calls: list
    record: dict
    modules: list
    replaced: dict


def record_of(system, gen, end, lnkctl2, path=LAPTOP):
    """Gives the lock record of a run that got to step 1, without time and uptime.

    Those two scenario() checks on their own. The members are in the order egpuctl writes them,
    apart from the two of Link Control 2. It is needed for every run that records its end. It is
    used by model_run() and the scenario of a GPU that doesn't answer as NVIDIA's.

    Args:
        system: the FakeSystem.
        gen: the generation locked.
        end: how the run ended, as (code, text).
        lnkctl2: what it wrote to Link Control 2 of the port and the GPU, or None before the
            lock.
        path: the PCI path, from the GPU up.

    Returns:
        The members, as a dict.
    """
    code, text = end
    members = dict(v=1, version=VERSION, gpu=path[0], inode=system.inode(path[0]), port=path[1], gen=gen, clocks=CLOCKS, ok=code == "done", code=code, text=text)
    if lnkctl2 is not None:
        members.update(port_lnkctl2=lnkctl2[0], gpu_lnkctl2=lnkctl2[1])
    return members


def keep_awake_events(system, path, awake):
    """Gives v4's keep_awake() as the run makes it: its warnings.

    It is needed for steps 1 and 4. It is used by model_run().

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        awake: the list to which the devices whose power/control it writes are added.

    Returns:
        A list of warnings.
    """
    events = []
    for device in path + functions_of(system, path[0]):
        control = power_control(system, device)
        if not os.path.exists(control):
            continue
        if os.path.isfile(control) and not os.path.islink(control):
            awake.append(device)
        else:
            events.append(warn(AWAKE_FAILED.replace("$dev", device)))
    for device in path:
        state = os.path.join(system.sys, system.devices[device], "power_state")
        if os.path.exists(state) and file_value(state) != "D0":
            events.append(warn(NOT_D0.replace("$dev", device).replace("$s", file_value(state))))
    return events


def model_run(system, gen=4, path=LAPTOP, unreadable=(), absent=(), read_only=(), at_sync=None, read_only_at_sync=(), changed_at_sync=None, after_lock=None, load=None, smi=Smi(), udevadm=True):
    """Gives what link --lock does on a fake system, by v4's rules.

    At the sync before the retrain the fake journalctl may write registers into config files,
    and put config files on read-only mounts; then H1 may find a failure, or a held signal stop
    the run at the end of step 3. In step 4 the fake modprobe acts as load says. It is needed
    for every scenario of the run, and for the check of the model against this laptop's run. It
    is used by real_run() and those checks.

    Args:
        system: the FakeSystem.
        gen: the generation locked.
        path: the PCI path, from the GPU up.
        unreadable: as Registers takes it.
        absent: as Registers takes it.
        read_only: as Registers takes it.
        at_sync: a function of the system that gives what the fake journalctl writes at the
            sync, {(device, register): value}, or None.
        read_only_at_sync: the devices whose config files turn read-only at the sync.
        changed_at_sync: the failure H1 then finds, or None.
        after_lock: the failure at the end of step 3, for a signal held, or None.
        load: what the fake modprobe does, a Load, or None when it loads nothing.
        smi: what the fake nvidia-smi does, a Smi, or None when it isn't installed.
        udevadm: whether udevadm is installed.

    Returns:
        An Outcome.
    """
    regs = Registers(system, unreadable, absent, read_only)
    events, awake = [], []
    calls = ([SETTLE] if udevadm else []) + block_calls(system)
    gpu, port = path[0], path[1]
    lock = lock_write(gen)
    # What the lock wrote, [port's, GPU's], for the record, once it is written on both.
    lnkctl2 = None
    modules, replaced = [], {}

    def done(failure):
        """Gives the Outcome of the run, ended here.

        It is needed wherever the run ends. It is used at each of those points.

        Args:
            failure: the failure, as (code, text), or None when the run succeeded.

        Returns:
            The Outcome.
        """
        end = failure or ("done", finished(gen))
        return Outcome(events, failure, regs.changed, awake, calls, record_of(system, gen, end, lnkctl2, path), modules, replaced)

    def write(device, notation):
        """Makes a write, and adds its warning to the events when it can't be made.

        It is needed for every write of the run. It is used for each of them.

        Args:
            device: the device's address.
            notation: the write, in setpci's notation.

        Returns:
            Whether it was made.
        """
        made, event = regs.write(device, notation, dry=False)
        if event is not None:
            events.append(event)
        return made

    def aspm_off_links():
        """Makes v4's each_link aspm_off_link: ASPM and L1 substates off on every real link.

        It is needed in step 2, and again in step 4 where the driver turned ASPM on. It is used
        in both.
        """
        for link_port, child in links(system, path):
            devices = functions_of(system, child) + [link_port]
            for device in devices:
                write(device, ASPM_OFF)
            for device in devices:
                if regs.read(device, L1SS) is not None:
                    write(device, L1SS_OFF)

    def at_or_below_gen():
        """Gives the GPU's link speed now, 0 if it can't be read.

        It is needed to check the lock after the retrain and once the driver is loaded. It is
        used there.

        Returns:
            The generation.
        """
        return (regs.read(gpu, LINK_STATUS) or 0) & 0xf

    # 1/5 keep_awake
    events.append(step(1, STEP_AWAKE))
    events.extend(keep_awake_events(system, path, awake))

    # 2/5 each_link aspm_off_link, then each_link report_link
    events.append(step(2, STEP_ASPM))
    aspm_off_links()
    for link_port, child in links(system, path):
        events.append(info(LINK_REPORT.replace('$(aspm_line "$1")', aspm_words(regs.read(link_port, ASPM))).replace('$(aspm_line "$2")', aspm_words(regs.read(child, ASPM))).replace('$(l1ss_line "$2")', l1ss_words(regs.read(child, L1SS))).replace("$1", link_port).replace("$2", child)))

    # 3/5 the lock, the journal synced before the retrain, where the fake journalctl acts, then
    # the retrain and the checks after it
    events.append(step(3, lock_title(gen)))
    for device in (port, gpu):
        if not write(device, lock):
            return done(("write-failed", LNKCTL2_FAILED.replace("$DSP", device)))
    lnkctl2 = [regs.read(port, LNKCTL2), regs.read(gpu, LNKCTL2)]
    if training(regs, port):
        events.append(warn(STILL_TRAINING))
    calls.extend(SYNC)
    for (device, name), value in (at_sync(system) if at_sync else {}).items():
        regs.set(device, name, value)
    regs.read_only |= set(read_only_at_sync)
    if changed_at_sync is not None:
        return done(changed_at_sync)
    if not write(port, RETRAIN):
        return done(("write-failed", RETRAIN_FAILED.replace("$DSP", port)))
    if training(regs, port):
        events.append(warn(TRAINING_TIMEOUT))
    if not alive(system, regs, gpu, port):
        return done(GPU_LOST)
    if at_or_below_gen() > gen:
        return done(("lock-not-taken", LOCK_NOT_TAKEN.replace('$(gen_name "$cur")', speed(at_or_below_gen()))))
    if at_or_below_gen() < gen:
        events.append(warn(BELOW_GEN.replace('$(gen_name "$cur")', speed(at_or_below_gen())).replace('$(gen_name "$gen")', speed(gen))))
    events.extend(state_lines(regs, path))
    if after_lock is not None:
        return done(after_lock)

    # 4/5 the journal synced, then the modules, where the fake modprobe acts as the driver
    events.append(step(4, STEP_DRIVER))
    calls.extend(SYNC)
    calls.append(("modprobe", [IGNORE_INSTALL, MODULES[0], NVIDIA_PARAMETER]))
    said = load.output.rstrip("\n") if load is not None else ""
    if load is None or MODULES[0] in load.fails:
        if said:
            events.append(warn(said))
        return done(LOAD_FAILED)
    modules.append(MODULES[0])
    for (device, name), value in (load.at_load(system) if load.at_load else {}).items():
        regs.set(device, name, value)
    for device, (data, lost) in (of(load.replace, system) or {}).items():
        regs.replace(device, lost)
        replaced[device] = data
    for module in MODULES[1:]:
        calls.append(("modprobe", [IGNORE_INSTALL, module]))
        if module in load.fails:
            if said:
                events.append(warn(said))
            events.append(warn(MODULE_FAILED.replace("$m", module)))
        else:
            modules.append(module)
    if udevadm:
        calls.append(SETTLE_AFTER_LOAD)
    if load.changed is not None:
        return done(load.changed)
    events.extend(keep_awake_events(system, path, awake))
    for i, device in enumerate((port, gpu)):
        value = regs.read(device, LNKCTL2)
        if value is None:
            events.append(warn(LNKCTL2_UNREADABLE.replace("$dev", device)))
        elif value & int(LOCK_MASK, 16) != LOCK_BITS | gen:
            events.append(warn(LNKCTL2_CHANGED.replace("$dev", device)))
            if write(device, lock):
                lnkctl2[i] = regs.read(device, LNKCTL2)
    for device in (port, gpu):
        value = regs.read(device, ASPM)
        if value is not None and value & 3:
            events.append(warn(ASPM_BACK.replace("$dev", device)))
            aspm_off_links()
            break
    if not alive(system, regs, gpu, port):
        return done(GPU_LOST_AFTER_LOAD)
    if at_or_below_gen() > gen:
        events.append(warn(ABOVE_LOCK.replace('$(gen_name "$cur")', speed(at_or_below_gen()))))
    events.extend(state_lines(regs, path))
    if load.interrupted is not None:
        return done(interrupted_loaded(load.interrupted))

    # 5/5 persistence mode through nvidia-smi; the clocks stay at driver defaults
    events.append(step(5, STEP_CLOCKS.replace("$clocks", CLOCKS)))
    if smi is None:
        events.append(warn(SMI_MISSING))
    else:
        calls.append(smi_call(PERSISTENCE))
        if smi.pm:
            events.append(warn(PM_FAILED))
        events.append(info(DEFAULT_CLOCKS))
    events.append(info(finished(gen)))
    calls.extend(SYNC)
    return done(None)


def changed_files(system, registers, awake, replaced=None, modules=()):
    """Gives what a run leaves in the fake system's files.

    The config files hold the registers written into them, those the fake modprobe replaced
    starting from their new bytes; power/control of each device kept awake holds "on", as v4's
    echo on leaves it; and each module loaded has its folder in /sys/module. It is needed to
    check every file after a run. It is used by real_run() and the check of the model against
    this laptop's run.

    Args:
        system: the FakeSystem.
        registers: the registers changed, {(device, register): value}.
        awake: the devices whose power/control the run writes.
        replaced: the config files the fake modprobe replaced, {device: bytes}, or None.
        modules: the modules loaded.

    Returns:
        A dict {path: bytes, or the state of a path that is new}.
    """
    files = {}
    for device, data in (replaced or {}).items():
        files[system.config_path(device)] = bytearray(data)
    for (device, name), value in registers.items():
        path = system.config_path(device)
        if path not in files:
            with open(path, "rb") as f:
                files[path] = bytearray(f.read())
        offset, width = fakesys.register_at(files[path], name)
        files[path][offset:offset + width] = value.to_bytes(width, "little")
    for device in awake:
        files[power_control(system, device)] = bytearray(b"on\n")
    found = {path: bytes(data) for path, data in files.items()}
    for module in modules:
        found[os.path.join(system.sys, "module", module)] = ("other", stat.S_IFDIR | 0o755)
    return found


def dry_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), **model):
    """Gives the events of a dry run that passes every check, as scenario() takes them.

    It is needed for every scenario of the plan. It is used for each of them.

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        warnings: the checks' warnings.
        **model: plan()'s other arguments.

    Returns:
        A function of the system and whether it is a plan, which gives the events.
    """
    def events(system, dry):
        """Gives the plan's events on a fake system: the checks, the state before, the steps.

        It is needed as the function dry_run() gives. It is used once per run.

        Args:
            system: the FakeSystem.
            dry: whether it is a plan, as scenario() tells.

        Returns:
            The events.
        """
        planned, _ = plan(system, path=path, **model)
        return (checks(path, functions, dry, warnings) + before(system, path, dry, model.get("unreadable", ())) + planned)
    return events


def real_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), gen=4, load=None, smi=Smi(), udevadm=True, **model):
    """Gives scenario()'s arguments for link --lock that passes every check.

    The fake modprobe, nvidia-smi and udevadm are as given, and what the run must do is what
    model_run() says. It is needed for every scenario of the run. It is used for each of them,
    as scenario(..., **real_run()).

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        warnings: the checks' warnings.
        gen: the generation locked.
        load: what the fake modprobe does, a Load, or None when it loads nothing.
        smi: what the fake nvidia-smi does, a Smi, or None when it isn't installed.
        udevadm: whether udevadm is installed.
        **model: model_run()'s other arguments.

    Returns:
        A dict of scenario()'s arguments: events, fails, done, changes, calls, record, setup and
        modes.
    """
    def outcome(system):
        """Gives what the run does on a fake system, by model_run().

        It is needed by the functions real_run() gives. It is used by each of them.

        Args:
            system: the FakeSystem.

        Returns:
            The Outcome.
        """
        return model_run(system, gen=gen, path=path, load=load, smi=smi, udevadm=udevadm, **model)

    def setup(system):
        """Puts the fake modprobe, nvidia-smi and udevadm in place on a fake system.

        It is needed as scenario()'s setup. It is used once per run.

        Args:
            system: the FakeSystem.
        """
        if load is not None:
            system.add_program("modprobe", load.fake(system))
        system.add_program("nvidia-smi", smi.fake() if smi else None, installed=smi is not None)
        if not udevadm:
            system.add_program("udevadm", installed=False)

    def events(system, dry):
        """Gives the run's events on a fake system: the checks, the state before, the steps.

        It is needed as scenario()'s events. It is used once per run.

        Args:
            system: the FakeSystem.
            dry: whether it is a plan, never here.

        Returns:
            The events.
        """
        return (checks(path, functions, False, warnings) + before(system, path, False, model.get("unreadable", ())) + outcome(system).events)

    def changes(system):
        """Gives what the run changes in the fake system's files.

        It is needed as scenario()'s changes. It is used once per run.

        Args:
            system: the FakeSystem.

        Returns:
            A dict, as changed_files() gives it.
        """
        found = outcome(system)
        return changed_files(system, found.registers, found.awake, found.replaced, found.modules)

    return dict(events=events, fails=lambda system: outcome(system).failure, done=finished(gen), changes=changes, calls=lambda system: outcome(system).calls, record=lambda system: outcome(system).record, setup=setup, modes=(False,))


# ---- the fake system: hooks in the fake programs, and egpuctl's mounts

def at_sync(script):
    """Gives a fake journalctl that runs a script at each journalctl --sync.

    egpuctl waits for it: first at the sync right before the retrain (R4), then at the next
    ones. It is needed to change the fake system in the middle of the lock. It is used by the
    scenarios that do.

    Args:
        script: the bash to run.

    Returns:
        The fake's script.
    """
    return f'[[ ${{1-}} == --sync ]] || exit 0\n{script}'


def config_file(address):
    """Gives the config file of a device, as the test's namespace has it.

    It is needed by the fake programs' scripts. It is used by them.

    Args:
        address: the device's address.

    Returns:
        The path.
    """
    return f"/sys/bus/pci/devices/{address}/config"


def poke(system, registers):
    """Gives bash that writes registers into the config files.

    It is needed for the fake programs that act as the hardware or the driver. It is used by
    writes_at_sync() and Load.

    Args:
        system: the FakeSystem.
        registers: the registers, {(device, register): value}.

    Returns:
        The bash, one line per register.
    """
    lines = []
    for (device, name), value in registers.items():
        with open(system.config_path(device), "rb") as f:
            offset, width = fakesys.register_at(f.read(), name)
        data = "".join(f"\\x{byte:02x}" for byte in value.to_bytes(width, "little"))
        lines.append(f"printf '{data}' | dd of={config_file(device)} bs=1 seek={offset} conv=notrunc status=none\n")
    return "".join(lines)


def writes_at_sync(changes):
    """Gives a build of this laptop whose fake journalctl writes registers at each sync.

    It is needed for the scenarios in which the hardware changes during the lock. It is used for
    each of them.

    Args:
        changes: a function of the system that gives the registers, {(device, register): value}.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as writes_at_sync() was told.

        It is needed as the build writes_at_sync() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system)
        system.add_program("journalctl", at_sync(poke(system, changes(system))))
    return build


def read_only(*addresses):
    """Gives a prefix that runs egpuctl with devices' config files on read-only mounts.

    They read as ever, but a write to them fails, as one the kernel refuses. It is needed for
    the scenarios of writes that fail. It is used as scenario()'s prefix.

    Args:
        *addresses: the devices' addresses.

    Returns:
        The prefix, as a tuple of a program and its arguments.
    """
    configs = " ".join(config_file(address) for address in addresses)
    return (
        "/usr/bin/bash",
        "-c",
        f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"',
        "read-only",
    )


# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited.
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")

# Runs it so, then with SIGHUP ignored, as nohup does it.
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")

# ---- the scenarios

# The runs after which the fake system wasn't as expected.
changed = []

# The number of runs whose files were checked.
scenarios = 0


def everything(system):
    """Gives every file of the fake system, with its kind, permissions and data.

    The programs' calls are left out, and /run/mount, where mount keeps notes of its own
    (libmount's utab). It is needed so that a run's files are compared, every one of them. It is
    used before and after each run.

    Args:
        system: the FakeSystem.

    Returns:
        A dict {path: state}, a state ("file", mode, bytes), ("link", target) or ("other", mode).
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


def run_folder(system):
    """Gives the path of /run/egpuctl in the fake system.

    It is needed for the run lock and the lock record. It is used throughout.

    Args:
        system: the FakeSystem.

    Returns:
        The path.
    """
    return os.path.join(system.run, "egpuctl")


def record_path(system):
    """Gives the path of the lock record in the fake system.

    It is needed for every check of the record. It is used throughout.

    Args:
        system: the FakeSystem.

    Returns:
        The path.
    """
    return os.path.join(run_folder(system), "state.json")


def lock_files(system):
    """Gives the run lock as egpuctl leaves it in the fake /run.

    Its folder is root's and readable by all, with the lock file in it, empty and root's alone.
    It is needed for every run that takes the lock. It is used by expected_files().

    Args:
        system: the FakeSystem.

    Returns:
        A dict {path: state}.
    """
    return {
        run_folder(system): ("other", stat.S_IFDIR | 0o755),
        os.path.join(run_folder(system), "lock"): ("file", stat.S_IFREG | 0o600, b""),
    }


def expected_files(system, snapshot, changes, locks):
    """Gives every file of the fake system as a run must leave it.

    It is needed for every check of the files after a run. It is used by scenario() and the
    checks that run egpuctl themselves.

    Args:
        system: the FakeSystem.
        snapshot: every file before the run, as everything() gives them.
        changes: what the run changes, {path: bytes, or the state of a new path}.
        locks: whether the run takes the run lock.

    Returns:
        A dict {path: state}.
    """
    after = dict(snapshot)
    for path, state in changes.items():
        if isinstance(state, bytes):
            kind, mode, _ = snapshot[path]
            state = (kind, mode, state)
        after[path] = state
    if locks:
        after.update(lock_files(system))
    return after


def clocks_now():
    """Gives the two clocks the lock record has: Unix time, and the time since boot.

    It is needed to check that the record's times are within the run. It is used as a run
    starts and as it ends.

    Returns:
        A tuple (Unix time, time since boot), in seconds.
    """
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


def record_state(got, want, started, ended):
    """Gives the state the lock record's file must be in.

    It must be a file root's and readable by all: one line with the wanted members in egpuctl's
    order, and a time and an uptime of the run. Those come from the file got, if they lie
    within the run; if not, the state given doesn't match it. It is needed for every run that
    writes a record. It is used by scenario() and the check of R2.

    Args:
        got: the file's state, as everything() gives it, or None.
        want: the members it must have, without time and uptime.
        started: clocks_now() as the run started.
        ended: clocks_now() as it ended.

    Returns:
        The state, as everything() gives it.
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
    members = dict(v=want["v"], version=want["version"], **when)
    members.update((key, value) for key, value in want.items() if key not in ("v", "version"))
    return (
        "file",
        stat.S_IFREG | 0o644,
        (json.dumps(members, separators=(",", ":")) + "\n").encode(),
    )


def scenario(name, build, events, fails=None, done=None, args=("4",), modes=(True, False), calls=checks_calls, prefix=(), changes=None, outputs=(False, True), restore=None, seconds=None, setup=None, locks=True, record=None):
    """Runs link --plan lock and link --lock on a fake system, and checks all they did.

    Each mode runs on the terminal and with --json, each on a fresh system. The output, the
    journal and the programs called must be what is expected: the events, then the failure, or
    the result of a run that succeeds, or a plan's end; the programs, then the journal's sync
    after a failure. Afterwards every file of the fake system must be as it was, but for what
    link --lock writes, the run lock in /run/egpuctl, and the lock record. It is needed for
    every scenario of link --lock and its plan. It is used for each of them.

    Args:
        name: the scenario's name, in the check's line.
        build: a function that builds the fake system on the FakeSystem it is given.
        events: a function of the system and whether it is a plan, which gives the messages.
        fails: the failure, as (result code, message), or a function of the system that gives
            it, or None.
        done: the text of a run that succeeds, or None.
        args: GEN and any options.
        modes: which to run: True for the plan, False for the lock.
        calls: the programs called, or a function of the system that gives them; by default
            those of the checks (checks_calls()).
        prefix: what goes before egpuctl's own command.
        changes: a function of the system that gives what link --lock writes, {path: bytes, or
            the state of a new path}, or None.
        outputs: which to run: False for the terminal, True for --json.
        restore: a function of the system that first undoes what a fake program moved, or None.
        seconds: the shortest and the longest time a run may take, or None.
        setup: a function of the system run after build, or None.
        locks: whether the run takes the run lock; not when it stops before it.
        record: a function of the system that gives the lock record's members, without time
            and uptime, if a run writes one; or None.
    """
    global scenarios
    for dry in modes:
        for json_mode in outputs:
            with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
                system = fakesys.FakeSystem(os.path.join(folder, "root"))
                build(system)
                if setup is not None:
                    setup(system)
                want = events(system, dry)
                failure = fails(system) if callable(fails) else fails
                called = calls(system) if callable(calls) else list(calls)
                want_record = record(system) if record is not None and not dry else None
                snapshot = everything(system)
                after = (snapshot if dry else expected_files(system, snapshot, changes(system) if changes else {}, locks))
                label = f"{name}{', --plan' if dry else ''}{', --json' if json_mode else ''}"
                out, err, journal = expected(want, json_mode, failure, None if dry or failure else done)
                command = ([*prefix, egpuctl, "link", *(["--plan", "lock"] if dry else ["--lock"]), *args] + (["--json"] if json_mode else []))
                start, started = time.monotonic(), clocks_now()
                check(label, command, 1 if failure else 0, out, err, journal, root=system.root, calls=called + (SYNC if failure else []))
                took, ended = time.monotonic() - start, clocks_now()
                if restore is not None:
                    restore(system)
                now = everything(system)
                if want_record is not None:
                    after[record_path(system)] = record_state(now.get(record_path(system)), want_record, started, ended)
                scenarios += 1
                if now != after:
                    paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys() if now.get(p) != after.get(p))
                    changed.append(f"{label}: {', '.join(paths[:4])}")
                if seconds is not None:
                    if seconds[0] <= took <= seconds[1]:
                        ok(f"{label}: took {took:.1f} s, {seconds[0]:.1f} to {seconds[1]:.1f}")
                    else:
                        fail(f"{label}: took {took:.1f} s, not {seconds[0]:.1f} to {seconds[1]:.1f}")


def first_step(system, dry):
    """Gives only the checks' step title, for a run that stops at its first checks.

    It is needed as scenario()'s events for those runs. It is used for each of them.

    Args:
        system: the FakeSystem.
        dry: whether it is a plan.

    Returns:
        The events.
    """
    return [step(0, STEP_CHECKS + (DRY if dry else ""))]


def nothing(system, dry):
    """Gives no events, for a run that v4's preflight stops.

    It is needed as scenario()'s events for those runs. It is used for each of them.

    Args:
        system: the FakeSystem.
        dry: whether it is a plan.

    Returns:
        An empty list.
    """
    return []


def laptop_with(**changes):
    """Gives a build of this laptop with some of its devices' register fields changed.

    It is needed for the scenarios whose devices differ from this laptop's. It is used for each
    of them.

    Args:
        **changes: for each device's address, a dict {field: value}, as FakeSystem.set_pcie()
            takes them.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as laptop_with() was told.

        It is needed as the build laptop_with() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system)
        for address, fields in changes.items():
            system.set_pcie(address, **fields)
    return build


def then(*builds):
    """Gives a build that runs builds one after another.

    It is needed for the systems that differ in more than one way. It is used for each of them.

    Args:
        *builds: the builds, each a function that builds on the FakeSystem it is given.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Runs the builds then() was given on a fake system, in order.

        It is needed as the build then() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        for each in builds:
            each(system)
    return build


print("== the command line: v4's messages, before anything is read or run (S3)")
# link's help, which a mistake in its arguments prints before the failure.
help_link = run([egpuctl, "link", "help"])[1]
for args, message in (
    (["link", "--lock"], GEN_MESSAGE),
    (["link", "--lock", "5"], GEN_MESSAGE),
    (["link", "--plan", "lock", "0"], GEN_MESSAGE),
    (["link", "--lock", "4", "none"], "egpuctl link doesn't take 'none'"),
    (["link", "--lock", "4", "extra"], "egpuctl link doesn't take 'extra'"),
    (["link", "--plan", "lock", "4", "--force", "--force"], "--force is given twice"),
):
    check(" ".join(args), [egpuctl] + args, 1, err=help_link + f"\n[X] {message}\n".encode(), journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)
for args, message in (
    (["link", "--lock", "fast", "--json"], GEN_MESSAGE),
    (["link", "--json", "--lock", "4", "--gpu", "03:00.0"], "--gpu needs a full PCI address, such as 0000:03:00.0"),
):
    check(" ".join(args), [egpuctl] + args, 1, result(False, "bad-arguments", message), journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)

print("== v4's preflight: root, then kernel lockdown; nothing runs before them, nor the lock")
scenario("not root", fakesys.laptop, nothing, fails=NOT_ROOT, calls=(), prefix=AS_USER, locks=False)
for mode in ("integrity", "confidentiality"):
    def locked_down(system, mode=mode):
        """Builds this laptop with kernel lockdown on, in a mode.

        It is needed for v4's preflight, which stops at either mode. It is used for both.

        Args:
            system: the FakeSystem to build on.
            mode: the lockdown's mode.
        """
        fakesys.laptop(system)
        system.set_lockdown(mode)
    scenario(f"lockdown {mode}", locked_down, nothing, fails=LOCKDOWN, calls=(), locks=False)

print("== udevadm settle, as v4 runs it before the checks")
scenario("udevadm missing: nothing runs, as in v4", lambda s: (fakesys.laptop(s), s.add_program("udevadm", installed=False)), dry_run(udevadm=False), modes=(True,))
scenario("udevadm settle fails: the run goes on, as in v4", lambda s: (fakesys.laptop(s), s.add_program("udevadm", "exit 1")), dry_run(), modes=(True,))

print("== the driver loaded already: v4's three explanations, and when it loaded; the lock record stays as it was")


def loaded(text, seconds=fakesys.DRIVER_LOADED_AT):
    """Gives v4's failure for a driver loaded already, with when it loaded or without it.

    It is needed for each of v4's explanations. It is used by their scenarios.

    Args:
        text: the explanation, with ${when} where the time goes.
        seconds: when the driver loaded, in seconds after boot, or None when the kernel log
            doesn't say.

    Returns:
        The failure, as (result code, message).
    """
    when = "" if seconds is None else WHEN.replace("${t}", str(int(seconds)))
    return ("driver-already-loaded", text.replace("${when}", when))


def driver_loaded(block=True, blacklist=True, box=True, kernel_log=None):
    """Gives a build of this laptop with the driver loaded already.

    It is needed for v4's explanations, and for the driver's time in the kernel log. It is used
    by their scenarios.

    Args:
        block: whether the block file is in place.
        blacklist: whether the boot blacklist is on the kernel command line.
        box: whether the box is plugged in.
        kernel_log: the kernel log's text, or None for the fake system's own.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as driver_loaded() was told.

        It is needed as the build driver_loaded() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system, box=box, driver=True)
        if not block:
            system.set_block_file(None)
        if not blacklist:
            system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")
        if kernel_log is not None:
            system.set_kernel_log(kernel_log)
    return build


# The kernel log of this laptop's boot, without the driver's line.
BOOT = fakesys.kernel_log(*fakesys.BOOT_LOG)

# The calls of a run that stops before the block's check.
EARLY = (SETTLE,)
scenario("both blocks in place", driver_loaded(), first_step, fails=loaded(LOADED))
scenario("no block file", driver_loaded(block=False), first_step, fails=loaded(LOADED_NO_BLOCK))
scenario("no boot blacklist", driver_loaded(blacklist=False), first_step, fails=loaded(LOADED_NO_BLACKLIST), calls=EARLY)
scenario("neither", driver_loaded(block=False, blacklist=False), first_step, fails=loaded(LOADED_NO_BLOCK))
scenario("no box: the driver comes first, as in v4", driver_loaded(box=False), first_step, fails=loaded(LOADED))
scenario("a lock recorded already: the record stays as it was", then(driver_loaded(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), first_step, fails=loaded(LOADED), modes=(False,))
for name, log, seconds in (
    ("the kernel log doesn't say", BOOT, None),
    ("an empty kernel log", "", None),
    ("the text in a dictionary line only", BOOT + f" X={fakesys.NVRM}\n", None),
    ("the text in a line that isn't a record", BOOT + f"{fakesys.NVRM}\n", None),
    ("the first of two records", fakesys.kernel_log(*fakesys.BOOT_LOG, (12.5, fakesys.NVRM), (754.2, fakesys.NVRM)), 12.5),
    ("a record with a caller field", BOOT + f"6,9,754123456,-,caller=T512;{fakesys.NVRM}\n", 754),
    ("no line break at the end", BOOT + f"6,9,99000001,-;{fakesys.NVRM}", 99),
):
    scenario(f"the driver's time: {name}", driver_loaded(kernel_log=log), first_step, fails=loaded(LOADED, seconds), modes=(True,))


def kernel_log_fifo(system):
    """Builds this laptop, the driver loaded, whose /dev/kmsg is a FIFO.

    egpuctl doesn't read a FIFO, so it mustn't hang on it. It is needed for that scenario. It is
    used once.

    Args:
        system: the FakeSystem to build on.
    """
    driver_loaded()(system)
    system.set_kernel_log(None)
    os.mkfifo(system.path("/dev/kmsg"))


scenario("the driver's time: the kernel log is a FIFO", kernel_log_fifo, first_step, fails=loaded(LOADED, None), modes=(True,))

print("== no eGPU, as v4's discover()")


def second_gpu(system):
    """Builds this laptop with a second NVIDIA GPU, below another of the switch's ports.

    It is needed for the scenarios of several GPUs. It is used for each of them.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


scenario("no box", lambda s: fakesys.laptop(s, box=False), first_step, fails=NO_GPU, calls=EARLY)
scenario("several GPUs", second_gpu, first_step, fails=SEVERAL, calls=EARLY)
scenario("several GPUs, --gpu picks one", second_gpu, dry_run(), args=("4", "--gpu", GPU), modes=(True,))
scenario("--gpu not on the bus", fakesys.laptop, first_step, fails=("gpu-not-found", NOT_FOUND.replace("$GPU", "0000:05:00.0")), args=("4", "--gpu", "0000:05:00.0"), calls=EARLY)

print("== the GPU bound to a driver, and the port above it")


def bound(driver):
    """Gives a build of this laptop whose GPU is bound to a driver.

    It is needed for v4's failure for a bound GPU. It is used by its scenarios.

    Args:
        driver: the driver's name.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as bound() was told.

        It is needed as the build bound() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system)
        system.bind(GPU, driver)
    return build


scenario("bound to vfio-pci", bound("vfio-pci"), first_step, fails=("gpu-bound", BOUND.replace("$drv", "vfio-pci")), calls=EARLY)
scenario("bound to a driver with control codes in its name", bound("bad\x1b[31mname"), first_step, fails=("gpu-bound", BOUND.replace("$drv", "bad?[31mname")), calls=EARLY)


def port_silent(system):
    """Builds this laptop whose port above the GPU reads as all ones.

    It is needed for v4's failure for a port it can't read. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the port reads as all ones", port_silent, first_step, fails=("port-unreadable", PORT_UNREADABLE.replace("$DSP", PORT)), calls=EARLY)

# A GPU in a slot below a root port, as in a desktop, with no switch above it: its two
# functions.
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"

# The desktop's PCI path, from the GPU up.
DESKTOP = [DESKTOP_GPU, ROOT_PORT]


def desktop(system):
    """Builds a desktop: a GPU in a slot right below a root port, with no switch above it.

    It is needed for v4's failure for a port that isn't an eGPU's, and --force. It is used for
    those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


scenario("a root port above the GPU", desktop, first_step, fails=("not-switch-port", NOT_SWITCH.replace("$DSP", ROOT_PORT).replace('$(type_name "$pt")', "root port")), calls=EARLY)
scenario("a root port above the GPU, --force", desktop, dry_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]), args=("4", "--force"), modes=(True,))

print("== USB4 low-power states and the block file: v4's warnings")
scenario("CLx on", lambda s: fakesys.laptop(s, clx=True), dry_run(warnings=(CLX,)), modes=(True,))
scenario("no block file", lambda s: (fakesys.laptop(s), s.set_block_file(None)), dry_run(warnings=(NOT_BLOCKED,)), modes=(True,))
scenario("CLx on and no block file", lambda s: (fakesys.laptop(s, clx=True), s.set_block_file(None)), dry_run(warnings=(CLX, NOT_BLOCKED)), modes=(True,))

print("== whether the block works, as modprobe --show-depends tells it: a warning in the checks, and a fourth explanation when the driver is loaded")
# The warning when the block doesn't work.
SKIPPED = "The block doesn't work: 'modprobe nvidia' would load nvidia, as modprobe --show-depends shows"

# The warning after it, which says how to fix the block.
FIX = "'sudo egpuctl system --prepare', then a reboot, should fix it: it writes /etc/modprobe.d/egpu-linklock.conf as v4 did, and /etc/modprobe.d/egpuctl-softdep.conf, without which modprobe skips the install line of a module with a softdep"

# The warning when the check fails.
UNCHECKED = "Could not check the block: 'modprobe --show-depends nvidia' exited with 1"

# The fourth explanation for a driver loaded already: the block doesn't work.
LOADED_SKIPPED = (
    "The NVIDIA driver is already loaded${when}, so the link can't be changed safely.\n"
    "    Both blocks are in place, but modprobe gets past the block for apps (see above), so\n"
    "    the driver may have loaded on its own. Fix the block as said above, then reboot."
)

# The calls of a check that stops at nvidia.
FIRST_CHECK = [SETTLE, SHOW[0]]


def driver_620(softdep=False):
    """Gives a change to the NVIDIA driver 620's softdeps, which make modprobe skip the block.

    It is needed for the scenarios in which the block doesn't work. It is used for each of
    them.

    Args:
        softdep: whether the softdep file is in place, which makes the block work again.

    Returns:
        A function that changes the FakeSystem it is given.
    """
    def build(system):
        """Puts the driver 620's softdeps on a fake system, as driver_620() was told.

        It is needed as the change driver_620() gives. It is used once per run.

        Args:
            system: the FakeSystem to change.
        """
        system.set_driver_620()
        if softdep:
            system.set_softdep_file(fakesys.SOFTDEP)
    return build


def failing_check(system):
    """Makes the fake modprobe's --show-depends fail.

    It is needed for the scenarios in which the block can't be checked. It is used for each of
    them.

    Args:
        system: the FakeSystem to change.
    """
    system.set_show_depends("exit 1\n")


scenario("the driver 620's softdeps: the block doesn't work, a warning", then(fakesys.laptop, driver_620()), dry_run(warnings=(SKIPPED, FIX)), modes=(True,), calls=FIRST_CHECK)
scenario("the driver 620's softdeps and the softdep file: it works, nothing said", then(fakesys.laptop, driver_620(softdep=True)), dry_run(), modes=(True,))
scenario("CLx on, and the check fails: both warnings, in v4's order", then(lambda s: fakesys.laptop(s, clx=True), failing_check), dry_run(warnings=(CLX, UNCHECKED)), modes=(True,), calls=FIRST_CHECK)
scenario("the driver loaded, both blocks in place, but the driver 620's softdeps: the fourth explanation", then(driver_loaded(), driver_620()), lambda s, dry: first_step(s, dry) + [warn(SKIPPED), warn(FIX)], fails=loaded(LOADED_SKIPPED), calls=FIRST_CHECK)
scenario("the driver loaded, and the check fails: its warning, then v4's third explanation", then(driver_loaded(), failing_check), lambda s, dry: first_step(s, dry) + [warn(UNCHECKED)], fails=loaded(LOADED), calls=FIRST_CHECK, modes=(True,))

print("== GEN above what the link supports")
scenario("GEN 4 on a port of Gen3", laptop_with(**{PORT: dict(max_speed=3, speed=3)}), lambda s, dry: checks(dry=dry), fails=("gen-too-high", GEN_TOO_HIGH.replace("$gen", "4")))
scenario("GEN 3 on a port of Gen3", laptop_with(**{PORT: dict(max_speed=3, speed=3)}), dry_run(gen=3), args=("3",), modes=(True,))


def gpu_silent(system):
    """Builds this laptop whose GPU reads as all ones.

    Its speed then reads as 0, as in v4. It is needed for GEN above that. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the GPU reads as all ones: its speed is 0, as in v4", gpu_silent, lambda s, dry: checks(dry=dry), fails=("gen-too-high", GEN_TOO_HIGH.replace("$gen", "1")), args=("1",))

print("== H1: the target checked again before the first write")


def gpu_not_nvidia(system):
    """Builds this laptop whose GPU's config space says it isn't NVIDIA's, though sysfs does.

    It is needed for H1's check before the first write. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.patch_config(GPU, fakesys.VENDOR_ID, 2, 0x1234)


scenario("the GPU doesn't answer as NVIDIA's: nothing is written, and the run is recorded", gpu_not_nvidia, lambda s, dry: (checks(dry=dry) + before(s, dry=dry) + [step(1, STEP_AWAKE + (DRY if dry else ""))]), fails=GPU_SILENT, record=lambda s: record_of(s, 4, GPU_SILENT, None))

# ---- systems for the dry run and the run


def power_controls(system):
    """Builds this laptop with power/control on already, missing, and odd.

    It is needed for step 1's writes and their plan. It is used for both.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")


def audio_silent(system):
    """Builds this laptop whose GPU audio function reads as all ones.

    It is needed for a function that doesn't answer. It is used for the plan and the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE)


def audio_without_pcie(system):
    """Builds this laptop whose GPU audio function has no PCI Express capability.

    It is needed for a function without the registers v4 writes. It is used for the plan and
    the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, fakesys.config_space(NVIDIA, 0x22eb, AUDIO).data)


def port_capability_at_end(system):
    """Builds this laptop whose port has its PCI Express capability near the end of its part.

    Link Control, Link Status and Link Control 2 then lie past it: they can't be read, but its
    type and speed can. It is needed for v4's failure at the port's Link Control 2. It is used
    for the plan and the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(PORT, fakesys.config_space(fakesys.INTEL, 0x5786, BRIDGE, system.pcie[PORT], exp_at=0xf0).data)


def gpu_lnkctl2_absent_after_checks(system):
    """Builds this laptop whose GPU has only its Link Control 2 past the end of its part.

    The run stops at it. It is needed for v4's failure at the GPU's Link Control 2. It is used
    for the plan and the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_config(GPU, fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU], exp_at=0xd0).data)


# Every register v4's rules read, by setpci's names.
EVERY_REGISTER = ("CAP_EXP+02.w", "CAP_EXP+0c.l", ASPM, LINK_STATUS, LNKCTL2, L1SS)

# The registers that can't be read when the GPU audio function doesn't answer.
AUDIO_SILENT = {(GPU_AUDIO, r) for r in EVERY_REGISTER}

# Those that can't be read when the port's capability is near the end of its part.
PORT_CUT = {(PORT, ASPM), (PORT, LINK_STATUS), (PORT, LNKCTL2)}

# Those that can't be read when the GPU's Link Control 2 is past the end of its part.
GPU_CUT = {(GPU, LNKCTL2)}

# ASPM on in every device on the path and every function of the GPU.
ASPM_ON = {
    PORT: dict(aspm=2),
    GPU: dict(aspm=3),
    GPU_AUDIO: dict(aspm=2),
    SWITCH: dict(aspm=1),
    ROOT_PORT: dict(aspm=2),
}

# L1 PM Substates Control 1 of each device, some with enable bits set.
L1SS_ON = {
    GPU: dict(l1ss=0x4000000f),
    GPU_AUDIO: dict(l1ss=0x5),
    PORT: dict(l1ss=0x0),
    ROOT_PORT: dict(l1ss=0x3),
}

# Link Control 2 of the port and the GPU as a lock leaves it.
LOCKED = {PORT: dict(target=4, autonomous=False), GPU: dict(target=4, autonomous=False)}

print("== link --plan lock, the dry run: each write of v4's five steps, from the registers by v4's rules")
# The model above, against the plan for this laptop written out by hand.
LAPTOP_PLAN = [
    "Would write 0000:03:00.0 power/control=on: auto -> on",
    "Would write 0000:02:00.0 power/control=on: auto -> on",
    "Would write 0000:01:00.0 power/control=on: auto -> on",
    "Would write 0000:00:01.1 power/control=on: auto -> on",
    "Would write 0000:03:00.0 power/control=on: on -> on (no change)",
    "Would write 0000:03:00.1 power/control=on: auto -> on",
    "Would write 0000:03:00.0 CAP_EXP+10.w=0000:0003: 0040 -> 0040 (no change)",
    "Would write 0000:03:00.1 CAP_EXP+10.w=0000:0003: 0040 -> 0040 (no change)",
    "Would write 0000:02:00.0 CAP_EXP+10.w=0000:0003: 0040 -> 0040 (no change)",
    "Would write 0000:01:00.0 CAP_EXP+10.w=0000:0003: 0040 -> 0040 (no change)",
    "Would write 0000:00:01.1 CAP_EXP+10.w=0000:0003: 0040 -> 0040 (no change)",
    "Would write 0000:02:00.0 CAP_EXP+30.w=0024:002f: 0004 -> 0024",
    "Would write 0000:03:00.0 CAP_EXP+30.w=0024:002f: 0005 -> 0024",
    "Would write 0000:02:00.0 CAP_EXP+10.w=0020:0020: 0040 -> 0060",
    "Would then wait for the link to train and check that the GPU answers, at 16GT/s (Gen4) or below",
    "Would run modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00",
    "Would run modprobe --ignore-install nvidia_modeset",
    "Would run modprobe --ignore-install nvidia_drm",
    "Would run modprobe --ignore-install nvidia_uvm",
    "Would run udevadm settle --timeout=30",
    CHECK_DRIVER,
    "Would run nvidia-smi -pm 1",
    "Would leave clocks and power at driver defaults",
    "Would record how the run ended in /run/egpuctl/state.json",
]
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    laptop_system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    modelled = [what[0] for kind, *what in plan(laptop_system)[0] if kind == "info"]
if modelled == LAPTOP_PLAN:
    ok(f"the model of v4's rules gives this laptop's plan, as written out: {len(modelled)} lines")
else:
    fail("the model of v4's rules for this laptop", "\n".join(f"got  {g!r}\nwant {w!r}" for g, w in zip(modelled, LAPTOP_PLAN) if g != w))

for gen in (4, 1, 2, 3):
    scenario(f"this laptop, GEN {gen}", fakesys.laptop, dry_run(gen=gen), args=(str(gen),), modes=(True,))
scenario("ASPM on everywhere: the retrain starts from the port with ASPM off", laptop_with(**ASPM_ON), dry_run(), modes=(True,))
scenario("L1 PM Substates, enabled and not", laptop_with(**L1SS_ON), dry_run(), modes=(True,))
scenario("Link Control 2 locked already, as v4 leaves it", laptop_with(**LOCKED), dry_run(), modes=(True,))
scenario("power/control on already, missing, and odd", power_controls, dry_run(), modes=(True,))
scenario("nvidia-smi not installed", lambda s: (fakesys.laptop(s), s.add_program("nvidia-smi", installed=False)), dry_run(smi=False), modes=(True,))
scenario("a GPU function that doesn't answer: a warning, as in v4, and on", audio_silent, dry_run(unreadable=AUDIO_SILENT), modes=(True,))
scenario("a GPU function without a PCI Express capability", audio_without_pcie, dry_run(absent={GPU_AUDIO}), modes=(True,))
scenario("the port's Link Control 2 can't be read: v4's failure, after a warning", port_capability_at_end, dry_run(unreadable=PORT_CUT), fails=lambda s: plan(s, unreadable=PORT_CUT)[1], modes=(True,))
scenario("the GPU's Link Control 2 can't be read: v4's failure, after a warning", gpu_lnkctl2_absent_after_checks, dry_run(unreadable=GPU_CUT), fails=lambda s: plan(s, unreadable=GPU_CUT)[1], modes=(True,))

print("== link --lock: steps 1 to 3, the lock; the fake modprobe loads nothing")
# The model above, against this laptop's run written out by hand: the lock on the port and the
# GPU, the retrain on the port, each byte that changes, power/control "on" on every device on
# the path and every function of the GPU, in step 1 and again in step 4, the programs called,
# the lines of steps 4 and 5, and the lock record. These are the bytes that change, as (offset,
# before, after).
LAPTOP_BYTES = {PORT: [(0x80, 0x40, 0x60), (0xa0, 0x04, 0x24)], GPU: [(0xa0, 0x05, 0x24)]}

# The devices whose power/control the run writes, in steps 1 and 4 each.
LAPTOP_AWAKE = [GPU, PORT, SWITCH, ROOT_PORT, GPU, GPU_AUDIO]

# The programs called, in order.
LAPTOP_CALLS = [
    ("udevadm", ["settle", "--timeout=10"]),
    # The block's check.
    ("modprobe", ["--show-depends", "nvidia"]),
    ("modprobe", ["--show-depends", "nvidia_modeset"]),
    ("modprobe", ["--show-depends", "nvidia_drm"]),
    ("modprobe", ["--show-depends", "nvidia_uvm"]),
    # The journal synced right before the retrain (R4).
    ("journalctl", ["--sync"]),
    ("sync", []),
    # And before the driver loads (R4).
    ("journalctl", ["--sync"]),
    ("sync", []),
    ("modprobe", ["--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00"]),
    ("modprobe", ["--ignore-install", "nvidia_modeset"]),
    ("modprobe", ["--ignore-install", "nvidia_drm"]),
    ("modprobe", ["--ignore-install", "nvidia_uvm"]),
    ("udevadm", ["settle", "--timeout=30"]),
    ("nvidia-smi", ["-pm", "1"]),
    # And at the end (R4).
    ("journalctl", ["--sync"]),
    ("sync", []),
]

# The state once the link is locked, as step 4 shows it.
LAPTOP_LOCKED = [
    "GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))",
    "0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
    "0000:03:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
]

# The lines of steps 4 and 5.
LAPTOP_END = ([step(4, "Loading the NVIDIA driver with runtime D3 off")] + [info(text) for text in LAPTOP_LOCKED] + [step(5, "Clocks: none"), info("Clocks and power left at driver defaults"), info("Setup finished: Gen4 lock, clocks=none")])

# The lock record, without its inode, time and uptime.
LAPTOP_RECORD = dict(v=1, version="1.0.0-dev", gpu=GPU, port=PORT, gen=4, clocks="none", ok=True, code="done", text="Setup finished: Gen4 lock, clocks=none", port_lnkctl2=0x24, gpu_lnkctl2=0x24)
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    laptop_system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    stops = model_run(laptop_system)
    whole = model_run(laptop_system, load=Load())
    files = changed_files(laptop_system, whole.registers, [])
    modelled = {}
    for device in (PORT, GPU, SWITCH, ROOT_PORT, GPU_AUDIO):
        path = laptop_system.config_path(device)
        with open(path, "rb") as f:
            data = f.read()
        new = files.get(path, data)
        modelled[device] = [(i, a, b) for i, (a, b) in enumerate(zip(data, new)) if a != b]
    modelled = {device: diff for device, diff in modelled.items() if diff}
    record = dict(whole.record)
    inode_right = record.pop("inode") == laptop_system.inode(GPU)

# nvidia's load, the call at which a run stops when the fake modprobe loads nothing.
NVIDIA_LOAD = next(call for call in LAPTOP_CALLS if call[1][:2] == [IGNORE_INSTALL, "nvidia"])
if (stops.failure, stops.calls[-1], stops.awake) == (LOAD_FAILED, NVIDIA_LOAD, LAPTOP_AWAKE):
    ok("the model of v4's rules: with nothing loaded, this laptop's run stops at nvidia's load")
else:
    fail("the model of v4's rules, nothing loaded", f"end {stops.failure}, last call {stops.calls[-1]}, power/control {stops.awake}")

# The modelled run's last events, those of steps 4 and 5.
tail = whole.events[-len(LAPTOP_END):]
if (modelled, whole.awake, whole.calls, whole.failure, whole.modules, tail, record, inode_right) == (LAPTOP_BYTES, LAPTOP_AWAKE * 2, LAPTOP_CALLS, None, MODULES, LAPTOP_END, LAPTOP_RECORD, True):
    ok(f"the model of v4's rules gives this laptop's whole run, as written out: 3 bytes, {len(LAPTOP_AWAKE) * 2} power/control writes, {len(LAPTOP_CALLS)} programs, the lines of steps 4 and 5, and the lock record")
else:
    fail("the model of v4's rules for this laptop's whole run", f"bytes {modelled}, power/control {whole.awake}, calls {whole.calls}, end {whole.failure}, modules {whole.modules}, last lines {tail}, record {record}, inode right {inode_right}")

scenario("this laptop", fakesys.laptop, **real_run())
scenario("GEN 3: the link stays at Gen4, so the lock didn't take", fakesys.laptop, **real_run(gen=3), args=("3",))
scenario("the link trained below GEN: v4's warning", laptop_with(**{GPU: dict(speed=3)}), **real_run())
scenario("ASPM on everywhere: off, then the links say so", laptop_with(**ASPM_ON), **real_run())
scenario("L1 PM Substates, enabled and not: the enable bits off", laptop_with(**L1SS_ON), **real_run())
scenario("Link Control 2 locked already, as v4 leaves it", laptop_with(**LOCKED), **real_run())


def power_control_folder(system):
    """Builds this laptop whose port's power/control is a folder.

    egpuctl may write to it, but not into it. It is needed for v4's warning when a device can't
    be kept awake. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_folder(f"/sys/{system.devices[PORT]}/power/control")


def power_states(system):
    """Builds this laptop with power states but D0 on the path, an odd one, and none.

    It is needed for v4's warnings about power states. It is used for those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, "D3\x1bcold")
    system.set_power_state(PORT, None)


scenario("power/control on already, missing, and odd", power_controls, **real_run())
scenario("power/control a folder: v4's warning", power_control_folder, **real_run())
scenario("power states but D0: v4's warnings", power_states, **real_run())
scenario("a root port above the GPU, --force", desktop, **real_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]), args=("4", "--force"))
scenario("the link keeps training: v4's two warnings, after its waits (R1)", laptop_with(**{PORT: dict(training=True)}), **real_run(), outputs=(False,), seconds=(WAITS, WAITS + 3))

print("== registers that can't be written: a warning, then on, or v4's failure in the lock")
scenario("a GPU function that doesn't answer: a warning, as in v4, and on", audio_silent, **real_run(unreadable=AUDIO_SILENT))
scenario("a GPU function without a PCI Express capability", audio_without_pcie, **real_run(absent={GPU_AUDIO}))
scenario("the port's Link Control 2 can't be read: v4's failure, after a warning", port_capability_at_end, **real_run(unreadable=PORT_CUT))
scenario("the GPU's Link Control 2 can't be read: v4's failure, after a warning", gpu_lnkctl2_absent_after_checks, **real_run(unreadable=GPU_CUT))

print("== writes that fail, as the kernel refuses them: a warning, then on, or v4's failure")


def port_read_only_at_sync(system):
    """Builds this laptop whose port's config file turns read-only at the sync before the retrain.

    It is needed for v4's failure at the retrain. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    config = config_file(PORT)
    system.add_program("journalctl", at_sync(f'[[ -w {config} ]] && mount --bind -o ro {config} {config}\n'))


scenario("a GPU function's writes fail: v4 goes on", fakesys.laptop, **real_run(read_only={GPU_AUDIO}), prefix=read_only(GPU_AUDIO))
scenario("the GPU's writes fail: v4's failure at its Link Control 2", fakesys.laptop, **real_run(read_only={GPU}), prefix=read_only(GPU))
scenario("the port's writes fail from the sync on: v4's failure at the retrain", port_read_only_at_sync, **real_run(read_only_at_sync={PORT}))

print("== the lock checked after the retrain, as v4 checks it")


def port_link_down(system):
    """Gives the port's Link Status with Data Link Layer Link Active clear: its link is down.

    It is needed for a link that goes down during the lock or as the driver loads. It is used
    as the registers a fake program writes.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(PORT, LINK_STATUS): system.pcie[PORT].registers()[LINK_STATUS][3] & ~0x2000}


scenario("the link goes down at the sync: the GPU doesn't come back after the retrain", writes_at_sync(port_link_down), **real_run(at_sync=port_link_down))

print("== H1: the target checked again before the retrain, after the sync")


def gpu_comes_back(system):
    """Gives bash that has the GPU go away and come back: the same files in a new folder.

    It is needed for H1's checks, which see the new inode. It is used at the sync and as the
    driver loads.

    Args:
        system: the FakeSystem.

    Returns:
        The bash.
    """
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    return f"cp -a {gpu} {gpu}.new && rm -rf {gpu} && mv {gpu}.new {gpu}\n"


def gpu_back_at_sync(system):
    """Builds this laptop whose GPU goes away and comes back at the sync.

    It is needed for H1's check before the retrain. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    system.add_program("journalctl", at_sync(gpu_comes_back(system)))


# The port the GPU moves below: another of the switch's downstream ports.
MOVED_BELOW = "0000:02:01.0"


def gpu_moved_at_sync(system):
    """Builds this laptop whose GPU's folder moves below another port at the sync.

    It moves with its bus link: the same folder, so the same inode, but another parent. It is
    needed for H1's check of the port above the GPU. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    other = shlex.quote(f"/sys/{system.devices[MOVED_BELOW]}")
    links_folder = os.path.join(system.sys, "bus", "pci", "devices")
    target = os.path.relpath(os.path.join(system.sys, system.devices[MOVED_BELOW], GPU), links_folder)
    system.add_program("journalctl", at_sync(f"if [[ -d {gpu} ]]; then mv {gpu} {other}/ && ln -sfn {shlex.quote(target)} /sys/bus/pci/devices/{GPU}; fi\n"))


def gpu_moved_back(system):
    """Undoes gpu_moved_at_sync()'s move, so that the files can be compared.

    It is needed as that scenario's restore. It is used once per run.

    Args:
        system: the FakeSystem.
    """
    old = os.path.join(system.sys, system.devices[GPU])
    os.rename(os.path.join(system.sys, system.devices[MOVED_BELOW], GPU), old)
    link = os.path.join(system.sys, "bus", "pci", "devices", GPU)
    os.remove(link)
    os.symlink(os.path.relpath(old, os.path.dirname(link)), link)


def port_upstream(system):
    """Gives the port's Device/Port Type as a switch upstream port.

    It is needed for H1's check of the port's kind, at the sync and as the driver loads. It is
    used as the registers a fake program writes.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(PORT, "CAP_EXP+02.w"): 0x0002 | TYPE_UPSTREAM << 4}


scenario("the GPU comes back at the sync", gpu_back_at_sync, **real_run(changed_at_sync=GPU_GONE))
scenario("the GPU moves below another port at the sync", gpu_moved_at_sync, **real_run(changed_at_sync=PORT_MOVED), restore=gpu_moved_back)
scenario("the port turns into an upstream port at the sync", writes_at_sync(port_upstream), **real_run(at_sync=port_upstream, changed_at_sync=("not-switch-port", NOT_SWITCH.replace("$DSP", PORT).replace('$(type_name "$pt")', "switch upstream port"))))

print("== R3: Ctrl+C and termination signals held from the lock's first write until it is checked")


def signal_at_sync(name):
    """Gives a build of this laptop whose fake journalctl sends egpuctl a signal at the sync.

    That is the sync before the retrain, in the middle of the lock. It is needed for R3. It is
    used for each signal.

    Args:
        name: the signal's name without SIG, such as "INT".

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the laptop on a fake system, as signal_at_sync() was told.

        It is needed as the build signal_at_sync() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system)
        system.add_program("journalctl", at_sync(f"kill -{name} $PPID\n"))
    return build


scenario("Ctrl+C during the lock: the lock goes on, then the run stops", signal_at_sync("INT"), **real_run(after_lock=interrupted("SIGINT")), prefix=DEFAULT_SIGNALS)
scenario("SIGTERM during the lock: the same", signal_at_sync("TERM"), **real_run(after_lock=interrupted("SIGTERM")), prefix=DEFAULT_SIGNALS)
scenario("SIGHUP during the lock, ignored as under nohup: it stops nothing", signal_at_sync("HUP"), **real_run(), prefix=NOHUP)

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    system.add_program("udevadm", "kill -INT $PPID\n")
    want_after = expected_files(system, everything(system), {}, True)
    got = run([*DEFAULT_SIGNALS, egpuctl, "link", "--lock", "4"], system.root)
    untouched = everything(system) == want_after
if got == (128 + signal.SIGINT, b"", b"", [], [SETTLE]) and untouched:
    ok("Ctrl+C before the lock, during udevadm settle: egpuctl ends at once, as in v4, and nothing is written but the run lock")
else:
    fail("Ctrl+C before the lock", f"got {got}, files as expected: {untouched}")

print("== step 4: the driver, as v4 loads it, and its checks once it is loaded")
# What a failed load of nvidia prints.
NOT_INSERTED = "modprobe: ERROR: could not insert 'nvidia': No such device\n"

# What a failed load of nvidia_uvm prints: two lines.
UVM_MISSING = (
    "modprobe: FATAL: Module nvidia_uvm not found in directory /lib/modules/7.2.9-1-MANJARO\n"
    "modprobe: a second line\n"
)


def driver_changes_lnkctl2(system):
    """Gives Link Control 2 of the port and the GPU as the driver might leave them.

    The port's has lost the lock's autonomous speed disable, but has a bit outside the lock's
    mask; the GPU's is back at Gen5, autonomous speed changes on. It is needed for v4's
    warnings, and the lock written again. It is used as a Load's at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(PORT, LNKCTL2): 0x0044, (GPU, LNKCTL2): 0x0005}


def driver_turns_aspm_on(system):
    """Gives ASPM L1 on the GPU and on the root port, as the driver might turn it on.

    It is needed for v4's warning, and ASPM off again on every link. It is used as a Load's
    at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(GPU, ASPM): 0x0042, (ROOT_PORT, ASPM): 0x0042}


def gpu_lnkctl2_cut(system):
    """Gives the GPU's config file as the driver might leave it: Link Control 2 past its part.

    The rest is as it starts out. It is needed for v4's warning for a Link Control 2 it can't
    read. It is used as a Load's replace.

    Args:
        system: the FakeSystem.

    Returns:
        {GPU: (the file's bytes, the registers that can't be read there)}.
    """
    return {GPU: (fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU], exp_at=0xd0).data, {LNKCTL2})}


def gpu_all_ones(system):
    """Gives the GPU's config file as all ones: it no longer answers.

    It is needed for v4's failure once the driver is loaded. It is used as a Load's replace.

    Args:
        system: the FakeSystem.

    Returns:
        {GPU: (the file's bytes, the registers that can't be read there)}.
    """
    return {GPU: (b"\xff" * fakesys.CONFIG_SIZE, set(EVERY_REGISTER))}


def gpu_link_at_gen5(system):
    """Gives the GPU's link at Gen5, as the driver might retrain it.

    It is needed for v4's warning for a link above GEN. It is used as a Load's at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(GPU, LINK_STATUS): system.pcie[GPU].registers()[LINK_STATUS][3] & ~0xf | 5}


scenario("this laptop: the driver loads, as v4 loads it", fakesys.laptop, **real_run(load=Load()))
scenario("nvidia doesn't load: modprobe's message, then v4's failure", fakesys.laptop, **real_run(load=Load(fails=("nvidia",), output=NOT_INSERTED, exits=1)))
scenario("nvidia_uvm doesn't load: modprobe's lines as one warning, then v4's, and on", fakesys.laptop, **real_run(load=Load(fails=("nvidia_uvm",), output=UVM_MISSING, exits=1)), outputs=(False,))
scenario("modprobe fails, but the modules are there: loaded, as v4 judges it", fakesys.laptop, **real_run(load=Load(exits=1)), outputs=(False,))
scenario("the driver changes Link Control 2, and power states but D0: v4's warnings, the lock written again", power_states, **real_run(load=Load(at_load=driver_changes_lnkctl2)), outputs=(False,))
scenario("the driver turns ASPM on again: off again on every link, L1 substates too", laptop_with(**L1SS_ON), **real_run(load=Load(at_load=driver_turns_aspm_on)), outputs=(False,))
scenario("the GPU's Link Control 2 can't be read after the load: v4's warning, and on", fakesys.laptop, **real_run(load=Load(replace=gpu_lnkctl2_cut)), outputs=(False,))
scenario("the link above GEN after the load: v4's warning, and on", fakesys.laptop, **real_run(load=Load(at_load=gpu_link_at_gen5)), outputs=(False,))
scenario("the port's link goes down as the driver loads: v4's failure", fakesys.laptop, **real_run(load=Load(at_load=port_link_down)), outputs=(False,))

print("== H1 once the driver is loaded, before step 4's writes: the lock is lost")
scenario("the GPU doesn't answer once the driver is loaded: v4's failure, nothing more written", fakesys.laptop, **real_run(load=Load(replace=gpu_all_ones, changed=GPU_LOST_AFTER_LOAD)), outputs=(False,))
scenario("the GPU comes back as the driver loads", fakesys.laptop, **real_run(load=Load(script=gpu_comes_back, changed=GPU_GONE_LOADED)), outputs=(False,))
scenario("the port turns into an upstream port as the driver loads", fakesys.laptop, **real_run(load=Load(at_load=port_upstream, changed=PORT_CHANGED_LOADED)), outputs=(False,))

print("== R3 while the driver loads: held until it is checked, then the run stops")
scenario("Ctrl+C as the driver loads: step 4 goes on, then the run stops before the clocks", fakesys.laptop, **real_run(load=Load(script="kill -INT $PPID\n", interrupted="SIGINT")), prefix=DEFAULT_SIGNALS, outputs=(False,))
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    real_run(load=Load())["setup"](system)
    system.add_program("nvidia-smi", "kill -INT $PPID\n")
    rc, out, _, _, calls = run([*DEFAULT_SIGNALS, egpuctl, "link", "--lock", "4"], system.root)
    recorded = os.path.lexists(record_path(system))
    loaded_all = all(os.path.isdir(os.path.join(system.sys, "module", m)) for m in MODULES)
if (rc, calls[-1], recorded, loaded_all) == (128 + signal.SIGINT, smi_call(PERSISTENCE), False, True) and out.endswith(b"== 5/5 Clocks: none\n"):
    ok("Ctrl+C in step 5: egpuctl ends at once, as in v4; the driver is loaded, and no lock record is written")
else:
    fail("Ctrl+C in step 5", f"exit {rc}, last call {calls[-1:]}, recorded {recorded}, modules {loaded_all}, stdout ends {out[-60:]!r}")

print("== step 5: persistence mode, as v4's set_clocks() turns it on with CLOCKS none; the clocks stay at driver defaults")
scenario("persistence mode fails: v4's warning, and on", fakesys.laptop, **real_run(load=Load(), smi=Smi(pm=1)), outputs=(False,))
scenario("neither udevadm nor nvidia-smi installed: no settle, and v4's warning", fakesys.laptop, **real_run(load=Load(), smi=None, udevadm=False), outputs=(False,))

print("== H7: one egpuctl at a time changes the system, through the run lock in /run/egpuctl")
for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        with system.hold_run_lock():
            snapshot = everything(system)
            out, err, journal = expected([], json_mode, BUSY)
            check(f"link --lock while another egpuctl holds the lock: busy, before anything{', --json' if json_mode else ''}", [egpuctl, "link", "--lock", "4"] + (["--json"] if json_mode else []), 1, out, err, journal, root=system.root, calls=SYNC)
            if everything(system) != snapshot:
                changed.append(f"busy{', --json' if json_mode else ''}")
# The run locks taken, as another egpuctl would hold them, until the scenario has run.
held = []
scenario("link --plan lock while another egpuctl holds the lock: as ever, as it takes none", fakesys.laptop, dry_run(), modes=(True,), setup=lambda s: held.append(s.hold_run_lock()))
for holder in held:
    holder.close()


# The commands started while a lock goes on, by the name of the file that keeps what each
# printed.
NESTED = {
    "lock": "link --lock 4 --json",
    "prepare": "system --prepare --json",
    "restore": "system --restore",
}


def nested(system):
    """Puts in place a fake udevadm that starts each of NESTED's commands at the first settle.

    That settle comes before the checks, while link --lock holds the run lock. The fake keeps
    what each command printed and how it ended. It is needed for H7 against commands started
    during a lock. It is used once.

    Args:
        system: the FakeSystem to change.
    """
    started = "".join(f'{shlex.quote(egpuctl)} {command} > "$call/{name}" 2>&1; echo "exit $?" >> "$call/{name}"\n' for name, command in NESTED.items())
    system.add_program("udevadm", f"[[ $2 == --timeout=10 ]] || exit 0\n{started}")


with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    nested(system)
    rc, out, _, _, _ = run([egpuctl, "link", "--lock", "4", "--json"], system.root)
    inner = {}
    for name in NESTED:
        with open(os.path.join(system.root, "calls", "0", name), "rb") as f:
            inner[name] = f.read()
# What a command with --json prints when it is busy, and how it ends.
json_busy = result(False, *BUSY) + b"exit 1\n"
if (rc, inner) == (1, {"lock": json_busy, "prepare": json_busy, "restore": f"\n[X] {BUSY[1]}\nexit 1\n".encode()}) and out.endswith(result(False, *LOAD_FAILED)):
    ok("link --lock, system --prepare and system --restore started while a lock goes on: busy, each; the lock goes on")
else:
    fail("link --lock, system --prepare and --restore during a lock", f"exit {rc}, they printed {inner}, the lock ended {out[-200:]!r}")

print("== the lock record: from step 1 on, root's and readable by all, written whole (S6)")
# Runs egpuctl with the umask 077.
UMASK = ("/usr/bin/bash", "-c", 'umask 077; exec "$@"', "umask")


def run_folder_closed(system):
    """Builds this laptop with /run/egpuctl there already, but only for root's eyes.

    It is needed to show that the run opens it to all. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    os.makedirs(run_folder(system), mode=0o700)
    os.chmod(run_folder(system), 0o700)


scenario("umask 077, and /run/egpuctl closed to others: the folder and the record readable by all, whatever the umask", run_folder_closed, **real_run(), prefix=UMASK)
scenario("the record a link to a file of its own: the link replaced, never followed", lambda s: (fakesys.laptop(s), fakesys.write(os.path.join(run_folder(s), "mine"), "mine\n"), os.symlink("mine", record_path(s))), **real_run())


def record_folder(system):
    """Builds this laptop with a folder where the record goes, so that it can't be written.

    It is needed to show that the run's own result stands. It is used for the terminal and
    --json.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system)
    fakesys.write(os.path.join(record_path(system), "inside"), "")


for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        record_folder(system)
        model = real_run()
        want = (checks(dry=False) + before(system, dry=False) + model_run(system).events + [warn(RECORD_WRITE_FAILED + "Is a directory")])
        out, err, journal = expected(want, json_mode, LOAD_FAILED)
        check(f"a folder where the record goes: a warning, the run's own result stands{', --json' if json_mode else ''}", [egpuctl, "link", "--lock", "4"] + (["--json"] if json_mode else []), 1, out, err, journal, root=system.root, calls=model["calls"](system) + SYNC)
        leftovers = [name for name in os.listdir(run_folder(system)) if name.startswith("state.json.")]
        if leftovers:
            changed.append(f"a folder where the record goes: {leftovers}")
for name, bad, reason in (
    ("/run/egpuctl a link", "folder", "Not a directory"),
    ("the lock a link", "lock", "Too many levels of symbolic links"),
    ("the lock a folder", "lock folder", "Is a directory"),
):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        os.makedirs(os.path.join(system.run, "elsewhere"))
        if bad == "folder":
            os.symlink("elsewhere", run_folder(system))
            path = "/run/egpuctl"
        else:
            os.makedirs(run_folder(system))
            lock = os.path.join(run_folder(system), "lock")
            if bad == "lock":
                os.symlink("../elsewhere", lock)
            else:
                os.makedirs(lock)
            path = "/run/egpuctl/lock"
        snapshot = everything(system)
        failure = ("file-write-failed", "Could not take the run lock /run/egpuctl/lock")
        out, err, journal = expected([warn(f"{path}: {reason}")], False, failure)
        check(f"{name}: the run stops before anything, as it can't take the lock", [egpuctl, "link", "--lock", "4"], 1, out, err, journal, root=system.root, calls=SYNC)
        if everything(system) != snapshot:
            changed.append(name)

print("== the lock record, as status reads it back, and a second run leaves it")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    real_run(load=Load())["setup"](system)
    rc = run([egpuctl, "link", "--lock", "4"], system.root)[0]
    with open(record_path(system), "rb") as f:
        written = f.read()
    status = run([egpuctl, "status", "--json"], system.root)[1]
    lock = json.loads(status.splitlines()[-1]).get("lock") if status else None
    again = run([egpuctl, "link", "--lock", "4"], system.root)
    with open(record_path(system), "rb") as f:
        kept = f.read()

# The record's members, as the run wrote them.
members = json.loads(written)

# What status must give of the record.
want_lock = dict(state="applies", ok=True, code="done", text=finished(4), gen=4, clocks=CLOCKS, time=members.get("time"), uptime=members.get("uptime"), gpu=GPU)
if (rc, lock, again[0], kept) == (0, want_lock, 1, written) and again[2].endswith(f"\n[X] {loaded(LOADED, None)[1]}\n".encode()):
    ok("status finds the record of a run that locked the link, and it applies; a second run stops, the driver loaded, and leaves the record as it was")
else:
    fail("the record as status reads it", f"exit {rc}, lock {lock}, second run {again[:3]}, record kept {kept == written}")

print("== v4's closing text, when stdout is a terminal")


def read_terminal(fd, chunks):
    """Reads a terminal's other side until nobody has this side open any more.

    It is needed so that a run on a terminal can't block on a full pty. It is used in a thread
    of its own, for the run on a terminal.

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


with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    model = real_run(load=Load())
    model["setup"](system)
    want_out, want_err, want_journal = expected(model["events"](system, False), False, None, model["done"])
    master, slave = os.openpty()
    # The bytes as egpuctl writes them, line breaks too.
    tty.setraw(slave)
    chunks = []
    reader = threading.Thread(target=read_terminal, args=(master, chunks))
    reader.start()
    try:
        rc, _, err, journal, _ = run([egpuctl, "link", "--lock", "4"], system.root, stdout=slave)
    finally:
        os.close(slave)
        reader.join()
        os.close(master)
    shown = b"".join(chunks)

# v4's closing text for the lock at Gen4, as it follows the messages.
ready = ("\n" + READY.replace('$(gen_name "$gen")', speed(4)) + "\n").encode()
if (rc, shown, err, journal) == (0, want_out + ready, want_err, want_journal):
    ok("on a terminal, v4's closing text, after a blank line, and not in the journal")
else:
    fail("the closing text on a terminal", f"exit {rc}, stdout ends {shown[-400:]!r}, want {ready!r}, stderr {err!r:.200}")

print("== R4: the journal synced right before the retrain, after the lock's writes, and before the driver loads")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    # At each sync the fake journalctl keeps a copy of the port's and the GPU's config files.
    copies = (
        f'cp {config_file(PORT)} "$call/port"\n'
        f'cp {config_file(GPU)} "$call/gpu"\n'
    )
    system.add_program("journalctl", at_sync(copies))
    rc, _, _, _, calls = run([egpuctl, "link", "--lock", "4"], system.root)
    syncs = [n for n, call in enumerate(calls) if call == ("journalctl", ["--sync"])]

    def held_value(n, device, register):
        """Gives the value a register held at a sync, from the copy the fake journalctl kept.

        It is needed to tell what was written before each sync. It is used for each sync.

        Args:
            n: the sync's call, by its number.
            device: "port" or "gpu", the copy's name.
            register: the register, by setpci's name.

        Returns:
            The value.
        """
        with open(os.path.join(system.root, "calls", str(n), device), "rb") as f:
            data = f.read()
        offset, width = fakesys.register_at(data, register)
        return int.from_bytes(data[offset:offset + width], "little")

    seen = [(held_value(n, "port", LNKCTL2), held_value(n, "gpu", LNKCTL2), held_value(n, "port", ASPM)) for n in syncs]
# At the first sync the lock is written on both, the retrain not yet; at the next ones, it is.
# The second comes right before nvidia's modprobe.
if rc == 1 and seen == [(0x0024, 0x0024, 0x0040), (0x0024, 0x0024, 0x0060), (0x0024, 0x0024, 0x0060)] and calls[syncs[1] + 2][0] == "modprobe":
    ok("the sync before the retrain comes after Link Control 2 of the port and the GPU, and before Retrain Link; the next one right before the driver loads")
else:
    fail("the syncs of R4", f"exit {rc}, calls {calls}, at each sync {seen}")

if changed:
    fail("every run changes what it must, and a dry run nothing", "not as expected after: " + ", ".join(changed))
else:
    ok(f"every run changed exactly what it wrote, and a dry run or a failed check nothing but the run lock: {scenarios} runs, every file of sys, run, etc and boot")

print("== JSON lines, and R2: nobody reads stdout; a run still finishes and logs it all")
for args in (
    ["--plan", "lock", "4", "--json"],
    ["--lock", "4", "--json"],
    ["--lock", "fast", "--json"],
):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        check_json_lines("link " + " ".join(args), run([egpuctl, "link"] + args, system.root)[1])
for dry, label in ((True, "link --plan lock 4 --json"), (False, "link --lock 4 --json")):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        model = real_run(load=Load())
        if not dry:
            model["setup"](system)
        before_run = everything(system)
        if dry:
            want_events, want_end, want_done = dry_run()(system, True), None, None
            want_calls, want_after, want_record = checks_calls(system), before_run, None
        else:
            want_events, want_end = model["events"](system, False), model["fails"](system)
            want_done, want_record = model["done"], model["record"](system)
            want_calls = model["calls"](system) + (SYNC if want_end else [])
            want_after = expected_files(system, before_run, model["changes"](system), True)
        _, _, want_journal = expected(want_events, True, want_end, want_done)
        read_end, write_end = os.pipe()
        os.close(read_end)
        started = clocks_now()
        try:
            rc, _, err, journal, calls = run([egpuctl, "link", *(["--plan", "lock"] if dry else ["--lock"]), "4", "--json"], system.root, stdout=write_end)
        finally:
            os.close(write_end)
        ended = clocks_now()
        after_run = everything(system)
        if want_record is not None:
            want_after[record_path(system)] = record_state(after_run.get(record_path(system)), want_record, started, ended)
    if (rc, err, journal, calls, after_run == want_after) == (0, b"", want_journal, want_calls, True):
        ok(f"{label} into a closed pipe: exit {rc}, the whole journal, every program called" + ("" if dry else ", every write made, the lock record"))
    else:
        fail(f"{label} into a closed pipe", f"exit {rc}, stderr {err!r:.200}, journal {journal[:3]}..., calls {calls}, files as expected {after_run == want_after}")

finish()
