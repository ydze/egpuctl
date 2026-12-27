"""Checks egpuctl link --lock on fake systems, and its plan, link --plan lock.

It covers the lock's checks and five steps, its plan, the run lock and the lock record. It builds
the reference in many states and runs link --lock on each, its plan, or both, most on the terminal
and with --json, each run on a fresh system. stdout, stderr, the journal, the programs called and
every file of the fake system afterwards are compared byte for byte with what the run must do. The
messages and step titles come from texts.py; the writes in setpci's notation, the waits, the
modules and the nvidia-smi call are this file's constants. It is needed because the lock is what
keeps the computer from resetting: every write, wait and check must be right, and a failure before
the driver's load must stop the run there. It runs as CTest's test lock, in every build.

The checks, in the lock's order: the command line, not root and kernel lockdown, udevadm settle,
the driver loaded already (its four explanations, with the time from the kernel log or without
it), no eGPU, a GPU bound to a driver, the port above it, USB4 low-power states, the block file
and whether the block works, and GEN above what the link supports.

link --lock: the five steps. What the run writes, says, runs and records is worked out here from
the fake devices' registers (model_run()), a model checked against the reference's run written out
by hand; every file must then hold exactly what the run wrote, the lock record too. Here the fake
system doesn't play the hardware's part (the harness, check_harness.py, has hardware.py do
that): a register keeps what is written to it, and the link never retrains. So fake programs
stand in, inside the test's namespace, while egpuctl waits for them. The fake journalctl, which
the run starts right before the retrain (R4), changes the fake system as the hardware or the
kernel would: the link goes down, the GPU comes back or moves, the port turns into another kind,
or its config file turns read-only. Or it sends egpuctl a signal (R3). The fake modprobe loads
nothing unless a scenario says so, so a run that gets through step 3 stops at step 4 with
driver-load-failed, without step 4's waits. Where it loads the modules, their folders appear in
/sys/module, and as nvidia loads it acts as the driver or the hardware might: it changes registers,
such as Link Control 2 or ASPM, takes the link down, or has the GPU stop answering, or go away and
come back. Or it sends a signal. The fake nvidia-smi answers step 5's call, persistence mode; the
clocks stay at the driver's defaults.

link --plan lock: each write the five steps would make, with what is there and what the write
would leave, by the same rules (plan()); the programs they would run; and registers that can't be
read, which the lock doesn't write. A plan changes no file, and runs no program but udevadm
settle, the block's check and, after a failure, the journal's sync.

Then the run lock (H7): link --lock stops with busy while another egpuctl holds it, and so do
link --lock, system --prepare and system --restore started during a lock; a plan doesn't take it.
The lock record: written from step 1 on, readable by all whatever the umask, with a link or a
folder in its way; a run that stops in its checks leaves it as it was; status reads it back.
Last, the closing text on a terminal, R4's syncs, and R2: a run finishes even when nobody reads
what it prints.

The scenarios go on side by side (testlib.py), as most of their time is waits.

Usage: check_lock.py EGPUCTL

EGPUCTL is the egpuctl built. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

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
from testlib import SYNC, check, check_json_lines, fail, finish, heading, ok, result, run, settle, side_by_side
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT, SWITCH, TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, VGA, Pcie

# The egpuctl built, as CTest gives it.
egpuctl = sys.argv[1]

# The reference's PCI path, from the GPU up.
REFERENCE = [GPU, PORT, SWITCH, ROOT_PORT]

# The GPU's functions on the reference.
REFERENCE_FUNCTIONS = [GPU, GPU_AUDIO]

# The settle before the checks, so that udev has finished with the box's devices before egpuctl
# looks at them.
SETTLE = ("udevadm", ["settle", "--timeout=10"])

# Runs egpuctl as a user other than root, inside the test's namespace.
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")

# The number of numbered steps.
STEPS = 5

# egpuctl's version, as the lock record holds it.
VERSION = "1.0.0-dev"

# The lock record's path.
RECORD_FILE = "/run/egpuctl/state.json"

# The registers the lock writes and checks, by setpci's names: Link Control (ASPM), Link Status,
# Link Control 2 and L1 PM Substates Control 1.
ASPM, LINK_STATUS, LNKCTL2, L1SS = "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+30.w", "ECAP_L1PM+08.l"

# ---- what link --lock says, writes, runs and waits for, in the order it does them

# The failure when egpuctl doesn't run as root: (result code, message).
NOT_ROOT = ("not-root", texts.PREFLIGHT_NOT_ROOT)

# The failure under kernel lockdown.
LOCKDOWN = ("lockdown", texts.PREFLIGHT_LOCKDOWN)

# The failure when no NVIDIA GPU is on the bus.
NO_GPU = ("no-gpu", texts.EGPU_NO_GPU)

# The failure when the GPU doesn't come back after the retrain.
GPU_LOST = ("gpu-lost-after-retrain", texts.LOCK_GPU_LOST)

# The failure in step 4 when nvidia doesn't load.
LOAD_FAILED = ("driver-load-failed", texts.LOCK_LOAD_FAILED)

# The failure when the GPU stops answering after the driver loaded.
GPU_LOST_AFTER_LOAD = ("gpu-lost-after-load", texts.LOCK_GPU_LOST_AFTER_LOAD)

# The clocks of step 5 and of the run's last line: link --lock leaves them at the driver's
# defaults; the clock command sets them.
CLOCKS = "none"

# The waits in step 3: Link Training is polled POLLS times at most, POLL s apart, until the
# link has trained; after the retrain, the run waits, polls, and waits again. A link that keeps
# training makes the run wait WAITS s in all.
POLLS = 40

# How far apart the polls are, in seconds.
POLL = 0.1

# How long the run waits after the retrain's write, in seconds.
AFTER_RETRAIN = 0.1

# How long it waits after the training.
AFTER_TRAINING = 0.3

# The run's whole wait when the link keeps training: the polls twice, and both waits.
WAITS = 2 * POLLS * POLL + AFTER_RETRAIN + AFTER_TRAINING

# The writes, in setpci's notation: ASPM off, L1 substates off, the lock's mask and its value,
# and the retrain. This is ASPM off.
ASPM_OFF = "CAP_EXP+10.w=0000:0003"

# L1 substates off: their enable bits in L1 PM Substates Control 1.
L1SS_OFF = "ECAP_L1PM+08.l=00000000:0000000f"

# The lock's mask on Link Control 2.
LOCK_MASK = "002f"

# The bits the lock sets besides the target speed: Hardware Autonomous Speed Disable.
LOCK_BITS = 0x20

# The retrain: the port's Retrain Link bit.
RETRAIN = "CAP_EXP+10.w=0020:0020"

# What steps 4 and 5 run: modprobe for each module, the first with its parameter, udevadm
# settle after them, and nvidia-smi. These are the modules, in the order they load.
MODULES = ["nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"]

# nvidia's parameter: runtime D3 off.
NVIDIA_PARAMETER = "NVreg_DynamicPowerManagement=0x00"

# modprobe's option that gets past the block file's install lines.
IGNORE_INSTALL = "--ignore-install"

# The block's check, which tells whether the block works: modprobe's dry run for each module.
SHOW = [("modprobe", ["--show-depends", module]) for module in MODULES]


def block_calls(system):
    """Gives the calls of the block's check on a fake system.

    The check runs where the block file has its line, as host_block_file_active() looks for it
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

    udevadm settle comes first, where it is installed, then the block's check. It is needed so
    that most scenarios need not give their calls. It is used as scenario()'s calls by default, and
    by the check of R2.

    Args:
        system: the FakeSystem.

    Returns:
        A list of calls.
    """
    udevadm = os.access(os.path.join(system.root, "usr", "bin", "udevadm"), os.X_OK)
    return ([SETTLE] if udevadm else []) + block_calls(system)


# The settle the run makes after the modules.
SETTLE_AFTER_LOAD = ("udevadm", ["settle", "--timeout=30"])

# nvidia-smi's arguments in step 5: persistence mode on.
PERSISTENCE = "-pm 1"

# The failure for several GPUs, which names --gpu.
SEVERAL = ("several-gpus", texts.EGPU_SEVERAL_GPUS.format(gpus="0000:03:00.0 0000:0a:00.0", more=""))

# What the plan says of the lock record, at its end.
WOULD_RECORD = texts.LOCK_WOULD_RECORD.format(file=RECORD_FILE)

# H1's failure when the GPU went away or came back after the checks.
GPU_GONE = ("gpu-changed", texts.LOCK_GPU_GONE.format(gpu=GPU))

# H1's failure when the GPU no longer answers as an NVIDIA GPU.
GPU_SILENT = ("gpu-changed", texts.LOCK_GPU_SILENT.format(gpu=GPU))

# H1's failure when the port above the GPU is another one.
PORT_MOVED = ("gpu-changed", texts.LOCK_PORT_MOVED.format(port=PORT, gpu=GPU))

# H1's failure, the driver loaded, when the GPU went away or came back since the lock.
GPU_GONE_LOADED = ("gpu-lost-after-load", texts.LOCK_GPU_GONE_LOADED.format(gpu=GPU))

# H1's failure, the driver loaded, when the port changed since the lock.
PORT_CHANGED_LOADED = ("gpu-lost-after-load", texts.LOCK_PORT_CHANGED_LOADED.format(port=PORT, gpu=GPU))

# The failure while another egpuctl holds the run lock (H7).
BUSY = ("busy", texts.RUNLOCK_BUSY)


def interrupted(name):
    """Gives the failure after a signal held through the lock (R3).

    It is needed for the scenarios of a signal during the lock. It is used for each of them.

    Args:
        name: the signal's name, such as "SIGINT".

    Returns:
        The failure, as (result code, message).
    """
    return ("interrupted", texts.LOCK_INTERRUPTED.format(signal=name))


def interrupted_loaded(name):
    """Gives the failure after a signal held while the driver loads (R3).

    It is needed for the scenario of a signal as the driver loads. It is used by model_run().

    Args:
        name: the signal's name, such as "SIGINT".

    Returns:
        The failure, as (result code, message).
    """
    return ("interrupted", texts.LOCK_INTERRUPTED_LOADED.format(signal=name))


def check_lock(speed_name):
    """Gives what the plan says after the retrain's write, of the checks that follow it.

    It is needed for every plan that gets that far. It is used by plan().

    Args:
        speed_name: the speed locked, as speed() names it.

    Returns:
        The text.
    """
    return texts.LOCK_WOULD_CHECK_LOCK.format(speed=speed_name)


def would_write(device, write, now, then):
    """Gives what the plan says of a write.

    It is needed for every write a plan shows. It is used by plan(), Registers.write() and the
    reference's plan written out by hand.

    Args:
        device: the device's address.
        write: the write, in setpci's notation or as power/control=on.
        now: what is there.
        then: what the write would leave.

    Returns:
        The text, which says so when the write changes nothing.
    """
    return texts.LOCK_WOULD_WRITE.format(device=device, write=write, now=now, then=then, change=texts.LOCK_NO_CHANGE if now == then else "")


def finished(gen):
    """Gives the run's last message, which is also the text of the result line and of the record.

    It is needed for every run that succeeds. It is used by model_run(), real_run() and the
    checks of the record.

    Args:
        gen: the generation locked.

    Returns:
        The text.
    """
    return texts.LOCK_DONE.format(gen=gen, clocks=CLOCKS)


# ---- the run's messages, as (kind, ...), and what output.c makes of them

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
            out.append(line("step", n=n, total=STEPS, title=title) if json_mode else f"\n{texts.OUTPUT_BULLET}{shown}\n")
            journal.append(f"egpuctl user.notice {texts.OUTPUT_BULLET}{shown}")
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
        out.append(result(True, "done", texts.PLAN_DONE).decode())
    else:
        out.append(f"\n{texts.PLAN_CLOSING}\n")
    return "".join(out).encode(), "".join(err).encode(), journal


# ---- pcie.c's words for registers

def speed(gen):
    """Gives a generation's speed in words, as pcie_speed_text() does.

    It is needed for the lines that show a link's speed. It is used throughout.

    Args:
        gen: the generation, 1 to 5, or another number for an unknown one.

    Returns:
        The speed's name.
    """
    return {
        1: texts.PCIE_SPEED_GEN1,
        2: texts.PCIE_SPEED_GEN2,
        3: texts.PCIE_SPEED_GEN3,
        4: texts.PCIE_SPEED_GEN4,
        5: texts.PCIE_SPEED_GEN5,
    }.get(gen, texts.PCIE_SPEED_UNKNOWN.format(value=gen))


def lnkctl2_words(value):
    """Gives what Link Control 2 holds in words, as pcie_lnkctl2_words() does.

    It is needed for the lines that show a device's state. It is used by state_lines().

    Args:
        value: the register's value, or None when it can't be read.

    Returns:
        The words.
    """
    if value is None:
        return texts.PCIE_LNKCTL2_UNREADABLE
    return texts.PCIE_LNKCTL2.format(target=speed(value & 0xf), autonomous=texts.PCIE_AUTONOMOUS_OFF if value & 0x20 else texts.PCIE_AUTONOMOUS_ON)


def aspm_words(value):
    """Gives what Link Control holds of ASPM in words, as pcie_aspm_words() does.

    It is needed for the lines that show a device's state or a link. It is used by
    state_lines() and model_run().

    Args:
        value: the register's value, or None when it can't be read.

    Returns:
        The words.
    """
    return texts.PCIE_ASPM_UNREADABLE if value is None else (texts.PCIE_ASPM_OFF, texts.PCIE_ASPM_L0S, texts.PCIE_ASPM_L1, texts.PCIE_ASPM_L0S_L1)[value & 3]


def l1ss_words(value):
    """Gives what L1 PM Substates Control 1 holds in words, as pcie_l1ss_words() does.

    It is needed for the lines that show a device's state or a link. It is used by
    state_lines() and model_run().

    Args:
        value: the register's value, or None when it can't be read, as in a device without the
            capability.

    Returns:
        The words.
    """
    if value is None:
        return texts.PCIE_L1SS_NONE
    return texts.PCIE_L1SS_OFF if value & 0xf == 0 else texts.PCIE_L1SS_ON.format(bits=value & 0xf)


# ---- the fake devices' registers, and the lock's rules over them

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

        It is needed for every register the lock's rules look at. It is used throughout.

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

        The new file holds the registers of the device's Pcie, except those lost, which can't be
        read there. It is needed for the fake modprobe that replaces a config file. It is used by
        model_run().

        Args:
            device: the device's address.
            lost: the registers that can't be read in the new file.
        """
        for key in [key for key in self.now if key[0] == device]:
            del self.now[key]
        for key in [key for key in self.changed if key[0] == device]:
            del self.changed[key]
        self.unreadable |= {(device, name) for name in lost}

    def write(self, device, notation, is_plan):
        """Makes a masked write on a device as egpuctl makes it, or as a plan shows it.

        The write sets the mask's bits of the register from the value. It is needed for every
        write of the lock's steps. It is used by plan() and model_run().

        Args:
            device: the device's address.
            notation: the write, in setpci's notation, REG=VALUE:MASK.
            is_plan: whether it is a plan's.

        Returns:
            A tuple (made, event): whether the write was made, or in a plan would be; then the
            warning when it can't be, what a plan shows of it, or None for a write that was made.
        """
        name, change = notation.split("=")
        if device in self.absent:
            return False, warn(texts.LOCK_CANNOT_WRITE.format(device=device, write=notation, why=texts.LOCK_NO_REGISTER))
        now = self.read(device, name)
        if now is None:
            return False, warn(texts.LOCK_CANNOT_WRITE.format(device=device, write=notation, why=texts.LOCK_NOT_ANSWERING))
        if device in self.read_only and not is_plan:
            return False, warn(texts.LOCK_CANNOT_WRITE.format(device=device, write=notation, why=texts.LOCK_WRITE_REFUSED))
        value, mask = (int(part, 16) for part in change.split(":"))
        then = (now & ~mask) | (value & mask)
        if not is_plan:
            self.set(device, name, then)
            return True, None
        self.now[device, name] = then
        digits = 8 if name.endswith(".l") else 4
        return True, info(would_write(device, notation, f"{now:0{digits}x}", f"{then:0{digits}x}"))


def state_lines(regs, path):
    """Gives show_state()'s lines: the link, then the state of the port and of the GPU.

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
    link = texts.PCIE_LINK_UNREADABLE if status is None else texts.PCIE_LINK.format(speed=speed(status & 0xf), width=status >> 4 & 0x3f)

    def max_speed(device):
        """Gives a device's Max Link Speed in words.

        It is needed for the link's line. It is used for the GPU and the port.

        Args:
            device: the device's address.

        Returns:
            The speed's name.
        """
        value = regs.read(device, "CAP_EXP+0c.l")
        return speed(0 if value is None else value & 0xf)

    lines = [info(texts.LINK_NOW.format(link=link, gpu_max=max_speed(gpu), port_max=max_speed(port)))]
    for device in (port, gpu):
        lines.append(info(texts.LINK_DEVICE.format(device=device, lnkctl2=lnkctl2_words(regs.read(device, LNKCTL2)), aspm=aspm_words(regs.read(device, ASPM)), l1ss=l1ss_words(regs.read(device, L1SS)))))
    return lines


def checks(path=REFERENCE, functions=REFERENCE_FUNCTIONS, is_plan=True, warnings=()):
    """Gives the step "Checks" with all its messages.

    It is needed for every run that gets past the checks, or to the last of them, GEN's, which comes
    after these messages. It is used by planned_run(), real_run() and the scenarios that give their
    messages themselves.

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        is_plan: whether it is a plan's.
        warnings: the checks' warnings.

    Returns:
        A list of messages.
    """
    return [
        step(0, texts.LOCK_STEP_CHECKS + (texts.PLAN_STEP if is_plan else "")),
        *map(warn, warnings),
        info(texts.LOCK_GPU.format(gpu=path[0], functions=" ".join(functions))),
        info(texts.EGPU_PATH.format(path=" ".join(path))),
    ]


def before(system, path=REFERENCE, is_plan=True, unreadable=()):
    """Gives the step "Before": show_state()'s lines.

    It is needed for every run that gets past the checks. It is used by planned_run(), real_run()
    and the scenarios that give their messages themselves.

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        is_plan: whether it is a plan's.
        unreadable: as Registers takes it.

    Returns:
        A list of messages.
    """
    return ([step(0, texts.LOCK_STEP_BEFORE + (texts.PLAN_STEP if is_plan else ""))] + state_lines(Registers(system, unreadable), path))


def functions_of(system, address):
    """Gives a device's functions on the bus, in order, as egpu_functions() finds them.

    It is needed for the writes to every function of the GPU, and of the device below each link. It
    is used by plan(), keep_awake_events() and model_run().

    Args:
        system: the FakeSystem.
        address: one function's address.

    Returns:
        A list of addresses.
    """
    return sorted(a for a in system.devices if a[:-1] == address[:-1])


def links(system, path):
    """Gives the real links on a path, as each_link() goes through them.

    A real link is one below a root port or a switch's downstream port. It is needed for step 2's
    writes, which step 4 makes again where the driver turned ASPM on, and for the lines that show
    the links. It is used by plan() and model_run().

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
    byte as '?', cut after 40 characters (args_show()); or LOCK_UNREADABLE for one of 16 bytes or
    more, or with a NUL byte (sysfs_read()). It is needed for the plan's lines of power/control,
    and the warnings about power states. It is used by plan() and keep_awake_events().

    Args:
        path: the file's path.

    Returns:
        The value as shown.
    """
    with open(path, "rb") as f:
        data = f.read()
    if len(data) >= 16 or b"\0" in data:
        return texts.LOCK_UNREADABLE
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
    return texts.LOCK_STEP_LOCK.format(speed=speed(gen))


def lock_write(gen):
    """Gives the lock's write to Link Control 2 for a generation, in setpci's notation.

    It is needed for every run that gets to the lock. It is used by plan() and model_run().

    Args:
        gen: the generation locked.

    Returns:
        The write.
    """
    return f"CAP_EXP+30.w={LOCK_BITS | gen:04x}:{LOCK_MASK}"


def plan(system, gen=4, path=REFERENCE, smi=True, udevadm=True, unreadable=(), absent=()):
    """Gives the lock's five steps on a fake system, as a plan shows them.

    They are the writes, worked out from the fake devices' registers, and the programs the run would
    start. It is needed for every scenario of the plan, and for the check of the model against the
    reference's plan. It is used by planned_run(), that check, and the scenarios of a plan that
    fails.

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
        made, event = regs.write(device, notation, is_plan=True)
        events.append(event)
        return made

    def titled(title):
        """Gives a step's title as a plan shows it.

        It is needed for every step of the plan. It is used for each of them.

        Args:
            title: the title.

        Returns:
            The title, with texts.PLAN_STEP.
        """
        return title + texts.PLAN_STEP

    # 1/5 keep_awake: power/control of the path, then of the GPU's functions
    events.append(step(1, titled(texts.LOCK_STEP_AWAKE)))
    awake = set()
    for device in path + functions_of(system, path[0]):
        control = power_control(system, device)
        if not os.path.exists(control):
            continue
        now = "on" if device in awake else file_value(control)
        awake.add(device)
        events.append(info(would_write(device, "power/control=on", now, "on")))

    # 2/5 each_link aspm_off_link
    events.append(step(2, titled(texts.LOCK_STEP_ASPM)))
    for port, child in links(system, path):
        devices = functions_of(system, child) + [port]
        for device in devices:
            write(device, ASPM_OFF)
        for device in devices:
            if regs.read(device, L1SS) is not None:
                write(device, L1SS_OFF)

    # 3/5 the lock, on the port and the GPU, then the retrain
    gpu, port = path[0], path[1]
    events.append(step(3, titled(lock_title(gen))))
    for device in (port, gpu):
        if not write(device, lock_write(gen)):
            return events, ("write-failed", texts.LOCK_LNKCTL2_FAILED.format(device=device))
    if not write(port, RETRAIN):
        return events, ("write-failed", texts.LOCK_RETRAIN_FAILED.format(port=port))
    events.append(info(check_lock(speed(gen))))

    # 4/5 the modules, then udevadm settle
    events.append(step(4, titled(texts.LOCK_STEP_DRIVER)))
    for module in MODULES:
        parameter = f" {NVIDIA_PARAMETER}" if module == MODULES[0] else ""
        events.append(info(texts.PROGRAM_WOULD_RUN.format(command=f"modprobe {IGNORE_INSTALL} {module}{parameter}")))
    if udevadm:
        events.append(info(texts.PROGRAM_WOULD_RUN.format(command=f"udevadm {' '.join(SETTLE_AFTER_LOAD[1])}")))
    events.append(info(texts.LOCK_WOULD_CHECK_DRIVER))

    # 5/5 the clocks, then the lock record
    events.append(step(5, titled(texts.LOCK_STEP_CLOCKS.format(clocks=CLOCKS))))
    if not smi:
        events.append(warn(texts.LOCK_SMI_MISSING))
    else:
        events += [info(texts.PROGRAM_WOULD_RUN.format(command=f"nvidia-smi {PERSISTENCE}")), info(texts.LOCK_WOULD_KEEP_CLOCKS)]
    events.append(info(WOULD_RECORD))
    return events, None


def training(regs, port):
    """Tells whether wait_training() gives up.

    It gives up when the port's Link Training bit stays set, or its Link Status can't be read.
    It is needed for the warnings about the training. It is used by model_run().

    Args:
        regs: the Registers.
        port: the port's address.

    Returns:
        True if it gives up.
    """
    status = regs.read(port, LINK_STATUS)
    return status is None or bool(status & 0x0800)


def alive(system, regs, gpu, port):
    """Tells what link_alive() finds: whether the GPU answers.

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

    Every module loads, so its folder appears in /sys/module, except those that fail: for them the
    fake prints the output on stderr instead. As nvidia loads, the fake acts as the driver might:
    it writes registers into config files, replaces config files, then runs a script. The run may
    then find a failure of H1, or stop at the end of step 4 for a signal the script sent.

    Attributes:
        fails: the modules that don't load.
        output: what the fake prints on stderr for each of those.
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
        """Gives the fake's script, and writes the config files it will put in place.

        They wait in a folder of the fake system, replacements, until nvidia loads. It is needed
        for every run that loads the driver. It is used by real_run().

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


# ---- the lock's rules for the whole run

@dataclasses.dataclass
class Outcome:
    """What a run does, by the lock's rules, as model_run() works it out.

    Attributes:
        events: its messages after "Before".
        failure: its failure, as (code, text), or None when it succeeds.
        registers: the registers changed in the config files, {(device, register): value}.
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


def record_of(system, gen, end, lnkctl2, path=REFERENCE):
    """Gives the lock record of a run that got to step 1, without time and uptime.

    scenario() checks those two itself. The members are in the order egpuctl writes them; the two
    of Link Control 2 come last, and only once the lock is written. It is needed for every run
    that records its end. It is used by model_run() and the scenario of a GPU that doesn't answer
    as NVIDIA's.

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
    """Gives keep_path_awake()'s warnings as the run makes them.

    It is needed for steps 1 and 4. It is used by model_run().

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        awake: a list, which gets each device whose power/control the run writes.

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
            events.append(warn(texts.LOCK_AWAKE_FAILED.format(device=device)))
    for device in path:
        state = os.path.join(system.sys, system.devices[device], "power_state")
        if os.path.exists(state) and file_value(state) != "D0":
            events.append(warn(texts.LOCK_NOT_D0.format(device=device, state=file_value(state))))
    return events


def model_run(system, gen=4, path=REFERENCE, unreadable=(), absent=(), read_only=(), at_sync=None, read_only_at_sync=(), changed_at_sync=None, after_lock=None, load=None, smi=Smi(), udevadm=True):
    """Gives what link --lock does on a fake system, by the lock's rules.

    At the sync before the retrain the fake journalctl may write registers into config files,
    and put config files on read-only mounts; then H1 may find a failure, or a held signal stop
    the run at the end of step 3. In step 4 the fake modprobe acts as load says. It is needed
    for every scenario of the run, and for the check of the model against the reference's run. It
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
        made, event = regs.write(device, notation, is_plan=False)
        if event is not None:
            events.append(event)
        return made

    def aspm_off_links():
        """Makes each_link(aspm_off_link): ASPM and L1 substates off on every real link.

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
    events.append(step(1, texts.LOCK_STEP_AWAKE))
    events.extend(keep_awake_events(system, path, awake))

    # 2/5 each_link aspm_off_link, then each_link report_link
    events.append(step(2, texts.LOCK_STEP_ASPM))
    aspm_off_links()
    for link_port, child in links(system, path):
        events.append(info(texts.LOCK_LINK.format(port=link_port, device=child, port_aspm=aspm_words(regs.read(link_port, ASPM)), device_aspm=aspm_words(regs.read(child, ASPM)), device_l1ss=l1ss_words(regs.read(child, L1SS)))))

    # 3/5 the lock, the journal synced before the retrain, where the fake journalctl acts, then
    # the retrain and the checks after it
    events.append(step(3, lock_title(gen)))
    for device in (port, gpu):
        if not write(device, lock):
            return done(("write-failed", texts.LOCK_LNKCTL2_FAILED.format(device=device)))
    lnkctl2 = [regs.read(port, LNKCTL2), regs.read(gpu, LNKCTL2)]
    if training(regs, port):
        events.append(warn(texts.LOCK_STILL_TRAINING))
    calls.extend(SYNC)
    for (device, name), value in (at_sync(system) if at_sync else {}).items():
        regs.set(device, name, value)
    regs.read_only |= set(read_only_at_sync)
    if changed_at_sync is not None:
        return done(changed_at_sync)
    if not write(port, RETRAIN):
        return done(("write-failed", texts.LOCK_RETRAIN_FAILED.format(port=port)))
    if training(regs, port):
        events.append(warn(texts.LOCK_TRAINING_TIMEOUT))
    if not alive(system, regs, gpu, port):
        return done(GPU_LOST)
    if at_or_below_gen() > gen:
        return done(("lock-not-taken", texts.LOCK_NOT_TAKEN.format(speed=speed(at_or_below_gen()))))
    if at_or_below_gen() < gen:
        events.append(warn(texts.LOCK_BELOW_GEN.format(speed=speed(at_or_below_gen()), wanted=speed(gen))))
    events.extend(state_lines(regs, path))
    if after_lock is not None:
        return done(after_lock)

    # 4/5 the journal synced, then the modules, where the fake modprobe acts as the driver
    events.append(step(4, texts.LOCK_STEP_DRIVER))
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
            events.append(warn(texts.LOCK_MODULE_FAILED.format(module=module)))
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
            events.append(warn(texts.LOCK_LNKCTL2_UNREADABLE.format(device=device)))
        elif value & int(LOCK_MASK, 16) != LOCK_BITS | gen:
            events.append(warn(texts.LOCK_LNKCTL2_CHANGED.format(device=device)))
            if write(device, lock):
                lnkctl2[i] = regs.read(device, LNKCTL2)
    for device in (port, gpu):
        value = regs.read(device, ASPM)
        if value is not None and value & 3:
            events.append(warn(texts.LOCK_ASPM_BACK.format(device=device)))
            aspm_off_links()
            break
    if not alive(system, regs, gpu, port):
        return done(GPU_LOST_AFTER_LOAD)
    if at_or_below_gen() > gen:
        events.append(warn(texts.LOCK_ABOVE_LOCK.format(speed=speed(at_or_below_gen()))))
    events.extend(state_lines(regs, path))
    if load.interrupted is not None:
        return done(interrupted_loaded(load.interrupted))

    # 5/5 persistence mode through nvidia-smi; the clocks stay at driver defaults
    events.append(step(5, texts.LOCK_STEP_CLOCKS.format(clocks=CLOCKS)))
    if smi is None:
        events.append(warn(texts.LOCK_SMI_MISSING))
    else:
        calls.append(smi_call(PERSISTENCE))
        if smi.pm:
            events.append(warn(texts.LOCK_PERSISTENCE_FAILED))
        events.append(info(texts.LOCK_DEFAULT_CLOCKS))
    events.append(info(finished(gen)))
    calls.extend(SYNC)
    return done(None)


def changed_files(system, registers, awake, replaced=None, modules=()):
    """Gives what a run leaves in the fake system's files.

    The config files hold the registers written into them; one that the fake modprobe replaced
    holds them over its new bytes. power/control of each device kept awake holds "on", as the
    lock's write leaves it, and each module loaded has its folder in /sys/module. It is needed to
    check every file after a run. It is used by real_run() and the check of the model against
    the reference's run.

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


def planned_run(path=REFERENCE, functions=REFERENCE_FUNCTIONS, warnings=(), **model):
    """Gives the events of a plan that passes every check, as scenario() takes them.

    It is needed for every scenario of the plan. It is used for each of them.

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        warnings: the checks' warnings.
        **model: plan()'s other arguments.

    Returns:
        A function of the system and whether it is a plan, which gives the events.
    """
    def events(system, is_plan):
        """Gives the plan's events on a fake system: the checks, the state before, the steps.

        It is needed as the function planned_run() gives. It is used once per run.

        Args:
            system: the FakeSystem.
            is_plan: whether it is a plan, as scenario() tells.

        Returns:
            The events.
        """
        planned, _ = plan(system, path=path, **model)
        return (checks(path, functions, is_plan, warnings) + before(system, path, is_plan, model.get("unreadable", ())) + planned)
    return events


def real_run(path=REFERENCE, functions=REFERENCE_FUNCTIONS, warnings=(), gen=4, load=None, smi=Smi(), udevadm=True, **model):
    """Gives scenario()'s arguments for a run of link --lock that passes every check.

    The fake modprobe, nvidia-smi and udevadm are as given, and what the run must do is what
    model_run() says. It is needed for every scenario of the run. It is used for each of them,
    as scenario(..., **real_run()), and by the checks that run egpuctl themselves, which take what
    they need of it, such as setup.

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

    def events(system, is_plan):
        """Gives the run's events on a fake system: the checks, the state before, the steps.

        It is needed as scenario()'s events. It is used once per run.

        Args:
            system: the FakeSystem.
            is_plan: whether it is a plan, which it never is here.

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

    It is needed by the bash that runs in that namespace. It is used for the fake programs'
    scripts and read_only()'s prefix.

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
    """Gives a build of the reference whose fake journalctl writes registers at each sync.

    It is needed for the scenarios in which the port's registers change during the lock: its link
    goes down, or it turns into another kind of port. It is used for both.

    Args:
        changes: a function of the system that gives the registers, {(device, register): value}.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as writes_at_sync() was told.

        It is needed as the build writes_at_sync() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.add_program("journalctl", at_sync(poke(system, changes(system))))
    return build


def read_only(*addresses):
    """Gives a prefix that runs egpuctl with devices' config files on read-only mounts.

    They read as usual, but a write to them fails, like one the kernel refuses. It is needed for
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


# Runs egpuctl with SIGINT, SIGTERM, SIGHUP and SIGQUIT, which R3 holds, set to their defaults: one
# that was ignored when the tests started would be ignored by egpuctl too.
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")

# Runs egpuctl the same way, but with SIGHUP ignored, as nohup does.
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")

# ---- the scenarios

# The runs after which the fake system wasn't as expected.
changed = []

# The number of runs scenario() started; the checks that run egpuctl themselves aren't counted.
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

    All can read its folder, and only root can write there; the lock file in it is empty, and open
    to root alone. It is needed for every run that takes the lock. It is used by expected_files().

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

    It must be a regular file that all can read and only root can write. It holds one line, with
    the wanted members in egpuctl's order, and a time and an uptime. Those two come from the file
    got where they lie within the run; one that doesn't is -1 here, so the state given doesn't
    match the file's. It is needed for every run that writes a record. It is used by scenario()
    and the check of R2.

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

    By default both run, each on the terminal and with --json. Each run has a fresh system, and all
    of them go on side by side with the script's others. The output, the journal and the programs
    called must be what is expected: the events, then the failure, or the result of a run that
    succeeds, or a plan's end; the programs, then the journal's sync after a failure. Afterwards
    every file of the fake system must be as it was, except for what link --lock writes, the run
    lock in /run/egpuctl and the lock record. It is needed for every scenario of link --lock and its
    plan. It is used for each of them.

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
        restore: a function of the system that undoes what a fake program moved, before the files
            are compared, or None.
        seconds: the shortest and the longest time a run may take, or None.
        setup: a function of the system run after build, or None.
        locks: whether link --lock takes the run lock: False where it stops before that.
        record: a function of the system that gives the lock record's members, without time
            and uptime, if a run writes one; or None.
    """
    def one(is_plan, json_mode):
        """Runs one mode on a fresh system, and checks all it did.

        It is needed as the work of one thread. It is used once per mode and output.

        Args:
            is_plan: whether to run the plan, rather than the lock.
            json_mode: whether to run with --json.
        """
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            build(system)
            if setup is not None:
                setup(system)
            want = events(system, is_plan)
            failure = fails(system) if callable(fails) else fails
            called = calls(system) if callable(calls) else list(calls)
            want_record = record(system) if record is not None and not is_plan else None
            snapshot = everything(system)
            after = (snapshot if is_plan else expected_files(system, snapshot, changes(system) if changes else {}, locks))
            label = f"{name}{', --plan' if is_plan else ''}{', --json' if json_mode else ''}"
            out, err, journal = expected(want, json_mode, failure, None if is_plan or failure else done)
            command = ([*prefix, egpuctl, "link", *(["--plan", "lock"] if is_plan else ["--lock"]), *args] + (["--json"] if json_mode else []))
            start, started = time.monotonic(), clocks_now()
            check(label, command, 1 if failure else 0, out, err, journal, root=system.root, calls=called + (SYNC if failure else []))
            took, ended = time.monotonic() - start, clocks_now()
            if restore is not None:
                restore(system)
            now = everything(system)
            if want_record is not None:
                after[record_path(system)] = record_state(now.get(record_path(system)), want_record, started, ended)
            if now != after:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys() if now.get(p) != after.get(p))
                changed.append(f"{label}: {', '.join(paths[:4])}")
            if seconds is not None:
                if seconds[0] <= took <= seconds[1]:
                    ok(f"{label}: took {took:.1f} s, {seconds[0]:.1f} to {seconds[1]:.1f}")
                else:
                    fail(f"{label}: took {took:.1f} s, not {seconds[0]:.1f} to {seconds[1]:.1f}")
    global scenarios
    for is_plan in modes:
        for json_mode in outputs:
            scenarios += 1
            side_by_side(name, one, is_plan, json_mode)


def first_step(system, is_plan):
    """Gives only the checks' step title, for a run that stops at its first checks.

    It is needed as scenario()'s events for those runs. It is used for each of them.

    Args:
        system: the FakeSystem.
        is_plan: whether it is a plan.

    Returns:
        The events.
    """
    return [step(0, texts.LOCK_STEP_CHECKS + (texts.PLAN_STEP if is_plan else ""))]


def nothing(system, is_plan):
    """Gives no events, for a run that the preflight stops.

    It is needed as scenario()'s events for those runs. It is used for each of them.

    Args:
        system: the FakeSystem.
        is_plan: whether it is a plan.

    Returns:
        An empty list.
    """
    return []


def reference_with(**changes):
    """Gives a build of the reference with some of its devices' register fields changed.

    It is needed for the scenarios that differ from the reference in those fields. It is used for
    each of them.

    Args:
        **changes: for each device's address, a dict {field: value}, as FakeSystem.set_pcie()
            takes them.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as reference_with() was told.

        It is needed as the build reference_with() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        for address, fields in changes.items():
            system.set_pcie(address, **fields)
    return build


def then(*builds):
    """Gives a build that runs builds one after another.

    It is needed so that one build can make a system and the next ones change it. It is used for the
    scenarios of the block's check, and of a lock recorded already.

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


heading("the command line: its failures, before anything is read or run (S3)")
# link's help, which a mistake in its arguments prints before the failure, unless with --json.
help_link = run([egpuctl, "link", "help"])[1]
for args, message in (
    (["link", "--lock"], texts.ARGS_GEN),
    (["link", "--lock", "5"], texts.ARGS_GEN),
    (["link", "--plan", "lock", "0"], texts.ARGS_GEN),
    (["link", "--lock", "4", "none"], texts.ARGS_UNEXPECTED.format(command="link", argument="none")),
    (["link", "--lock", "4", "extra"], texts.ARGS_UNEXPECTED.format(command="link", argument="extra")),
    (["link", "--plan", "lock", "4", "--force", "--force"], texts.ARGS_REPEATED.format(option="--force")),
):
    check(" ".join(args), [egpuctl] + args, 1, err=help_link + f"\n[X] {message}\n".encode(), journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)
for args, message in (
    (["link", "--lock", "fast", "--json"], texts.ARGS_GEN),
    (["link", "--json", "--lock", "4", "--gpu", "03:00.0"], texts.ARGS_GPU),
):
    check(" ".join(args), [egpuctl] + args, 1, result(False, "bad-arguments", message), journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)

heading("the preflight: root, then kernel lockdown; no program runs before it, and the run lock isn't taken")
scenario("not root", fakesys.reference, nothing, fails=NOT_ROOT, calls=(), prefix=AS_USER, locks=False)
for mode in ("integrity", "confidentiality"):
    def locked_down(system, mode=mode):
        """Builds the reference with kernel lockdown on, in a mode.

        It is needed for the preflight, which stops at either mode. It is used for both.

        Args:
            system: the FakeSystem to build on.
            mode: the lockdown's mode.
        """
        fakesys.reference(system)
        system.set_lockdown(mode)
    scenario(f"lockdown {mode}", locked_down, nothing, fails=LOCKDOWN, calls=(), locks=False)

heading("udevadm settle before the checks: it only waits, so the run goes on without it")
scenario("udevadm not installed: no settle, and the run goes on", lambda s: (fakesys.reference(s), s.add_program("udevadm", installed=False)), planned_run(udevadm=False), modes=(True,))
scenario("udevadm settle fails: the run goes on, as the checks look at every device", lambda s: (fakesys.reference(s), s.add_program("udevadm", "exit 1")), planned_run(), modes=(True,))

heading("the driver loaded already: three of the lock's four explanations, and when it loaded; the lock record stays as it was")


def loaded(text, seconds=fakesys.DRIVER_LOADED_AT):
    """Gives the failure for a driver loaded already, with when it loaded or without it.

    It is needed for each of the explanations. It is used by their scenarios.

    Args:
        text: the explanation, with {when} where the time goes.
        seconds: when the driver loaded, in seconds after boot, or None when the kernel log
            doesn't say.

    Returns:
        The failure, as (result code, message).
    """
    when = "" if seconds is None else texts.LOCK_LOADED_AT.format(seconds=int(seconds))
    return ("driver-already-loaded", text.format(when=when))


def driver_loaded(block=True, blacklist=True, box=True, kernel_log=None):
    """Gives a build of the reference with the driver loaded already.

    It is needed for the explanations, and for the driver's time in the kernel log. It is used
    by their scenarios.

    Args:
        block: whether the block file is in place.
        blacklist: whether the boot blacklist is on the kernel command line.
        box: whether the box is plugged in.
        kernel_log: the kernel log's text, or None for fakesys.reference()'s, which says when the
            driver loaded.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as driver_loaded() was told.

        It is needed as the build driver_loaded() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system, box=box, driver=True)
        if not block:
            system.set_block_file(None)
        if not blacklist:
            system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")
        if kernel_log is not None:
            system.set_kernel_log(kernel_log)
    return build


# The kernel log of the reference's boot, without the driver's line.
BOOT = fakesys.kernel_log(*fakesys.BOOT_LOG)

# The calls of a run that stops before the block's check.
EARLY = (SETTLE,)
scenario("both blocks in place", driver_loaded(), first_step, fails=loaded(texts.LOCK_LOADED))
scenario("no block file", driver_loaded(block=False), first_step, fails=loaded(texts.LOCK_LOADED_NO_BLOCK))
scenario("no boot blacklist", driver_loaded(blacklist=False), first_step, fails=loaded(texts.LOCK_LOADED_NO_BLACKLIST), calls=EARLY)
scenario("neither the block file nor the boot blacklist", driver_loaded(block=False, blacklist=False), first_step, fails=loaded(texts.LOCK_LOADED_NO_BLOCK))
scenario("no box: the failure is the loaded driver's, as its check comes first", driver_loaded(box=False), first_step, fails=loaded(texts.LOCK_LOADED))
scenario("a lock recorded already: the record stays as it was", then(driver_loaded(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), first_step, fails=loaded(texts.LOCK_LOADED), modes=(False,))
for name, log, seconds in (
    ("the kernel log doesn't say", BOOT, None),
    ("an empty kernel log", "", None),
    ("the text in a dictionary line only", BOOT + f" X={fakesys.NVRM}\n", None),
    ("the text in a line that isn't a record", BOOT + f"{fakesys.NVRM}\n", None),
    ("the first of two records", fakesys.kernel_log(*fakesys.BOOT_LOG, (12.5, fakesys.NVRM), (754.2, fakesys.NVRM)), 12.5),
    ("a record with a caller field", BOOT + f"6,9,754123456,-,caller=T512;{fakesys.NVRM}\n", 754),
    ("no line break at the end", BOOT + f"6,9,99000001,-;{fakesys.NVRM}", 99),
):
    scenario(f"the driver's time: {name}", driver_loaded(kernel_log=log), first_step, fails=loaded(texts.LOCK_LOADED, seconds), modes=(True,))


def kernel_log_fifo(system):
    """Builds the reference, the driver loaded, whose /dev/kmsg is a FIFO.

    egpuctl must neither hang as it opens the FIFO nor read it, so it gives no time. It is needed
    for that scenario. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    driver_loaded()(system)
    system.set_kernel_log(None)
    os.mkfifo(system.path("/dev/kmsg"))


scenario("the driver's time: the kernel log is a FIFO", kernel_log_fifo, first_step, fails=loaded(texts.LOCK_LOADED, None), modes=(True,))

heading("egpu_find() finds no eGPU, or several GPUs to choose from")


def second_gpu(system):
    """Builds the reference with a second NVIDIA GPU, below another of the switch's ports.

    It is needed for the scenarios of several GPUs. It is used for each of them.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


scenario("no box", lambda s: fakesys.reference(s, box=False), first_step, fails=NO_GPU, calls=EARLY)
scenario("several GPUs", second_gpu, first_step, fails=SEVERAL, calls=EARLY)
scenario("several GPUs, --gpu picks one", second_gpu, planned_run(), args=("4", "--gpu", GPU), modes=(True,))
scenario("--gpu an address not on the bus", fakesys.reference, first_step, fails=("gpu-not-found", texts.EGPU_NOT_FOUND.format(address="0000:05:00.0")), args=("4", "--gpu", "0000:05:00.0"), calls=EARLY)

heading("the GPU bound to a driver, or the port above it unreadable or not a switch's")


def bound(driver):
    """Gives a build of the reference whose GPU is bound to a driver.

    It is needed for the failure for a bound GPU. It is used by its scenarios.

    Args:
        driver: the driver's name.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as bound() was told.

        It is needed as the build bound() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.bind(GPU, driver)
    return build


scenario("bound to vfio-pci", bound("vfio-pci"), first_step, fails=("gpu-bound", texts.LOCK_GPU_BOUND.format(driver="vfio-pci")), calls=EARLY)
scenario("bound to a driver with control codes in its name", bound("bad\x1b[31mname"), first_step, fails=("gpu-bound", texts.LOCK_GPU_BOUND.format(driver="bad?[31mname")), calls=EARLY)


def port_silent(system):
    """Builds the reference whose port above the GPU reads as all ones.

    It is needed for the failure for a port egpuctl can't read. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the port reads as all ones", port_silent, first_step, fails=("port-unreadable", texts.LOCK_PORT_UNREADABLE.format(port=PORT)), calls=EARLY)

# A GPU in a slot below a root port, as in a desktop, with no switch above it: its two
# functions.
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"

# The desktop's PCI path, from the GPU up.
DESKTOP = [DESKTOP_GPU, ROOT_PORT]


def desktop(system):
    """Builds a desktop: a GPU in a slot right below a root port, with no switch above it.

    It is needed for the failure for a port that isn't an eGPU's, and --force. It is used for
    those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


scenario("a root port above the GPU", desktop, first_step, fails=("not-switch-port", texts.LOCK_NOT_SWITCH_PORT.format(port=ROOT_PORT, kind=texts.PCIE_TYPE_ROOT_PORT)), calls=EARLY)
scenario("a root port above the GPU, --force", desktop, planned_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]), args=("4", "--force"), modes=(True,))

heading("USB4 low-power states and the block file: the warnings")
scenario("CLx on", lambda s: fakesys.reference(s, clx=True), planned_run(warnings=(texts.LOCK_CLX_ON,)), modes=(True,))
scenario("no block file", lambda s: (fakesys.reference(s), s.set_block_file(None)), planned_run(warnings=(texts.LOCK_NOT_BLOCKED,)), modes=(True,))
scenario("CLx on and no block file", lambda s: (fakesys.reference(s, clx=True), s.set_block_file(None)), planned_run(warnings=(texts.LOCK_CLX_ON, texts.LOCK_NOT_BLOCKED)), modes=(True,))

heading("whether the block works, as modprobe --show-depends shows it: a warning in the checks, and the lock's fourth explanation where the driver is loaded")
# The warning when the block doesn't work.
SKIPPED = texts.HOST_BLOCK_SKIPPED.format(module="nvidia", loaded="nvidia")

# The warning after it, which says how to fix the block.
FIX = texts.HOST_BLOCK_FIX.format(block="/etc/modprobe.d/egpuctl-block.conf", softdep="/etc/modprobe.d/egpuctl-softdep.conf")

# The warning when the check fails.
UNCHECKED = texts.HOST_UNCHECKED_EXIT.format(module="nvidia", code=1)

# The calls of the lock's checks where the block's check stops at nvidia, the first module.
FIRST_CHECK = [SETTLE, SHOW[0]]


def driver_620(softdep=False):
    """Gives a change that adds the driver 620's softdeps, which make modprobe skip the block.

    It is needed for the scenarios in which the block doesn't work, or works again with the
    softdep file. It is used for each of them.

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


scenario("the driver 620's softdeps: the block doesn't work, a warning", then(fakesys.reference, driver_620()), planned_run(warnings=(SKIPPED, FIX)), modes=(True,), calls=FIRST_CHECK)
scenario("the driver 620's softdeps and the softdep file: it works, nothing said", then(fakesys.reference, driver_620(softdep=True)), planned_run(), modes=(True,))
scenario("CLx on, and the check fails: both warnings, in the checks' order", then(lambda s: fakesys.reference(s, clx=True), failing_check), planned_run(warnings=(texts.LOCK_CLX_ON, UNCHECKED)), modes=(True,), calls=FIRST_CHECK)
scenario("the driver loaded, both blocks in place, but the driver 620's softdeps: the explanation that modprobe gets past the block", then(driver_loaded(), driver_620()), lambda s, is_plan: first_step(s, is_plan) + [warn(SKIPPED), warn(FIX)], fails=loaded(texts.LOCK_LOADED_SKIPPED), calls=FIRST_CHECK)
scenario("the driver loaded, and the check fails: its warning, then the explanation for both blocks in place", then(driver_loaded(), failing_check), lambda s, is_plan: first_step(s, is_plan) + [warn(UNCHECKED)], fails=loaded(texts.LOCK_LOADED), calls=FIRST_CHECK, modes=(True,))

heading("GEN above what the link supports")
scenario("GEN 4 on a port of Gen3", reference_with(**{PORT: dict(max_speed=3, speed=3)}), lambda s, is_plan: checks(is_plan=is_plan), fails=("gen-too-high", texts.LOCK_GEN_TOO_HIGH.format(gen=4)))
scenario("GEN 3 on a port of Gen3", reference_with(**{PORT: dict(max_speed=3, speed=3)}), planned_run(gen=3), args=("3",), modes=(True,))


def gpu_silent(system):
    """Builds the reference whose GPU reads as all ones.

    Its highest speed then counts as 0, as one that can't be read does. It is needed for the
    failure for a GEN above the GPU's highest speed. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the GPU reads as all ones: its highest speed counts as 0, so any GEN is above it", gpu_silent, lambda s, is_plan: checks(is_plan=is_plan), fails=("gen-too-high", texts.LOCK_GEN_TOO_HIGH.format(gen=1)), args=("1",))

heading("H1: the target checked again before the first write")


def gpu_not_nvidia(system):
    """Builds the reference whose GPU's config space says it isn't NVIDIA's, though sysfs does.

    It is needed for H1's check before the first write. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.patch_config(GPU, fakesys.VENDOR_ID, 2, 0x1234)


scenario("the GPU doesn't answer as NVIDIA's: no register is written, and link --lock records its failure, which a plan doesn't", gpu_not_nvidia, lambda s, is_plan: (checks(is_plan=is_plan) + before(s, is_plan=is_plan) + [step(1, texts.LOCK_STEP_AWAKE + (texts.PLAN_STEP if is_plan else ""))]), fails=GPU_SILENT, record=lambda s: record_of(s, 4, GPU_SILENT, None))

# ---- systems for the plan and the run


def power_controls(system):
    """Builds the reference with power/control on already, missing, and odd.

    It is needed for step 1's writes and their plan. It is used for both.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")


def audio_silent(system):
    """Builds the reference whose GPU audio function reads as all ones.

    It is needed for a function that doesn't answer. It is used for the plan and the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE)


def audio_without_pcie(system):
    """Builds the reference whose GPU audio function has no PCI Express capability.

    It is needed for a function without the registers the lock writes. It is used for the plan and
    the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(GPU_AUDIO, fakesys.config_space(NVIDIA, 0x22eb, AUDIO).data)


def port_capability_at_end(system):
    """Builds the reference with the port's PCI Express capability at 0xf0 of its config space.

    That capability must lie within the first 256 bytes, and Link Control, Link Status and Link
    Control 2 are now past them: they can't be read, but the port's type and highest speed can.
    It is needed for the failure at the port's Link Control 2. It is used for the plan and the
    run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(PORT, fakesys.config_space(fakesys.INTEL, 0x5786, BRIDGE, system.pcie[PORT], exp_at=0xf0).data)


def gpu_lnkctl2_absent_after_checks(system):
    """Builds the reference with the GPU's PCI Express capability at 0xd0 of its config space.

    Of the capability's registers that egpuctl uses, only Link Control 2 is then past the first
    256 bytes, where it can't be read, so the run stops at it. It is needed for the failure at the
    GPU's Link Control 2. It is used for the plan and the run.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_config(GPU, fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU], exp_at=0xd0).data)


# Every register egpuctl reads in a device's capabilities, by setpci's names.
EVERY_REGISTER = ("CAP_EXP+02.w", "CAP_EXP+0c.l", ASPM, LINK_STATUS, LNKCTL2, L1SS)

# The registers that can't be read when the GPU audio function doesn't answer.
AUDIO_SILENT = {(GPU_AUDIO, r) for r in EVERY_REGISTER}

# Those that can't be read when the port's PCI Express capability is at 0xf0.
PORT_CUT = {(PORT, ASPM), (PORT, LINK_STATUS), (PORT, LNKCTL2)}

# The one that can't be read when the GPU's PCI Express capability is at 0xd0.
GPU_CUT = {(GPU, LNKCTL2)}

# ASPM on in every device on the path and every function of the GPU.
ASPM_ON = {
    PORT: dict(aspm=2),
    GPU: dict(aspm=3),
    GPU_AUDIO: dict(aspm=2),
    SWITCH: dict(aspm=1),
    ROOT_PORT: dict(aspm=2),
}

# L1 PM Substates Control 1 of every device but the switch, which has none; the port's has no
# enable bit set.
L1SS_ON = {
    GPU: dict(l1ss=0x4000000f),
    GPU_AUDIO: dict(l1ss=0x5),
    PORT: dict(l1ss=0x0),
    ROOT_PORT: dict(l1ss=0x3),
}

# Link Control 2 of the port and the GPU as a lock leaves it.
LOCKED = {PORT: dict(target=4, autonomous=False), GPU: dict(target=4, autonomous=False)}

heading("link --plan lock: each write of the five steps, worked out from the registers by the lock's rules")
# The model above, against the plan for the reference written out by hand, in texts.py's words.
REFERENCE_PLAN = [
    would_write("0000:03:00.0", "power/control=on", "auto", "on"),
    would_write("0000:02:00.0", "power/control=on", "auto", "on"),
    would_write("0000:01:00.0", "power/control=on", "auto", "on"),
    would_write("0000:00:01.1", "power/control=on", "auto", "on"),
    would_write("0000:03:00.0", "power/control=on", "on", "on"),
    would_write("0000:03:00.1", "power/control=on", "auto", "on"),
    would_write("0000:03:00.0", "CAP_EXP+10.w=0000:0003", "0040", "0040"),
    would_write("0000:03:00.1", "CAP_EXP+10.w=0000:0003", "0040", "0040"),
    would_write("0000:02:00.0", "CAP_EXP+10.w=0000:0003", "0040", "0040"),
    would_write("0000:01:00.0", "CAP_EXP+10.w=0000:0003", "0040", "0040"),
    would_write("0000:00:01.1", "CAP_EXP+10.w=0000:0003", "0040", "0040"),
    would_write("0000:02:00.0", "CAP_EXP+30.w=0024:002f", "0004", "0024"),
    would_write("0000:03:00.0", "CAP_EXP+30.w=0024:002f", "0005", "0024"),
    would_write("0000:02:00.0", "CAP_EXP+10.w=0020:0020", "0040", "0060"),
    texts.LOCK_WOULD_CHECK_LOCK.format(speed=texts.PCIE_SPEED_GEN4),
    texts.PROGRAM_WOULD_RUN.format(command="modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00"),
    texts.PROGRAM_WOULD_RUN.format(command="modprobe --ignore-install nvidia_modeset"),
    texts.PROGRAM_WOULD_RUN.format(command="modprobe --ignore-install nvidia_drm"),
    texts.PROGRAM_WOULD_RUN.format(command="modprobe --ignore-install nvidia_uvm"),
    texts.PROGRAM_WOULD_RUN.format(command="udevadm settle --timeout=30"),
    texts.LOCK_WOULD_CHECK_DRIVER,
    texts.PROGRAM_WOULD_RUN.format(command="nvidia-smi -pm 1"),
    texts.LOCK_WOULD_KEEP_CLOCKS,
    texts.LOCK_WOULD_RECORD.format(file="/run/egpuctl/state.json"),
]
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    reference_system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
    modelled = [what[0] for kind, *what in plan(reference_system)[0] if kind == "info"]
if modelled == REFERENCE_PLAN:
    ok(f"the model of the lock's rules gives the reference's plan, as written out by hand: {len(modelled)} lines")
else:
    fail("the model of the lock's rules for the reference", "\n".join(f"got  {g!r}\nwant {w!r}" for g, w in zip(modelled, REFERENCE_PLAN) if g != w))

for gen in (4, 1, 2, 3):
    scenario(f"the reference, GEN {gen}", fakesys.reference, planned_run(gen=gen), args=(str(gen),), modes=(True,))
scenario("ASPM on everywhere: the retrain starts from the port with ASPM off", reference_with(**ASPM_ON), planned_run(), modes=(True,))
scenario("L1 PM Substates, enabled and not", reference_with(**L1SS_ON), planned_run(), modes=(True,))
scenario("Link Control 2 locked already, as the lock leaves it", reference_with(**LOCKED), planned_run(), modes=(True,))
scenario("power/control on already, missing, and odd", power_controls, planned_run(), modes=(True,))
scenario("nvidia-smi not installed", lambda s: (fakesys.reference(s), s.add_program("nvidia-smi", installed=False)), planned_run(smi=False), modes=(True,))
scenario("a GPU function that doesn't answer: a warning, and the run goes on, as the lock needs only the GPU and the port", audio_silent, planned_run(unreadable=AUDIO_SILENT), modes=(True,))
scenario("a GPU function without a PCI Express capability", audio_without_pcie, planned_run(absent={GPU_AUDIO}), modes=(True,))
scenario("the port's Link Control 2 can't be read: the failure, after a warning", port_capability_at_end, planned_run(unreadable=PORT_CUT), fails=lambda s: plan(s, unreadable=PORT_CUT)[1], modes=(True,))
scenario("the GPU's Link Control 2 can't be read: the failure, after a warning", gpu_lnkctl2_absent_after_checks, planned_run(unreadable=GPU_CUT), fails=lambda s: plan(s, unreadable=GPU_CUT)[1], modes=(True,))

heading("link --lock: steps 1 to 3, the lock; the fake modprobe loads nothing")
# The model above, against the reference's run written out by hand: the lock on the port and the
# GPU, the retrain on the port, each byte that changes, power/control "on" on every device on
# the path and every function of the GPU, in step 1 and again in step 4, the programs called,
# the lines of steps 4 and 5, and the lock record. These are the bytes that change, as (offset,
# before, after).
REFERENCE_BYTES = {PORT: [(0x80, 0x40, 0x60), (0xa0, 0x04, 0x24)], GPU: [(0xa0, 0x05, 0x24)]}

# The devices whose power/control the run writes, in steps 1 and 4 each.
REFERENCE_AWAKE = [GPU, PORT, SWITCH, ROOT_PORT, GPU, GPU_AUDIO]

# The programs called, in order.
REFERENCE_CALLS = [
    ("udevadm", ["settle", "--timeout=10"]),
    # The block's check.
    ("modprobe", ["--show-depends", "nvidia"]),
    ("modprobe", ["--show-depends", "nvidia_modeset"]),
    ("modprobe", ["--show-depends", "nvidia_drm"]),
    ("modprobe", ["--show-depends", "nvidia_uvm"]),
    # The journal synced right before the retrain (R4).
    ("journalctl", ["--sync"]),
    ("sync", []),
    # And before loading the driver (R4).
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

# The state once the link is locked, as step 4 shows it, in texts.py's words.
REFERENCE_LOCKED = [
    texts.LINK_NOW.format(link=texts.PCIE_LINK.format(speed=texts.PCIE_SPEED_GEN4, width=4), gpu_max=texts.PCIE_SPEED_GEN5, port_max=texts.PCIE_SPEED_GEN4),
    *(texts.LINK_DEVICE.format(device=device, lnkctl2=texts.PCIE_LNKCTL2.format(target=texts.PCIE_SPEED_GEN4, autonomous=texts.PCIE_AUTONOMOUS_OFF), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE) for device in ("0000:02:00.0", "0000:03:00.0")),
]

# The lines of steps 4 and 5.
REFERENCE_END = ([step(4, texts.LOCK_STEP_DRIVER)] + [info(text) for text in REFERENCE_LOCKED] + [step(5, texts.LOCK_STEP_CLOCKS.format(clocks="none")), info(texts.LOCK_DEFAULT_CLOCKS), info(texts.LOCK_DONE.format(gen=4, clocks="none"))])

# The lock record, without its inode, time and uptime.
REFERENCE_RECORD = dict(v=1, version="1.0.0-dev", gpu=GPU, port=PORT, gen=4, clocks="none", ok=True, code="done", text=texts.LOCK_DONE.format(gen=4, clocks="none"), port_lnkctl2=0x24, gpu_lnkctl2=0x24)
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    reference_system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
    stops = model_run(reference_system)
    whole = model_run(reference_system, load=Load())
    files = changed_files(reference_system, whole.registers, [])
    modelled = {}
    for device in (PORT, GPU, SWITCH, ROOT_PORT, GPU_AUDIO):
        path = reference_system.config_path(device)
        with open(path, "rb") as f:
            data = f.read()
        new = files.get(path, data)
        modelled[device] = [(i, a, b) for i, (a, b) in enumerate(zip(data, new)) if a != b]
    modelled = {device: diff for device, diff in modelled.items() if diff}
    record = dict(whole.record)
    inode_right = record.pop("inode") == reference_system.inode(GPU)

# nvidia's load, the call at which a run stops when the fake modprobe loads nothing.
NVIDIA_LOAD = next(call for call in REFERENCE_CALLS if call[1][:2] == [IGNORE_INSTALL, "nvidia"])
if (stops.failure, stops.calls[-1], stops.awake) == (LOAD_FAILED, NVIDIA_LOAD, REFERENCE_AWAKE):
    ok("the model of the lock's rules: with nothing loaded, the reference's run stops at nvidia's load")
else:
    fail("the model of the lock's rules, nothing loaded", f"end {stops.failure}, last call {stops.calls[-1]}, power/control {stops.awake}")

# The modelled run's last events, those of steps 4 and 5.
tail = whole.events[-len(REFERENCE_END):]
if (modelled, whole.awake, whole.calls, whole.failure, whole.modules, tail, record, inode_right) == (REFERENCE_BYTES, REFERENCE_AWAKE * 2, REFERENCE_CALLS, None, MODULES, REFERENCE_END, REFERENCE_RECORD, True):
    ok(f"the model of the lock's rules gives the reference's whole run, as written out by hand: 3 bytes, {len(REFERENCE_AWAKE) * 2} power/control writes, {len(REFERENCE_CALLS)} programs, the lines of steps 4 and 5, and the lock record")
else:
    fail("the model of the lock's rules for the reference's whole run", f"bytes {modelled}, power/control {whole.awake}, calls {whole.calls}, end {whole.failure}, modules {whole.modules}, last lines {tail}, record {record}, inode right {inode_right}")

scenario("the reference", fakesys.reference, **real_run())
scenario("GEN 3: the link stays at Gen4, so the lock didn't take effect", fakesys.reference, **real_run(gen=3), args=("3",))
scenario("the link trained below GEN: a warning", reference_with(**{GPU: dict(speed=3)}), **real_run())
scenario("ASPM on everywhere: turned off, and the links' lines say so", reference_with(**ASPM_ON), **real_run())
scenario("L1 PM Substates, enabled and not: the enable bits off", reference_with(**L1SS_ON), **real_run())
scenario("Link Control 2 locked already, as the lock leaves it", reference_with(**LOCKED), **real_run())


def power_control_folder(system):
    """Builds the reference whose port's power/control is a folder.

    egpuctl's check says that it may write there, but the write fails. It is needed for the
    warning when a device can't be kept awake. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_folder(f"/sys/{system.devices[PORT]}/power/control")


def power_states(system):
    """Builds the reference with power states other than D0 on the path.

    The root port is in D3hot, the switch's state has a control code in it, and the port has no
    power_state. It is needed for the warnings about power states. It is used for those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, "D3\x1bcold")
    system.set_power_state(PORT, None)


scenario("power/control on already, missing, and odd", power_controls, **real_run())
scenario("power/control a folder: a warning", power_control_folder, **real_run())
scenario("power states other than D0: their warnings", power_states, **real_run())
scenario("a root port above the GPU, --force", desktop, **real_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]), args=("4", "--force"))
scenario("the link keeps training: its two warnings, after the waits (R1)", reference_with(**{PORT: dict(training=True)}), **real_run(), outputs=(False,), seconds=(WAITS, WAITS + 3))

heading("registers that can't be read: a warning, and the run goes on, or a failure in the lock")
scenario("a GPU function that doesn't answer: a warning, and the run goes on, as the lock needs only the GPU and the port", audio_silent, **real_run(unreadable=AUDIO_SILENT))
scenario("a GPU function without a PCI Express capability", audio_without_pcie, **real_run(absent={GPU_AUDIO}))
scenario("the port's Link Control 2 can't be read: the failure, after a warning", port_capability_at_end, **real_run(unreadable=PORT_CUT))
scenario("the GPU's Link Control 2 can't be read: the failure, after a warning", gpu_lnkctl2_absent_after_checks, **real_run(unreadable=GPU_CUT))

heading("writes the kernel refuses: a warning, and the run goes on, or a failure")


def port_read_only_at_sync(system):
    """Builds the reference whose port's config file turns read-only at the sync before the retrain.

    It is needed for the failure at the retrain. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    config = config_file(PORT)
    system.add_program("journalctl", at_sync(f'[[ -w {config} ]] && mount --bind -o ro {config} {config}\n'))


scenario("a GPU function's writes fail: a warning, and the run goes on", fakesys.reference, **real_run(read_only={GPU_AUDIO}), prefix=read_only(GPU_AUDIO))
scenario("the GPU's writes fail: the failure at its Link Control 2", fakesys.reference, **real_run(read_only={GPU}), prefix=read_only(GPU))
scenario("the port's writes fail from the sync on: the failure at the retrain", port_read_only_at_sync, **real_run(read_only_at_sync={PORT}))

heading("the lock checked after the retrain: the GPU must come back")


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

heading("H1: the target checked again before the retrain, after the sync")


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
    """Builds the reference whose GPU goes away and comes back at the sync.

    It is needed for H1's check before the retrain. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.add_program("journalctl", at_sync(gpu_comes_back(system)))


# The port the GPU moves below: another of the switch's downstream ports.
MOVED_BELOW = "0000:02:01.0"


def gpu_moved_at_sync(system):
    """Builds the reference whose GPU's folder moves below another port at the sync.

    Its symbolic link in /sys/bus/pci/devices then leads there. It is the same folder, so it has
    the same inode, but another parent. It is needed for H1's check of the port above the GPU. It
    is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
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
scenario("the port turns into an upstream port at the sync", writes_at_sync(port_upstream), **real_run(at_sync=port_upstream, changed_at_sync=("not-switch-port", texts.LOCK_NOT_SWITCH_PORT.format(port=PORT, kind=texts.PCIE_TYPE_UPSTREAM))))

heading("R3: Ctrl+C and termination signals held from the lock's first write until it is checked")


def signal_at_sync(name):
    """Gives a build of the reference whose fake journalctl sends egpuctl a signal at each sync.

    The first is the one before the retrain, in the middle of the lock. It is needed for R3. It is
    used for each signal.

    Args:
        name: the signal's name without SIG, such as "INT".

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference on a fake system, as signal_at_sync() was told.

        It is needed as the build signal_at_sync() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.add_program("journalctl", at_sync(f"kill -{name} $PPID\n"))
    return build


scenario("Ctrl+C during the lock: the lock goes on, then the run stops", signal_at_sync("INT"), **real_run(after_lock=interrupted("SIGINT")), prefix=DEFAULT_SIGNALS)
scenario("SIGTERM during the lock: the same", signal_at_sync("TERM"), **real_run(after_lock=interrupted("SIGTERM")), prefix=DEFAULT_SIGNALS)
scenario("SIGHUP during the lock, ignored as under nohup: it stops nothing", signal_at_sync("HUP"), **real_run(), prefix=NOHUP)

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
    system.add_program("udevadm", "kill -INT $PPID\n")
    want_after = expected_files(system, everything(system), {}, True)
    got = run([*DEFAULT_SIGNALS, egpuctl, "link", "--lock", "4"], system.root)
    untouched = everything(system) == want_after
if got == (128 + signal.SIGINT, b"", b"", [], [SETTLE]) and untouched:
    ok("Ctrl+C before the lock, during udevadm settle: egpuctl ends at once, as nothing has changed yet, and nothing is written but the run lock")
else:
    fail("Ctrl+C before the lock", f"got {got}, files as expected: {untouched}")

heading("step 4: the driver, loaded with modprobe --ignore-install, and its checks once it is loaded")
# What a failed load of nvidia prints.
NOT_INSERTED = "modprobe: ERROR: could not insert 'nvidia': No such device\n"

# What a failed load of nvidia_uvm prints: two lines.
UVM_MISSING = (
    "modprobe: FATAL: Module nvidia_uvm not found in directory /lib/modules/7.2.9-1-MANJARO\n"
    "modprobe: a second line\n"
)


def driver_changes_lnkctl2(system):
    """Gives Link Control 2 of the port and the GPU as the driver might leave them.

    In the port's, the lock's Hardware Autonomous Speed Disable is clear, and a bit outside the
    lock's mask is set; the GPU's is back at Gen5, autonomous speed changes on. It is needed for
    the warnings, and to show that the lock is written again. It is used as a Load's at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(PORT, LNKCTL2): 0x0044, (GPU, LNKCTL2): 0x0005}


def driver_turns_aspm_on(system):
    """Gives ASPM L1 on the GPU and on the root port, as the driver might turn it on.

    It is needed for the warning, and ASPM off again on every link. It is used as a Load's
    at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(GPU, ASPM): 0x0042, (ROOT_PORT, ASPM): 0x0042}


def gpu_lnkctl2_cut(system):
    """Gives a config file for the GPU in which Link Control 2 can't be read.

    Its PCI Express capability is at 0xd0, so Link Control 2 is past the first 256 bytes; the
    registers hold what they start out with. It is needed for the warning when Link Control 2 can't
    be read once the driver is loaded. It is used as a Load's replace.

    Args:
        system: the FakeSystem.

    Returns:
        {GPU: (the file's bytes, the registers that can't be read there)}.
    """
    return {GPU: (fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU], exp_at=0xd0).data, {LNKCTL2})}


def gpu_all_ones(system):
    """Gives the GPU's config file as all ones: it no longer answers.

    It is needed for the failure once the driver is loaded. It is used as a Load's replace.

    Args:
        system: the FakeSystem.

    Returns:
        {GPU: (the file's bytes, the registers that can't be read there)}.
    """
    return {GPU: (b"\xff" * fakesys.CONFIG_SIZE, set(EVERY_REGISTER))}


def gpu_link_at_gen5(system):
    """Gives the GPU's link at Gen5, as the driver might retrain it.

    It is needed for the warning for a link above GEN. It is used as a Load's at_load.

    Args:
        system: the FakeSystem.

    Returns:
        The registers, {(device, register): value}.
    """
    return {(GPU, LINK_STATUS): system.pcie[GPU].registers()[LINK_STATUS][3] & ~0xf | 5}


scenario("the reference: the driver loads", fakesys.reference, **real_run(load=Load()))
scenario("nvidia doesn't load: modprobe's message, then the failure", fakesys.reference, **real_run(load=Load(fails=("nvidia",), output=NOT_INSERTED, exits=1)))
scenario("nvidia_uvm doesn't load: modprobe's lines as one warning, then egpuctl's, and the run goes on", fakesys.reference, **real_run(load=Load(fails=("nvidia_uvm",), output=UVM_MISSING, exits=1)), outputs=(False,))
scenario("modprobe fails, but the modules are there: the driver counts as loaded, as /sys/module shows it", fakesys.reference, **real_run(load=Load(exits=1)), outputs=(False,))
scenario("the driver changes Link Control 2, and power states other than D0: the warnings, the lock written again", power_states, **real_run(load=Load(at_load=driver_changes_lnkctl2)), outputs=(False,))
scenario("the driver turns ASPM on: turned off again on every link, L1 substates too", reference_with(**L1SS_ON), **real_run(load=Load(at_load=driver_turns_aspm_on)), outputs=(False,))
scenario("the GPU's Link Control 2 can't be read after the load: a warning, and the run goes on", fakesys.reference, **real_run(load=Load(replace=gpu_lnkctl2_cut)), outputs=(False,))
scenario("the link above GEN after the load: a warning, and the run goes on", fakesys.reference, **real_run(load=Load(at_load=gpu_link_at_gen5)), outputs=(False,))
scenario("the port's link goes down as the driver loads: the failure", fakesys.reference, **real_run(load=Load(at_load=port_link_down)), outputs=(False,))

heading("H1 once the driver is loaded, before step 4's writes: the lock is lost")
scenario("the GPU doesn't answer once the driver is loaded: the failure, nothing more written", fakesys.reference, **real_run(load=Load(replace=gpu_all_ones, changed=GPU_LOST_AFTER_LOAD)), outputs=(False,))
scenario("the GPU comes back as the driver loads", fakesys.reference, **real_run(load=Load(script=gpu_comes_back, changed=GPU_GONE_LOADED)), outputs=(False,))
scenario("the port turns into an upstream port as the driver loads", fakesys.reference, **real_run(load=Load(at_load=port_upstream, changed=PORT_CHANGED_LOADED)), outputs=(False,))

heading("R3 while the driver loads: signals held until it is checked, then the run stops")
scenario("Ctrl+C as the driver loads: step 4 goes on, then the run stops before the clocks", fakesys.reference, **real_run(load=Load(script="kill -INT $PPID\n", interrupted="SIGINT")), prefix=DEFAULT_SIGNALS, outputs=(False,))
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
    real_run(load=Load())["setup"](system)
    system.add_program("nvidia-smi", "kill -INT $PPID\n")
    rc, out, _, _, calls = run([*DEFAULT_SIGNALS, egpuctl, "link", "--lock", "4"], system.root)
    recorded = os.path.lexists(record_path(system))
    loaded_all = all(os.path.isdir(os.path.join(system.sys, "module", m)) for m in MODULES)
if (rc, calls[-1], recorded, loaded_all) == (128 + signal.SIGINT, smi_call(PERSISTENCE), False, True) and out.endswith(f"{texts.OUTPUT_BULLET}5/5 {texts.LOCK_STEP_CLOCKS.format(clocks=CLOCKS)}\n".encode()):
    ok("Ctrl+C in step 5: egpuctl ends at once, as signals are held only through step 4; the driver is loaded, and no lock record is written")
else:
    fail("Ctrl+C in step 5", f"exit {rc}, last call {calls[-1:]}, recorded {recorded}, modules {loaded_all}, stdout ends {out[-60:]!r}")

heading("step 5: persistence mode, as set_clocks() turns it on; the clocks stay at driver defaults")
scenario("persistence mode fails: a warning, and the run goes on", fakesys.reference, **real_run(load=Load(), smi=Smi(pm=1)), outputs=(False,))
scenario("neither udevadm nor nvidia-smi installed: no settle, and a warning", fakesys.reference, **real_run(load=Load(), smi=None, udevadm=False), outputs=(False,))

heading("H7: one egpuctl at a time changes the system, through the run lock in /run/egpuctl")
for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
        with system.hold_run_lock():
            snapshot = everything(system)
            out, err, journal = expected([], json_mode, BUSY)
            check(f"link --lock while another egpuctl holds the run lock: busy, right after the preflight{', --json' if json_mode else ''}", [egpuctl, "link", "--lock", "4"] + (["--json"] if json_mode else []), 1, out, err, journal, root=system.root, calls=SYNC)
            if everything(system) != snapshot:
                changed.append(f"busy{', --json' if json_mode else ''}")
# The run locks taken, as another egpuctl would hold them, until the scenario has run.
held = []
scenario("link --plan lock while another egpuctl holds the run lock: the same output, as a plan takes none", fakesys.reference, planned_run(), modes=(True,), setup=lambda s: held.append(s.hold_run_lock()))
# Only once its runs are over: closed earlier, a lock would no longer be held during them.
settle()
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
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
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

heading("the lock record: written from step 1 on, and whole, as a file all can read and only root can write (S6)")
# Runs egpuctl with the umask 077.
UMASK = ("/usr/bin/bash", "-c", 'umask 077; exec "$@"', "umask")


def run_folder_closed(system):
    """Builds the reference with /run/egpuctl there already, but closed to all except root.

    It is needed to show that the run opens it to all. It is used once.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    os.makedirs(run_folder(system), mode=0o700)
    os.chmod(run_folder(system), 0o700)


scenario("umask 077, and /run/egpuctl closed to others: the folder and the record readable by all, whatever the umask", run_folder_closed, **real_run(), prefix=UMASK)
scenario("the record a link to another file: the link replaced, never followed", lambda s: (fakesys.reference(s), fakesys.write(os.path.join(run_folder(s), "mine"), "mine\n"), os.symlink("mine", record_path(s))), **real_run())


def record_folder(system):
    """Builds the reference with a folder where the record goes, so that it can't be written.

    It is needed to show that the run's own result stands. It is used for the terminal and
    --json.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    fakesys.write(os.path.join(record_path(system), "inside"), "")


for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        record_folder(system)
        model = real_run()
        want = (checks(is_plan=False) + before(system, is_plan=False) + model_run(system).events + [warn(texts.RECORD_WRITE_FAILED.format(file=RECORD_FILE, reason="Is a directory"))])
        out, err, journal = expected(want, json_mode, LOAD_FAILED)
        check(f"a folder where the record goes: a warning, the run's own result stands{', --json' if json_mode else ''}", [egpuctl, "link", "--lock", "4"] + (["--json"] if json_mode else []), 1, out, err, journal, root=system.root, calls=model["calls"](system) + SYNC)
        leftovers = [name for name in os.listdir(run_folder(system)) if name.startswith("state.json.")]
        if leftovers:
            changed.append(f"a folder where the record goes: {leftovers}")
for name, bad, reason in (
    ("/run/egpuctl a link", "folder", "Not a directory"),
    ("the run lock's file a link", "lock", "Too many levels of symbolic links"),
    ("the run lock's file a folder", "lock folder", "Is a directory"),
):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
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
        failure = ("file-write-failed", texts.RUNLOCK_FAILED.format(file="/run/egpuctl/lock"))
        out, err, journal = expected([warn(texts.FILES_ERROR.format(file=path, reason=reason))], False, failure)
        check(f"{name}: the run stops right after the preflight, as it can't take the run lock", [egpuctl, "link", "--lock", "4"], 1, out, err, journal, root=system.root, calls=SYNC)
        if everything(system) != snapshot:
            changed.append(name)

heading("the lock record: status reads it back, and a second run leaves it as it was")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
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
if (rc, lock, again[0], kept) == (0, want_lock, 1, written) and again[2].endswith(f"\n[X] {loaded(texts.LOCK_LOADED, None)[1]}\n".encode()):
    ok("status finds the record of a run that locked the link, and it applies; a second run stops, the driver loaded, and leaves the record as it was")
else:
    fail("the record as status reads it", f"exit {rc}, lock {lock}, second run {again[:3]}, record kept {kept == written}")

heading("the closing text, when stdout is a terminal")


def read_terminal(fd, chunks):
    """Reads what a run writes to a terminal, until every process has closed the terminal.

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
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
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

# The closing text for the lock at Gen4, as it follows the messages.
ready = ("\n" + texts.LOCK_READY.format(speed=speed(4)) + "\n").encode()
if (rc, shown, err, journal) == (0, want_out + ready, want_err, want_journal):
    ok("on a terminal, the closing text, after a blank line, and not in the journal")
else:
    fail("the closing text on a terminal", f"exit {rc}, stdout ends {shown[-400:]!r}, want {ready!r}, stderr {err!r:.200}")

heading("R4: the journal synced right before the retrain, after the lock's writes, and before loading the driver")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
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
# At the first sync the lock is written on both ends, the retrain not yet; at the next two, the
# retrain is too. The second sync comes right before nvidia's modprobe.
if rc == 1 and seen == [(0x0024, 0x0024, 0x0040), (0x0024, 0x0024, 0x0060), (0x0024, 0x0024, 0x0060)] and calls[syncs[1] + 2][0] == "modprobe":
    ok("the sync before the retrain comes after Link Control 2 of the port and the GPU, and before Retrain Link; the next one right before loading the driver")
else:
    fail("the syncs of R4", f"exit {rc}, calls {calls}, at each sync {seen}")

heading("the fake system's files after the runs above")
# Every run must be over before what they changed is summed up.
settle()
if changed:
    fail("every run changes what it must, and a plan nothing", "not as expected after: " + ", ".join(sorted(changed)))
else:
    ok(f"{scenarios} runs changed only what they must, a plan nothing, and a run its checks stopped only the run lock: every file is compared, except the record of the programs' calls and /run/mount")

heading("JSON lines, and R2: nobody reads stdout; a run still finishes and logs it all")
for args in (
    ["--plan", "lock", "4", "--json"],
    ["--lock", "4", "--json"],
    ["--lock", "fast", "--json"],
):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
        check_json_lines("link " + " ".join(args), run([egpuctl, "link"] + args, system.root)[1])
for is_plan, label in ((True, "link --plan lock 4 --json"), (False, "link --lock 4 --json")):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
        model = real_run(load=Load())
        if not is_plan:
            model["setup"](system)
        before_run = everything(system)
        if is_plan:
            want_events, want_end, want_done = planned_run()(system, True), None, None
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
            rc, _, err, journal, calls = run([egpuctl, "link", *(["--plan", "lock"] if is_plan else ["--lock"]), "4", "--json"], system.root, stdout=write_end)
        finally:
            os.close(write_end)
        ended = clocks_now()
        after_run = everything(system)
        if want_record is not None:
            want_after[record_path(system)] = record_state(after_run.get(record_path(system)), want_record, started, ended)
    if (rc, err, journal, calls, after_run == want_after) == (0, b"", want_journal, want_calls, True):
        ok(f"{label} into a closed pipe: exit {rc}, the whole journal, every program called" + ("" if is_plan else ", every write made, the lock record"))
    else:
        fail(f"{label} into a closed pipe", f"exit {rc}, stderr {err!r:.200}, journal {journal[:3]}..., calls {calls}, files as expected {after_run == want_after}")

finish()
