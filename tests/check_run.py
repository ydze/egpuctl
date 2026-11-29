"""check_run.py EGPUCTL V4: egpuctl run on fake systems: v4's checks and five steps, the dry run,
the run lock and the lock record.

Builds this laptop in many states and runs run on each, on the terminal and with --json, each
on a fresh system. stdout, stderr, the journal, the programs called and every file of the fake
system afterwards are compared byte for byte with what v4 does, apart from the changes under
Feature parity in docs/DESIGN.md. v4's messages, its step titles, its writes in setpci's
notation, its waits, its modules and its nvidia-smi calls are taken from V4 itself, with
egpuctl's commands where v4 named its own.

The checks, in v4's order: the command line, not root and kernel lockdown (v4's preflight),
udevadm settle, the driver loaded already (each of v4's three explanations, with the time from
the kernel log or without it), no eGPU, a GPU bound to a driver, the port above it, USB4
low-power states and the block file, and GEN above the link's speed.

Without --dry-run, v4's five steps. What the run writes, says, runs and records is worked out
here from the fake devices' registers by v4's rules (model_run()), a model checked against this
laptop's run written out by hand; every file must then hold exactly what the run wrote, the
lock record too. Here the fake system doesn't play the hardware's part (the comparison harness,
check_harness.py, has hardware.py do that, with v4 as the reference): a register keeps what is
written to it, and the link never retrains. So fake programs stand in, inside the test's
namespace, while egpuctl waits for them. The fake journalctl, which
the run starts right before the retrain (R4), changes the fake system as the hardware or the
kernel would, or sends egpuctl a signal (R3): the link goes down, the GPU comes back or moves,
the port turns into another kind, its config file turns read-only. The fake modprobe loads
nothing unless a scenario says so, so a run that gets through step 3 stops at step 4 with v4's
driver-load-failed, without step 4's waits. Where it loads the modules, their folders appear in
/sys/module, and as nvidia loads it acts as the driver might: it changes Link Control 2 or ASPM,
takes the link down, brings the GPU back, or sends a signal. The fake nvidia-smi answers step
5's calls.

The dry run: each write v4's five steps would make, with what is there and what the write would
leave, by the same rules (plan()); the programs they would run; and registers that can't be
written. A dry run changes no file, and runs no program but udevadm settle, and the journal's
sync after a failure.

Then the run lock (H7): a run while another egpuctl holds it stops with busy, as does a run,
prepare or undo started while a run goes on; a dry run takes none. The lock record: written
from step 1 on, root's and readable by all whatever the umask, with a link or a folder in its
way; a run that stops in its checks leaves it as it was; status reads it back. Last, v4's
closing text on a terminal, R4's syncs, and R2: a run finishes when nobody reads what it prints.
"""
import dataclasses
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check, check_json_lines, fail, finish, ok, result, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT,  # noqa: E402
                     SWITCH, TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, VGA,
                     Pcie)

egpuctl, v4 = sys.argv[1], sys.argv[2]

LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]     # this laptop's PCI path, from the GPU up
LAPTOP_FUNCTIONS = [GPU, GPU_AUDIO]
SETTLE = ("udevadm", ["settle", "--timeout=10"])
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")
STEPS = 5
VERSION = "1.0.0-dev"
RECORD_FILE = "/run/egpuctl/state.json"

# The registers run writes and checks, by setpci's names
ASPM, LINK_STATUS, LNKCTL2, L1SS = "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+30.w", "ECAP_L1PM+08.l"

# ---- v4 itself: its messages and what it writes, as egpuctl must say and do them

script = open(v4, encoding="utf-8").read()


def from_v4(pattern, lines=False):
    """The first group of PATTERN in v4's script, which spans several LINES or one"""
    match = re.search(pattern, script, re.M | (re.S if lines else 0))
    if match is None:
        sys.exit(f"check_run.py: v4 has no {pattern!r}")
    return match.group(1)


def as_egpuctl(text):
    """v4's TEXT as egpuctl words it (Feature parity): where v4 named its own commands,
    egpuctl's, with prepare for v4's install, and egpuctl's journal tag for v4's"""
    return (text.replace("'$CMD install' (or 'prepare')", "'$CMD prepare'")
            .replace("$CMD install", "$CMD prepare")
            .replace("$CMD", "sudo egpuctl")
            .replace("|egpu-linklock'", "|egpuctl'"))


GEN_MESSAGE = from_v4(r'die "(GEN must be 1, 2, 3 or 4)"')
CLOCKS_MESSAGE = from_v4(r'die "(CLOCKS must be low, p0 or none)"')
NOT_ROOT = ("not-root", from_v4(r'die "(Please run with sudo\.)"'))
LOCKDOWN = ("lockdown", from_v4(r'die "(Kernel lockdown is on .*?)"'))
LOADED_NO_BLOCK = as_egpuctl(from_v4(r'if ! modconf_active; then\n\s*die "(.*?)"$', True))
LOADED_NO_BLACKLIST = as_egpuctl(from_v4(r'elif ! cmdline_active; then\n\s*die "(.*?)"$',
                                         True))
LOADED = as_egpuctl(from_v4(r'^  else\n\s*die "(The NVIDIA driver .*?)"$', True))
WHEN = from_v4(r'when="( \(it was loaded \$\{t\} s after boot\))"')
NO_GPU = ("no-gpu", from_v4(r'die "(No NVIDIA GPU on the PCI bus\..*?)"'))
NOT_FOUND = from_v4(r"die \"(GPU address '\$GPU' not found)\"")
BOUND = as_egpuctl(from_v4(r'die "(The GPU is already bound .*?)"$'))
PORT_UNREADABLE = from_v4(r'die "(Cannot read the PCIe capability of \$DSP)"')
NOT_SWITCH = from_v4(r'\|\| die "(\$DSP above the GPU is a .*)"$')
CLX = as_egpuctl(from_v4(r'&& warn "(USB4 low-power states .*)"$'))
NOT_BLOCKED = as_egpuctl(from_v4(r'modconf_active \|\| warn "(.*)"$'))
GPU_LINE = from_v4(r'log "(GPU \$GPU \(functions: .*)"$')
PATH_LINE = from_v4(r'log "(Path from GPU to the laptop: .*)"$')
GEN_TOO_HIGH = from_v4(r'die "(Gen\$gen is above what this link supports)"')
LNKCTL2_FAILED = from_v4(r'die "(Could not write Link Control 2 on \$DSP)"')
RETRAIN_FAILED = from_v4(r'die "(Could not trigger link retraining on \$DSP)"')
SMI_MISSING = from_v4(r'warn "(nvidia-smi not found; clocks untouched)"')

# Steps 1 to 3 as the run makes them: keep_awake()'s warnings, report_link(), and step 3's
# warnings and failures
AWAKE_FAILED = from_v4(r'warn "(Could not disable runtime suspend on \$dev)"')
NOT_D0 = from_v4(r'warn "(\$dev is in power state \$s \(expected D0\))"')
LINK_REPORT = from_v4(r'^report_link\(\) \{ log "(.*)"; \}$')
STILL_TRAINING = from_v4(r'wait_training \|\| warn "(Link was still training .*?)"$')
TRAINING_TIMEOUT = from_v4(r'wait_training \|\| warn "(Link did not report .*?)"$')
GPU_LOST = ("gpu-lost-after-retrain",
            from_v4(r'check_alive \|\| die "(The GPU did not come back .*?)"$'))
LOCK_NOT_TAKEN = from_v4(r'\(\( cur <= gen \)\) \|\| die "(.*)"$')
BELOW_GEN = from_v4(r'\(\( cur == gen \)\) \|\| warn "(.*)"$')

# Step 4: load_mod()'s failures, then the checks once the driver is loaded
LOAD_FAILED = ("driver-load-failed", from_v4(r'load_mod nvidia \S+ \|\| die "(.*?)"$'))
MODULE_FAILED = from_v4(r'load_mod "\$m" \|\| warn "(.*?)"$')
LNKCTL2_UNREADABLE = from_v4(r'warn "(Cannot read Link Control 2 of \$dev)"')
LNKCTL2_CHANGED = from_v4(r'warn "(The driver changed Link Control 2 on \$dev; .*?)"')
ASPM_BACK = from_v4(r'warn "(ASPM was re-enabled on \$dev; .*?)"')
GPU_LOST_AFTER_LOAD = ("gpu-lost-after-load",
                       from_v4(r'check_alive \|\| die "(The GPU stopped answering .*?)"$'))
ABOVE_LOCK = from_v4(r'\(\( cur <= gen \)\) \|\| warn "(.*)"$')

# Step 5, v4's set_clocks(), and the end of the run
PM_FAILED = from_v4(r'nvidia-smi -pm 1 .*\|\| warn "(.*?)"$')
DEFAULT_CLOCKS = from_v4(r'none\) log "(.*?)" ;;')
LOW_DONE = from_v4(r'nvidia-smi -lgc 210,1000 .*?then log "(.*?)";')
LOW_FAILED = from_v4(r'nvidia-smi -lgc 210,1000 .*?else warn "(.*?)";')
POWER_DONE = from_v4(r'nvidia-smi -pl "\$pl" .*?then log "(.*?)";')
POWER_FAILED = from_v4(r'nvidia-smi -pl "\$pl" .*?else warn "(.*?)";')
POWER_UNREADABLE = from_v4(r'warn "(Could not read the minimum power limit)"')
P0_DONE = from_v4(r'nvidia-smi -lgc "\$lo,\$mg" .*?then log "(.*?)";')
P0_FAILED = from_v4(r'nvidia-smi -lgc "\$lo,\$mg" .*?else warn "(.*?)";')
MEMORY_DONE = from_v4(r'nvidia-smi -lmc "\$mm,\$mm" .*?then log "(.*?)";')
MEMORY_FAILED = from_v4(r'nvidia-smi -lmc "\$mm,\$mm" .*?else warn "(.*?)";')
MAX_UNREADABLE = from_v4(r'warn "(Could not read the maximum clocks; .*?)"')
SETUP_FINISHED = from_v4(r'log "(Setup finished: .*?)"$')
# v4's closing text, which it prints when stdout is a terminal; egpuctl's names itself where
# v4 said "this script", with its journal tag
READY = (from_v4(r'cat <<EOF\n\n(== Ready\..*?)\nEOF', True).replace("$TAG", "egpuctl")
         .replace("this script", "egpuctl"))

# v4's waits in step 3: wait_training() polls Link Training POLLS times, POLL s apart, at most;
# after the retrain, v4 sleeps, waits for the training, and sleeps again. A link that keeps
# training makes the run wait WAITS s in all.
POLLS = int(from_v4(r'^wait_training\(\) \{.*?i < (\d+);', True))
POLL = float(from_v4(r'^wait_training\(\) \{.*?sleep ([\d.]+)', True))
AFTER_RETRAIN = float(from_v4(r'retraining on \$DSP"\n\s*sleep ([\d.]+)', True))
AFTER_TRAINING = float(from_v4(r'within 4 s"\n\s*sleep ([\d.]+)', True))
WAITS = 2 * POLLS * POLL + AFTER_RETRAIN + AFTER_TRAINING

STEP_CHECKS = from_v4(r'step "(Checks)"')
STEP_BEFORE = from_v4(r'step "(Before)"')
STEP_AWAKE = from_v4(r'step "1/5 (.*)"$')
STEP_ASPM = from_v4(r'step "2/5 (.*)"$')
STEP_LOCK = from_v4(r'step "3/5 (.*)"$')       # with $(gen_name "$gen")
STEP_DRIVER = from_v4(r'step "4/5 (.*)"$')
STEP_CLOCKS = from_v4(r'step "5/5 (.*)"$')     # with $clocks

# v4's writes, as it passed them to setpci: ASPM off, L1 substates off (on Control 1, +08.l,
# where v4 wrote +04.l: Feature parity), the lock's mask and its value, and the retrain
ASPM_OFF = from_v4(r'wr "\$parent" (CAP_EXP\+10\.w=\S+) ')
L1SS_OFF = "ECAP_L1PM+08.l=" + from_v4(r'wr "\$f" ECAP_L1PM\+04\.l=(\S+) ')
LOCK_MASK = from_v4(r"\"CAP_EXP\+30\.w=\$\(printf '%04x' \"\$want\"\):(\w+)\"")
LOCK_BITS = int(from_v4(r"want=\$\(\( (0x\w+) \| gen \)\)"), 16)
RETRAIN = from_v4(r'wr "\$DSP" (CAP_EXP\+10\.w=\S+) ')

# What v4's steps 4 and 5 run: modprobe for each module, the first with its parameter, udevadm
# settle after them, and nvidia-smi, with its queries and how v4 reads their answers
MODULES = from_v4(r"^NV_MODULES=\(([^)]*)\)").split()
NVIDIA_PARAMETER = from_v4(r"load_mod nvidia (\S+) \|\|")
IGNORE_INSTALL = from_v4(r'modprobe (--ignore-install) "\$@"')
# Since step 17: whether the block works, modprobe's dry run for each of v4's modules
SHOW = [("modprobe", ["--show-depends", module]) for module in MODULES]


def block_calls(system):
    """The calls of the block's check on SYSTEM: SHOW where the block file has its line, as v4's
    modconf_active() looks (grep '^install nvidia /bin/false'), and the fake modprobe's
    --show-depends tells that the block works for each module, as kmod.py does by default"""
    try:
        with open(os.path.join(system.modprobe_d, fakesys.BLOCK_FILE), "rb") as f:
            text = f.read(65537)
    except OSError:
        return []
    if len(text) > 65536 or not re.search(rb"(?m)^install nvidia /bin/false", text):
        return []
    return list(SHOW)


def checks_calls(system):
    """The programs run's checks start on SYSTEM: v4's udevadm settle, where it is installed,
    then the block's check"""
    udevadm = os.access(os.path.join(system.root, "usr", "bin", "udevadm"), os.X_OK)
    return ([SETTLE] if udevadm else []) + block_calls(system)
SETTLE_AFTER_LOAD = ("udevadm", from_v4(r"udevadm (settle --timeout=30) ").split())
PERSISTENCE = from_v4(r"nvidia-smi (-pm 1) ")
LOW_CLOCKS = from_v4(r"nvidia-smi (-lgc 210,1000) ")
P0_LOWEST = from_v4(r"lo=\$\(\( mg < (\d+) \?")
POWER_QUERY = from_v4(r"pl=\$\(nvidia-smi (\S+ \S+) 2>/dev/null")
GRAPHICS_QUERY = from_v4(r"mg=\$\(nvidia-smi (\S+ \S+) 2>/dev/null")
MEMORY_QUERY = from_v4(r"mm=\$\(nvidia-smi (\S+ \S+) 2>/dev/null")
FIRST_LINE = from_v4(r"pl=\$\(nvidia-smi \S+ \S+ 2>/dev/null \| (head -n1 \| tr -d ' ')\)")
POWER_PATTERN = from_v4(r"\[\[ \$pl =~ (\S+) \]\]")
CLOCK_PATTERN = from_v4(r"\[\[ \$mg =~ (\S+) &&")
ROUND_UP = from_v4(r"pl=\$\(awk -v x=\"\$pl\" '(.*?)'\)")
if FIRST_LINE != "head -n1 | tr -d ' '":   # what v4_number() does with an answer
    sys.exit(f"check_run.py: v4 reads nvidia-smi's answers with {FIRST_LINE!r}")

# egpuctl's own words for what is new: the dry run, --gpu, the target checked again (H1), a
# write that fails, a signal held during the lock or the driver's load (R3), and the run lock
DRY = " (dry run)"
DRY_DONE = "Dry run: nothing was changed."
SEVERAL = ("several-gpus", "Several NVIDIA GPUs found (0000:03:00.0 0000:0a:00.0). Choose one: "
           "sudo egpuctl ... --gpu <address>")
CHECK_DRIVER = ("Would then keep the path awake, restore the lock and turn ASPM off again where "
                "the driver changed them, and check that the GPU still answers")
KEEP_CLOCKS = "Would leave clocks and power at driver defaults"
MIN_POWER = "Would set the power limit to its minimum, rounded up to whole watts"
PIN_CLOCKS = (f"Would pin the GPU clocks from the lower of their maximum and {P0_LOWEST} MHz up "
              "to their maximum, and the memory clock at its maximum")
WOULD_RECORD = f"Would record how the run ended in {RECORD_FILE}"
CHANGED_END = (" Nothing more is written, and the driver was NOT loaded. Run it again once the "
               "box has settled.")
GPU_GONE = ("gpu-changed", f"The GPU {GPU} went away or came back since the checks.{CHANGED_END}")
GPU_SILENT = ("gpu-changed", f"The GPU {GPU} no longer answers as an NVIDIA GPU.{CHANGED_END}")
PORT_MOVED = ("gpu-changed", f"{PORT} is no longer the port above the GPU {GPU}.{CHANGED_END}")
LOST_END = (" The driver is loaded, so the lock is lost: nothing more is written. Don't use the "
            "eGPU; reboot.")
GPU_GONE_LOADED = ("gpu-lost-after-load",
                   f"The GPU {GPU} went away or came back since the lock.{LOST_END}")
PORT_CHANGED_LOADED = ("gpu-lost-after-load",
                       f"{PORT}, the port above the GPU {GPU}, changed since the lock.{LOST_END}")
WRITE_REFUSED = "the write failed"
BUSY = ("busy", "Another egpuctl run, prepare or undo is running. Try again once it has finished.")
RECORD_WRITE_FAILED = f"Could not write the lock record {RECORD_FILE}: "


def interrupted(name):
    return ("interrupted", f"Stopped by {name}, held until the lock was done: the link is "
            "locked, but the driver was NOT loaded.")


def interrupted_loaded(name):
    return ("interrupted", f"Stopped by {name}, held until the driver was checked: the link is "
            "locked and the driver is loaded, but persistence mode and the clocks were not set.")


def check_lock(speed_name):
    return (f"Would then wait for the link to train and check that the GPU answers, at "
            f"{speed_name} or below")


def would_write(device, write, now, then):
    return (f"Would write {device} {write}: {now} -> {then}"
            + (" (no change)" if now == then else ""))


def finished(gen, clocks):
    """v4's last message, and the text of the result line and of the lock record"""
    return SETUP_FINISHED.replace("$gen", str(gen)).replace("$clocks", clocks)


# ---- run's messages, as (kind, ...), and what output.c makes of them

def step(n, title):
    return ("step", n, title)


def info(text):
    return ("info", text)


def warn(text):
    return ("warn", text)


def line(event, **members):
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, done=None):
    """What egpuctl prints and logs for EVENTS, then the failure FAILS, (result code, message);
    or else, with DONE, the text of a run that succeeded; or else the dry run's end:
    (stdout, stderr, journal)"""
    out, err, journal = [], [], []
    for kind, *what in events:
        if kind == "step":
            n, title = what
            shown = f"{n}/{STEPS} {title}" if n else title
            out.append(line("step", n=n, total=STEPS, title=title) if json_mode
                       else f"\n== {shown}\n")
            journal.append(f"egpuctl user.notice == {shown}")
        elif kind == "info":
            out.append(line("info", text=what[0]) if json_mode else f"  {what[0]}\n")
            journal.append(f"egpuctl user.notice {what[0]}")
        else:
            (out if json_mode else err).append(line("warn", text=what[0]) if json_mode
                                               else f"  [!] {what[0]}\n")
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
    """v4's gen_name()"""
    return {1: "2.5GT/s (Gen1)", 2: "5GT/s (Gen2)", 3: "8GT/s (Gen3)", 4: "16GT/s (Gen4)",
            5: "32GT/s (Gen5)"}.get(gen, f"unknown ({gen})")


def lnkctl2_words(value):
    """v4's lnkctl2_line() for what Link Control 2 holds, None if it can't be read"""
    if value is None:
        return "LnkCtl2 unreadable"
    return (f"target {speed(value & 0xf)}, autonomous speed changes "
            f"{'OFF' if value & 0x20 else 'on'}")


def aspm_words(value):
    """v4's aspm_line() for what Link Control holds"""
    return "ASPM ?" if value is None else ("ASPM off", "ASPM L0s", "ASPM L1", "ASPM L0s+L1")[value & 3]


def l1ss_words(value):
    """v4's l1ss_line() for what L1 PM Substates Control 1 holds"""
    if value is None:
        return "no L1 substates"
    return "L1 substates off" if value & 0xf == 0 else f"L1 substates ON (0x{value & 0xf:x})"


# ---- the fake devices' registers, and v4's rules over them

class Registers:
    """The fake devices' registers as the run finds them, with its writes so far, from their
    Pcie (fakesys.py). UNREADABLE: (device, register) pairs that can't be read; ABSENT: devices
    without a PCI Express capability; READ_ONLY: devices whose config file can be read, but not
    written."""

    def __init__(self, system, unreadable=(), absent=(), read_only=()):
        self.system = system
        self.unreadable, self.absent = set(unreadable), set(absent)
        self.read_only = set(read_only)
        self.now = {}       # (device, register) -> what it holds now, once read
        self.changed = {}   # (device, register) -> what its config file holds now, once changed

    def read(self, device, name):
        """What register NAME of DEVICE holds, or None if it can't be read or isn't there"""
        if device in self.absent or (device, name) in self.unreadable:
            return None
        if (device, name) not in self.now:
            registers = self.system.pcie[device].registers()
            self.now[device, name] = registers[name][3] if name in registers else None
        return self.now[device, name]

    def set(self, device, name, value):
        """Register NAME of DEVICE holds VALUE now, and its config file too"""
        self.now[device, name] = self.changed[device, name] = value

    def replace(self, device, lost):
        """DEVICE's config file was replaced by one with its Pcie's registers, but those in
        LOST, which can't be read there"""
        for key in [key for key in self.now if key[0] == device]:
            del self.now[key]
        for key in [key for key in self.changed if key[0] == device]:
            del self.changed[key]
        self.unreadable |= {(device, name) for name in lost}

    def write(self, device, notation, dry):
        """v4's wr DEVICE NOTATION, REG=VALUE:MASK, as egpuctl makes it, or with DRY shows it:
        (whether it was made, the event that says so). The event: in a dry run the write
        planned, else none; or the warning when it can't be made."""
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
    """v4's show_state(): the link, then Link Control 2, ASPM and L1 substates of the port and
    of the GPU"""
    gpu, port = path[0], path[1]
    status = regs.read(gpu, LINK_STATUS)
    link = "unreadable" if status is None else f"{speed(status & 0xf)} x{status >> 4 & 0x3f}"

    def max_speed(device):
        value = regs.read(device, "CAP_EXP+0c.l")
        return speed(0 if value is None else value & 0xf)

    lines = [info(f"GPU link now: {link}   (GPU max {max_speed(gpu)}, "
                  f"port max {max_speed(port)})")]
    for device in (port, gpu):
        lines.append(info(f"{device}: {lnkctl2_words(regs.read(device, LNKCTL2))}; "
                          f"{aspm_words(regs.read(device, ASPM))}; "
                          f"{l1ss_words(regs.read(device, L1SS))}"))
    return lines


def checks(path=LAPTOP, functions=LAPTOP_FUNCTIONS, dry=True, warnings=()):
    """v4's "Checks" when they pass"""
    return [step(0, STEP_CHECKS + (DRY if dry else "")), *map(warn, warnings),
            info(GPU_LINE.replace("$GPU", path[0])
                 .replace("${GPU_FUNCS[*]}", " ".join(functions))),
            info(PATH_LINE.replace("${CHAIN[*]}", " ".join(path)))]


def before(system, path=LAPTOP, dry=True, unreadable=()):
    """v4's "Before": show_state()"""
    return ([step(0, STEP_BEFORE + (DRY if dry else ""))]
            + state_lines(Registers(system, unreadable), path))


def functions_of(system, address):
    """v4's funcs_of(): the device's functions on the bus, in order"""
    return sorted(a for a in system.devices if a[:-1] == address[:-1])


def links(system, path):
    """v4's each_link(): the real links on PATH, (port, device below it), below a root port or a
    switch downstream port"""
    return [(parent, child) for child, parent in zip(path, path[1:])
            if system.pcie[parent].type in (TYPE_ROOT_PORT, TYPE_DOWNSTREAM)]


def power_control(system, device):
    return os.path.join(system.sys, system.devices[device], "power", "control")


def file_value(path):
    """What egpuctl shows of a small sysfs file it read: without the line break at its end,
    printable ASCII as it is and any other byte as '?', cut after 40 characters (args_show());
    or "unreadable" for one of 16 bytes or more, or with a NUL byte (sysfs_read())"""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) >= 16 or b"\0" in data:
        return "unreadable"
    text = "".join(chr(b) if 0x20 <= b <= 0x7e else "?" for b in data.removesuffix(b"\n"))
    return text if len(text) <= 40 else text[:40] + "..."


def lock_title(gen):
    return STEP_LOCK.replace('$(gen_name "$gen")', speed(gen))


def lock_write(gen):
    return f"CAP_EXP+30.w={LOCK_BITS | gen:04x}:{LOCK_MASK}"


def plan(system, gen=4, clocks="none", path=LAPTOP, smi=True, udevadm=True, unreadable=(),
         absent=()):
    """v4's five steps on SYSTEM, as a dry run shows them: v4's writes, worked out from the fake
    devices' registers, and the programs v4 runs. UNREADABLE and ABSENT as for Registers; SMI
    and UDEVADM: whether nvidia-smi and udevadm are installed. Gives the events and how the dry
    run ends: None, or the failure (result code, message)."""
    events = []
    regs = Registers(system, unreadable, absent)

    def write(device, notation):
        made, event = regs.write(device, notation, dry=True)
        events.append(event)
        return made

    def dry(title):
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
    events.append(step(5, dry(STEP_CLOCKS.replace("$clocks", clocks))))
    if not smi:
        events.append(warn(SMI_MISSING))
    else:
        events.append(info(f"Would run nvidia-smi {PERSISTENCE}"))
        if clocks == "none":
            events.append(info(KEEP_CLOCKS))
        elif clocks == "low":
            events += [info(f"Would run nvidia-smi {LOW_CLOCKS}"), info(MIN_POWER)]
        else:
            events.append(info(PIN_CLOCKS))
    events.append(info(WOULD_RECORD))
    return events, None


def training(regs, port):
    """Whether v4's wait_training() gives up: the port's Link Training bit stays set, or its
    Link Status can't be read"""
    status = regs.read(port, LINK_STATUS)
    return status is None or bool(status & 0x0800)


def alive(system, regs, gpu, port):
    """v4's check_alive(): the GPU answers with NVIDIA's vendor ID, and the port reports an
    active link if it can report one"""
    capabilities = regs.read(port, "CAP_EXP+0c.l")
    if system.ids[gpu][0] != NVIDIA or capabilities is None:
        return False
    if not capabilities & 0x00100000:   # Data Link Layer Link Active Reporting Capable
        return True
    status = regs.read(port, LINK_STATUS)
    return status is not None and bool(status & 0x2000)   # Data Link Layer Link Active


# ---- the fake modprobe and nvidia-smi of steps 4 and 5

def of(value, system):
    """VALUE, or what it gives for SYSTEM if it is a function"""
    return value(system) if callable(value) else value


@dataclasses.dataclass
class Load:
    """What the fake modprobe does, as the driver loads: every module but those in FAILS loads,
    as its folder appears in /sys/module, and those print OUTPUT on stderr instead; each call
    exits with EXITS. As nvidia loads, the fake acts as the driver might: it writes
    AT_LOAD(system), {(device, register): value}, into config files, replaces those in
    REPLACE(system), {device: (bytes, the registers that can't be read there)}, then runs
    SCRIPT, bash or a function of the system that gives it. The run then finds CHANGED, the
    failure H1 gives once the driver is loaded; or, with INTERRUPTED, the signal SCRIPT sent
    egpuctl, it stops at the end of step 4."""
    fails: tuple = ()
    output: str = ""
    exits: int = 0
    at_load: object = None
    replace: object = None
    script: object = ""
    changed: tuple = None
    interrupted: str = None

    def fake(self, system):
        """The fake's bash; it keeps the config files it puts in place in the fake system"""
        text = f"[[ $1 == {IGNORE_INSTALL} ]] || exit 1\n"
        if self.fails:
            text += (f"case $2 in {'|'.join(self.fails)}) printf '%s' {shlex.quote(self.output)}"
                     f" >&2; exit {self.exits} ;; esac\n")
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
    """What the fake nvidia-smi does in step 5: each setting exits with its code, and each query
    prints its text"""
    pm: int = 0
    lgc: int = 0
    pl: int = 0
    lmc: int = 0
    min_power: str = "62.50\n"
    max_graphics: str = "3090\n"
    max_memory: str = "14001\n"

    def fake(self):
        queries = ((POWER_QUERY, self.min_power), (GRAPHICS_QUERY, self.max_graphics),
                   (MEMORY_QUERY, self.max_memory))
        return ("case $1 in\n"
                f"    -pm) exit {self.pm} ;;\n"
                f"    -lgc) exit {self.lgc} ;;\n"
                f"    -pl) exit {self.pl} ;;\n"
                f"    -lmc) exit {self.lmc} ;;\n"
                + "".join(f"    {query.split()[0]}) printf '%s' {shlex.quote(text)} ;;\n"
                          for query, text in queries)
                + "esac\n")


def v4_number(output, pattern, round_up=False):
    """What v4 makes of a query's OUTPUT: its first line, without spaces (head -n1 | tr -d ' '),
    if it matches PATTERN; with ROUND_UP, rounded up as v4's own awk program does it. None if
    it doesn't match."""
    value = output.split("\n")[0].replace(" ", "")
    if not re.search(pattern, value):
        return None
    if round_up:
        return int(subprocess.run(["awk", "-v", f"x={value}", ROUND_UP], capture_output=True,
                                  text=True, check=True,
                                  env={"LC_ALL": "C", "PATH": "/usr/bin"}).stdout)
    return int(value)


def smi_call(arguments):
    return ("nvidia-smi", arguments.split())


# ---- v4's rules for the whole run

@dataclasses.dataclass
class Outcome:
    """What a run does, by v4's rules: its EVENTS after "Before"; its FAILURE, (code, text), or
    None when it succeeds; the REGISTERS its config files hold changed, {(device, register):
    value}; the devices whose power/control it writes (AWAKE); the CALLS it makes, without the
    sync after a failure; its lock RECORD, without time and uptime; the MODULES the fake loads,
    and the config files the fake REPLACED, {device: bytes}"""
    events: list
    failure: tuple
    registers: dict
    awake: list
    calls: list
    record: dict
    modules: list
    replaced: dict


def record_of(system, gen, clocks, end, lnkctl2, path=LAPTOP):
    """The lock record of a run that got to step 1 and ended with END, (code, text), without time
    and uptime, which scenario() checks on their own. LNKCTL2: what it wrote to Link Control 2
    of the port and the GPU, or None before the lock. Its members in the order egpuctl writes
    them, apart from those two."""
    code, text = end
    members = dict(v=1, version=VERSION, gpu=path[0], inode=system.inode(path[0]), port=path[1],
                   gen=gen, clocks=clocks, ok=code == "done", code=code, text=text)
    if lnkctl2 is not None:
        members.update(port_lnkctl2=lnkctl2[0], gpu_lnkctl2=lnkctl2[1])
    return members


def keep_awake_events(system, path, awake):
    """v4's keep_awake() as the run makes it: its warnings, and the devices whose power/control
    it writes, added to AWAKE"""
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


def model_run(system, gen=4, clocks="none", path=LAPTOP, unreadable=(), absent=(), read_only=(),
              at_sync=None, read_only_at_sync=(), changed_at_sync=None, after_lock=None,
              load=None, smi=Smi(), udevadm=True):
    """v4's five steps on SYSTEM, as the run makes them: an Outcome. UNREADABLE, ABSENT and
    READ_ONLY as for Registers. At the sync before the retrain, the fake journalctl writes
    AT_SYNC(system), {(device, register): value}, into config files, and puts those of the
    devices in READ_ONLY_AT_SYNC on read-only mounts; CHANGED_AT_SYNC is the failure H1 then
    finds, and AFTER_LOCK the one at the end of step 3, a signal held. LOAD: what the fake
    modprobe does, or None for nothing; SMI: what the fake nvidia-smi does, or None if it isn't
    installed; UDEVADM: whether udevadm is."""
    regs = Registers(system, unreadable, absent, read_only)
    events, awake = [], []
    calls = ([SETTLE] if udevadm else []) + block_calls(system)
    gpu, port = path[0], path[1]
    lock = lock_write(gen)
    lnkctl2 = None     # [port's, GPU's] once the lock is written on both
    modules, replaced = [], {}

    def done(failure):
        end = failure or ("done", finished(gen, clocks))
        return Outcome(events, failure, regs.changed, awake, calls,
                       record_of(system, gen, clocks, end, lnkctl2, path), modules, replaced)

    def write(device, notation):
        made, event = regs.write(device, notation, dry=False)
        if event is not None:
            events.append(event)
        return made

    def aspm_off_links():
        """v4's each_link aspm_off_link"""
        for link_port, child in links(system, path):
            devices = functions_of(system, child) + [link_port]
            for device in devices:
                write(device, ASPM_OFF)
            for device in devices:
                if regs.read(device, L1SS) is not None:
                    write(device, L1SS_OFF)

    def at_or_below_gen():
        """The GPU's link speed now"""
        return (regs.read(gpu, LINK_STATUS) or 0) & 0xf

    # 1/5 keep_awake
    events.append(step(1, STEP_AWAKE))
    events.extend(keep_awake_events(system, path, awake))

    # 2/5 each_link aspm_off_link, then each_link report_link
    events.append(step(2, STEP_ASPM))
    aspm_off_links()
    for link_port, child in links(system, path):
        events.append(info(LINK_REPORT
                           .replace('$(aspm_line "$1")', aspm_words(regs.read(link_port, ASPM)))
                           .replace('$(aspm_line "$2")', aspm_words(regs.read(child, ASPM)))
                           .replace('$(l1ss_line "$2")', l1ss_words(regs.read(child, L1SS)))
                           .replace("$1", link_port).replace("$2", child)))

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
        return done(("lock-not-taken", LOCK_NOT_TAKEN.replace('$(gen_name "$cur")',
                                                              speed(at_or_below_gen()))))
    if at_or_below_gen() < gen:
        events.append(warn(BELOW_GEN.replace('$(gen_name "$cur")', speed(at_or_below_gen()))
                           .replace('$(gen_name "$gen")', speed(gen))))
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

    # 5/5 the clocks, through nvidia-smi
    events.append(step(5, STEP_CLOCKS.replace("$clocks", clocks)))
    if smi is None:
        events.append(warn(SMI_MISSING))
    else:
        calls.append(smi_call(PERSISTENCE))
        if smi.pm:
            events.append(warn(PM_FAILED))
        if clocks == "none":
            events.append(info(DEFAULT_CLOCKS))
        elif clocks == "low":
            calls.append(smi_call(LOW_CLOCKS))
            events.append(warn(LOW_FAILED) if smi.lgc else info(LOW_DONE))
            calls.append(smi_call(POWER_QUERY))
            watts = v4_number(smi.min_power, POWER_PATTERN, round_up=True)
            if watts is None:
                events.append(warn(POWER_UNREADABLE))
            else:
                calls.append(("nvidia-smi", ["-pl", str(watts)]))
                events.append(warn(POWER_FAILED) if smi.pl
                              else info(POWER_DONE.replace("$pl", str(watts))))
        else:
            calls += [smi_call(GRAPHICS_QUERY), smi_call(MEMORY_QUERY)]
            graphics = v4_number(smi.max_graphics, CLOCK_PATTERN)
            memory = v4_number(smi.max_memory, CLOCK_PATTERN)
            if graphics is None or memory is None:
                events.append(warn(MAX_UNREADABLE))
            else:
                lowest = min(graphics, int(P0_LOWEST))
                calls.append(("nvidia-smi", ["-lgc", f"{lowest},{graphics}"]))
                events.append(warn(P0_FAILED) if smi.lgc else info(
                    P0_DONE.replace("$lo", str(lowest)).replace("$mg", str(graphics))))
                calls.append(("nvidia-smi", ["-lmc", f"{memory},{memory}"]))
                events.append(warn(MEMORY_FAILED) if smi.lmc
                              else info(MEMORY_DONE.replace("$mm", str(memory))))
    events.append(info(finished(gen, clocks)))
    calls.extend(SYNC)
    return done(None)


def changed_files(system, registers, awake, replaced=None, modules=()):
    """What a run leaves in the fake system's files: the config files, those in REPLACED,
    {device: bytes}, as the fake modprobe put them, with REGISTERS, {(device, register): value},
    written into them; power/control of the devices in AWAKE as v4's echo on leaves it; and the
    folders of the MODULES in /sys/module. {path: bytes, or the state of a path that is new}"""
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
    """The events of a dry run that passes every check: for scenario()"""
    def events(system, dry):
        planned, _ = plan(system, path=path, **model)
        return (checks(path, functions, dry, warnings)
                + before(system, path, dry, model.get("unreadable", ())) + planned)
    return events


def real_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), gen=4, clocks="none",
             load=None, smi=Smi(), udevadm=True, **model):
    """For scenario(): a run without --dry-run that passes every check, with the fake modprobe,
    nvidia-smi and udevadm as LOAD, SMI and UDEVADM say, and what model_run() says it does then"""
    def outcome(system):
        return model_run(system, gen=gen, clocks=clocks, path=path, load=load, smi=smi,
                         udevadm=udevadm, **model)

    def setup(system):
        if load is not None:
            system.add_program("modprobe", load.fake(system))
        system.add_program("nvidia-smi", smi.fake() if smi else None, installed=smi is not None)
        if not udevadm:
            system.add_program("udevadm", installed=False)

    def events(system, dry):
        return (checks(path, functions, False, warnings)
                + before(system, path, False, model.get("unreadable", ()))
                + outcome(system).events)

    def changes(system):
        found = outcome(system)
        return changed_files(system, found.registers, found.awake, found.replaced,
                             found.modules)

    return dict(events=events, fails=lambda system: outcome(system).failure,
                done=finished(gen, clocks), changes=changes,
                calls=lambda system: outcome(system).calls,
                record=lambda system: outcome(system).record, setup=setup, modes=(False,))


# ---- the fake system: hooks in the fake programs, and egpuctl's mounts

def at_sync(script):
    """A fake journalctl that runs SCRIPT, bash, at each journalctl --sync, while egpuctl waits
    for it: first the sync right before the retrain (R4), then the next ones"""
    return f'[[ ${{1-}} == --sync ]] || exit 0\n{script}'


def config_file(address):
    """The config file of the device at ADDRESS, as the test's namespace has it"""
    return f"/sys/bus/pci/devices/{address}/config"


def poke(system, registers):
    """bash that writes REGISTERS, {(device, register): value}, into the config files"""
    lines = []
    for (device, name), value in registers.items():
        with open(system.config_path(device), "rb") as f:
            offset, width = fakesys.register_at(f.read(), name)
        data = "".join(f"\\x{byte:02x}" for byte in value.to_bytes(width, "little"))
        lines.append(f"printf '{data}' | dd of={config_file(device)} bs=1 seek={offset} "
                     "conv=notrunc status=none\n")
    return "".join(lines)


def writes_at_sync(changes):
    """A build: this laptop, whose fake journalctl writes CHANGES(system), {(device, register):
    value}, into config files at each sync"""
    def build(system):
        fakesys.laptop(system)
        system.add_program("journalctl", at_sync(poke(system, changes(system))))
    return build


def read_only(*addresses):
    """Runs egpuctl with the config files of ADDRESSES on read-only mounts: read as ever, but a
    write to them fails, as one the kernel refuses"""
    configs = " ".join(config_file(address) for address in addresses)
    return ("/usr/bin/bash", "-c",
            f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"',
            "read-only")


# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited; and then with SIGHUP ignored, as nohup does it
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")

# ---- the scenarios

changed = []    # runs after which the fake system wasn't as expected
scenarios = 0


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


def run_folder(system):
    return os.path.join(system.run, "egpuctl")


def record_path(system):
    return os.path.join(run_folder(system), "state.json")


def lock_files(system):
    """The run lock as egpuctl leaves it in the fake /run: its folder, root's and readable by
    all, with the lock file in it, empty and root's alone"""
    return {run_folder(system): ("other", stat.S_IFDIR | 0o755),
            os.path.join(run_folder(system), "lock"): ("file", stat.S_IFREG | 0o600, b"")}


def expected_files(system, snapshot, changes, locks):
    """Every file of the fake system as a run must leave it: SNAPSHOT, as it was before, with
    CHANGES, {path: bytes, or the state of a new path}, and the run lock if LOCKS"""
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
    """The two clocks the lock record has, in seconds: Unix time, and the time since boot"""
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


def record_state(got, want, started, ended):
    """The state the lock record's file must be in: a file root's and readable by all, one line
    with WANT's members in egpuctl's order, and a time and an uptime of the run, which lies
    between STARTED and ENDED, (Unix time, time since boot). Those come from GOT, the file's
    state, if they lie there; if not, the state given doesn't match GOT."""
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
    return ("file", stat.S_IFREG | 0o644,
            (json.dumps(members, separators=(",", ":")) + "\n").encode())


def scenario(name, build, events, fails=None, done=None, args=("4", "none"),
             modes=(True, False), calls=checks_calls, prefix=(), changes=None,
             outputs=(False, True), restore=None, seconds=None, setup=None, locks=True,
             record=None):
    """Runs run ARGS on a fake system that BUILD makes, then SETUP, with --dry-run and without
    (MODES), on the terminal and with --json (OUTPUTS), each on a fresh system. Expects
    EVENTS(system, dry), then the failure FAILS, (result code, message) or a function of the
    system that gives it; or else, for a run that succeeds, its text DONE; or else the dry run's
    end. The programs called are CALLS, or a function of the system that gives them, then the
    journal's sync after a failure; by default those of the checks, with the block's check
    (checks_calls()). Afterwards every file of the fake system must be as it was,
    but for what a run without --dry-run writes: CHANGES(system), {path: bytes, or the state of
    a new path}; the run lock in /run/egpuctl, unless it stops before it takes it (LOCKS
    false); and the lock record, its members without time and uptime as RECORD(system) gives
    them, if a run writes one. RESTORE(system) first undoes what a fake program moved.
    SECONDS: the shortest and the longest time a run may take."""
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
                after = (snapshot if dry else
                         expected_files(system, snapshot, changes(system) if changes else {},
                                        locks))
                label = f"{name}{', --dry-run' if dry else ''}{', --json' if json_mode else ''}"
                out, err, journal = expected(want, json_mode, failure,
                                             None if dry or failure else done)
                command = ([*prefix, egpuctl, "run", *args] + (["--dry-run"] if dry else [])
                           + (["--json"] if json_mode else []))
                start, started = time.monotonic(), clocks_now()
                check(label, command, 1 if failure else 0, out, err, journal, root=system.root,
                      calls=called + (SYNC if failure else []))
                took, ended = time.monotonic() - start, clocks_now()
                if restore is not None:
                    restore(system)
                now = everything(system)
                if want_record is not None:
                    after[record_path(system)] = record_state(now.get(record_path(system)),
                                                              want_record, started, ended)
                scenarios += 1
                if now != after:
                    paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys()
                                   if now.get(p) != after.get(p))
                    changed.append(f"{label}: {', '.join(paths[:4])}")
                if seconds is not None:
                    if seconds[0] <= took <= seconds[1]:
                        ok(f"{label}: took {took:.1f} s, {seconds[0]:.1f} to {seconds[1]:.1f}")
                    else:
                        fail(f"{label}: took {took:.1f} s, not {seconds[0]:.1f} to "
                             f"{seconds[1]:.1f}")


def first_step(system, dry):
    """Only the first step's title, for a run that stops at its first checks"""
    return [step(0, STEP_CHECKS + (DRY if dry else ""))]


def nothing(system, dry):
    return []


def laptop_with(**changes):
    """This laptop, with the device registers in CHANGES: {address: {field: value}}"""
    def build(system):
        fakesys.laptop(system)
        for address, fields in changes.items():
            system.set_pcie(address, **fields)
    return build


def then(*builds):
    def build(system):
        for each in builds:
            each(system)
    return build


print("== the command line: v4's messages, before anything is read or run (S3)")
help_run = run([egpuctl, "help", "run"])[1]
for args, message in (
        (["run"], GEN_MESSAGE),
        (["run", "5", "none"], GEN_MESSAGE),
        (["run", "4", "fast"], CLOCKS_MESSAGE),
        (["run", "4", "none", "extra"], "egpuctl run doesn't take 'extra'"),
        (["run", "4", "none", "--dry-run", "--dry-run"], "--dry-run is given twice")):
    check(" ".join(args), [egpuctl] + args, 1, err=help_run + f"\n[X] {message}\n".encode(),
          journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)
for args, message in (
        (["run", "4", "fast", "--json"], CLOCKS_MESSAGE),
        (["run", "--json", "4", "none", "--gpu", "03:00.0"],
         "--gpu needs a full PCI address, such as 0000:03:00.0")):
    check(" ".join(args), [egpuctl] + args, 1, result(False, "bad-arguments", message),
          journal=[f"egpuctl user.err FAIL: {message}"], calls=SYNC)

print("== v4's preflight: root, then kernel lockdown; nothing runs before them, nor the lock")
scenario("not root", fakesys.laptop, nothing, fails=NOT_ROOT, calls=(), prefix=AS_USER,
         locks=False)
for mode in ("integrity", "confidentiality"):
    def locked_down(system, mode=mode):
        fakesys.laptop(system)
        system.set_lockdown(mode)
    scenario(f"lockdown {mode}", locked_down, nothing, fails=LOCKDOWN, calls=(), locks=False)

print("== udevadm settle, as v4 runs it before the checks")
scenario("udevadm missing: nothing runs, as in v4",
         lambda s: (fakesys.laptop(s), s.add_program("udevadm", installed=False)),
         dry_run(udevadm=False), modes=(True,))
scenario("udevadm settle fails: the run goes on, as in v4",
         lambda s: (fakesys.laptop(s), s.add_program("udevadm", "exit 1")), dry_run(),
         modes=(True,))

print("== the driver loaded already: v4's three explanations, and when it loaded; the lock "
      "record stays as it was")


def loaded(text, seconds=fakesys.DRIVER_LOADED_AT):
    """The failure, with the time from the kernel log, or without it if SECONDS is None"""
    when = "" if seconds is None else WHEN.replace("${t}", str(int(seconds)))
    return ("driver-already-loaded", text.replace("${when}", when))


def driver_loaded(block=True, blacklist=True, box=True, kernel_log=None):
    def build(system):
        fakesys.laptop(system, box=box, driver=True)
        if not block:
            system.set_block_file(None)
        if not blacklist:
            system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")
        if kernel_log is not None:
            system.set_kernel_log(kernel_log)
    return build


BOOT = fakesys.kernel_log(*fakesys.BOOT_LOG)
EARLY = (SETTLE,)   # the calls of a run that stops before the block's check
scenario("both blocks in place", driver_loaded(), first_step, fails=loaded(LOADED))
scenario("no block file", driver_loaded(block=False), first_step,
         fails=loaded(LOADED_NO_BLOCK))
scenario("no boot blacklist", driver_loaded(blacklist=False), first_step,
         fails=loaded(LOADED_NO_BLACKLIST), calls=EARLY)
scenario("neither", driver_loaded(block=False, blacklist=False), first_step,
         fails=loaded(LOADED_NO_BLOCK))
scenario("no box: the driver comes first, as in v4", driver_loaded(box=False), first_step,
         fails=loaded(LOADED))
scenario("a lock recorded already: the record stays as it was",
         then(driver_loaded(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))),
         first_step, fails=loaded(LOADED), modes=(False,))
for name, log, seconds in (
        ("the kernel log doesn't say", BOOT, None),
        ("an empty kernel log", "", None),
        ("the text in a dictionary line only", BOOT + f" X={fakesys.NVRM}\n", None),
        ("the text in a line that isn't a record", BOOT + f"{fakesys.NVRM}\n", None),
        ("the first of two records", fakesys.kernel_log(
            *fakesys.BOOT_LOG, (12.5, fakesys.NVRM), (754.2, fakesys.NVRM)), 12.5),
        ("a record with a caller field",
         BOOT + f"6,9,754123456,-,caller=T512;{fakesys.NVRM}\n", 754),
        ("no line break at the end", BOOT + f"6,9,99000001,-;{fakesys.NVRM}", 99)):
    scenario(f"the driver's time: {name}", driver_loaded(kernel_log=log), first_step,
             fails=loaded(LOADED, seconds), modes=(True,))


def kernel_log_fifo(system):
    """/dev/kmsg is a FIFO, which egpuctl doesn't read: it mustn't hang"""
    driver_loaded()(system)
    system.set_kernel_log(None)
    os.mkfifo(system.path("/dev/kmsg"))


scenario("the driver's time: the kernel log is a FIFO", kernel_log_fifo, first_step,
         fails=loaded(LOADED, None), modes=(True,))

print("== no eGPU, as v4's discover()")


def second_gpu(system):
    fakesys.laptop(system)
    system.add_device("0000:0a:00.0", "0000:02:01.0", NVIDIA, 0x2d04, VGA,
                      pcie=Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK))


scenario("no box", lambda s: fakesys.laptop(s, box=False), first_step, fails=NO_GPU,
         calls=EARLY)
scenario("several GPUs", second_gpu, first_step, fails=SEVERAL, calls=EARLY)
scenario("several GPUs, --gpu picks one", second_gpu, dry_run(), args=("4", "none", "--gpu", GPU),
         modes=(True,))
scenario("--gpu not on the bus", fakesys.laptop, first_step,
         fails=("gpu-not-found", NOT_FOUND.replace("$GPU", "0000:05:00.0")),
         args=("4", "none", "--gpu", "0000:05:00.0"), calls=EARLY)

print("== the GPU bound to a driver, and the port above it")


def bound(driver):
    def build(system):
        fakesys.laptop(system)
        system.bind(GPU, driver)
    return build


scenario("bound to vfio-pci", bound("vfio-pci"), first_step,
         fails=("gpu-bound", BOUND.replace("$drv", "vfio-pci")), calls=EARLY)
scenario("bound to a driver with control codes in its name", bound("bad\x1b[31mname"),
         first_step, fails=("gpu-bound", BOUND.replace("$drv", "bad?[31mname")), calls=EARLY)


def port_silent(system):
    fakesys.laptop(system)
    system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the port reads as all ones", port_silent, first_step,
         fails=("port-unreadable", PORT_UNREADABLE.replace("$DSP", PORT)), calls=EARLY)

# A GPU in a slot below a root port, as in a desktop: no switch above it
DESKTOP_GPU, DESKTOP_AUDIO = "0000:01:00.0", "0000:01:00.1"
DESKTOP = [DESKTOP_GPU, ROOT_PORT]


def desktop(system):
    link = dict(max_speed=4, max_width=16, speed=4, width=16)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport",
                      pcie=Pcie(TYPE_ROOT_PORT, target=4, dll_reporting=True, dll_active=True,
                                **link))
    system.add_device(DESKTOP_GPU, ROOT_PORT, NVIDIA, 0x2d04, VGA,
                      pcie=Pcie(TYPE_ENDPOINT, target=4, **link))
    system.add_device(DESKTOP_AUDIO, ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel",
                      pcie=Pcie(TYPE_ENDPOINT, target=4, **link))


scenario("a root port above the GPU", desktop, first_step,
         fails=("not-switch-port", NOT_SWITCH.replace("$DSP", ROOT_PORT)
                .replace('$(type_name "$pt")', "root port")), calls=EARLY)
scenario("a root port above the GPU, --force", desktop,
         dry_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]),
         args=("4", "none", "--force"), modes=(True,))

print("== USB4 low-power states and the block file: v4's warnings")
scenario("CLx on", lambda s: fakesys.laptop(s, clx=True), dry_run(warnings=(CLX,)),
         modes=(True,))
scenario("no block file", lambda s: (fakesys.laptop(s), s.set_block_file(None)),
         dry_run(warnings=(NOT_BLOCKED,)), modes=(True,))
scenario("CLx on and no block file",
         lambda s: (fakesys.laptop(s, clx=True), s.set_block_file(None)),
         dry_run(warnings=(CLX, NOT_BLOCKED)), modes=(True,))

print("== whether the block works, as modprobe --show-depends tells it (since step 17): a warning "
      "in the checks, and a fourth explanation when the driver is loaded")
SKIPPED = ("The block doesn't work: 'modprobe nvidia' would load nvidia, as modprobe "
           "--show-depends shows")
FIX = ("'sudo egpuctl prepare', then a reboot, should fix it: prepare writes "
       "/etc/modprobe.d/egpu-linklock.conf as v4 did, and /etc/modprobe.d/egpuctl-softdep.conf, "
       "without which modprobe skips the install line of a module with a softdep")
UNCHECKED = "Could not check the block: 'modprobe --show-depends nvidia' exited with 1"
LOADED_SKIPPED = (
    "The NVIDIA driver is already loaded${when}, so the link can't be changed safely.\n"
    "    Both blocks are in place, but modprobe gets past the block for apps (see above), so\n"
    "    the driver may have loaded on its own. Fix the block as said above, then reboot.")
FIRST_CHECK = [SETTLE, SHOW[0]]   # the calls of a check that stops at nvidia


def driver_620(softdep=False):
    def build(system):
        system.set_driver_620()
        if softdep:
            system.set_softdep_file(fakesys.SOFTDEP)
    return build


def failing_check(system):
    system.set_show_depends("exit 1\n")


scenario("the driver 620's softdeps: the block doesn't work, a warning",
         then(fakesys.laptop, driver_620()), dry_run(warnings=(SKIPPED, FIX)), modes=(True,),
         calls=FIRST_CHECK)
scenario("the driver 620's softdeps and the softdep file: it works, nothing said",
         then(fakesys.laptop, driver_620(softdep=True)), dry_run(), modes=(True,))
scenario("CLx on, and the check fails: both warnings, in v4's order",
         then(lambda s: fakesys.laptop(s, clx=True), failing_check),
         dry_run(warnings=(CLX, UNCHECKED)), modes=(True,), calls=FIRST_CHECK)
scenario("the driver loaded, both blocks in place, but the driver 620's softdeps: the fourth "
         "explanation", then(driver_loaded(), driver_620()),
         lambda s, dry: first_step(s, dry) + [warn(SKIPPED), warn(FIX)],
         fails=loaded(LOADED_SKIPPED), calls=FIRST_CHECK)
scenario("the driver loaded, and the check fails: its warning, then v4's third explanation",
         then(driver_loaded(), failing_check),
         lambda s, dry: first_step(s, dry) + [warn(UNCHECKED)], fails=loaded(LOADED),
         calls=FIRST_CHECK, modes=(True,))

print("== GEN above what the link supports")
scenario("GEN 4 on a port of Gen3", laptop_with(**{PORT: dict(max_speed=3, speed=3)}),
         lambda s, dry: checks(dry=dry),
         fails=("gen-too-high", GEN_TOO_HIGH.replace("$gen", "4")))
scenario("GEN 3 on a port of Gen3", laptop_with(**{PORT: dict(max_speed=3, speed=3)}),
         dry_run(gen=3), args=("3", "none"), modes=(True,))


def gpu_silent(system):
    fakesys.laptop(system)
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the GPU reads as all ones: its speed is 0, as in v4", gpu_silent,
         lambda s, dry: checks(dry=dry),
         fails=("gen-too-high", GEN_TOO_HIGH.replace("$gen", "1")), args=("1", "none"))

print("== H1: the target checked again before the first write")


def gpu_not_nvidia(system):
    """The GPU's config space says it isn't NVIDIA's, though its sysfs vendor does"""
    fakesys.laptop(system)
    system.patch_config(GPU, fakesys.VENDOR_ID, 2, 0x1234)


scenario("the GPU doesn't answer as NVIDIA's: nothing is written, and the run is recorded",
         gpu_not_nvidia,
         lambda s, dry: (checks(dry=dry) + before(s, dry=dry)
                         + [step(1, STEP_AWAKE + (DRY if dry else ""))]),
         fails=GPU_SILENT, record=lambda s: record_of(s, 4, "none", GPU_SILENT, None))

# ---- systems for the dry run and the run


def power_controls(system):
    fakesys.laptop(system)
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")


def audio_silent(system):
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE)


def audio_without_pcie(system):
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, fakesys.config_space(NVIDIA, 0x22eb, AUDIO).data)


def port_capability_at_end(system):
    """The port's PCI Express capability so near the end of its part that Link Control, Link
    Status and Link Control 2 lie past it: they can't be read, but its type and speed can"""
    fakesys.laptop(system)
    system.set_config(PORT, fakesys.config_space(fakesys.INTEL, 0x5786, BRIDGE,
                                                 system.pcie[PORT], exp_at=0xf0).data)


def gpu_lnkctl2_absent_after_checks(system):
    """Only the GPU's Link Control 2 lies past the end of its part: the run stops at it"""
    fakesys.laptop(system)
    system.set_config(GPU, fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU],
                                                exp_at=0xd0).data)


EVERY_REGISTER = ("CAP_EXP+02.w", "CAP_EXP+0c.l", ASPM, LINK_STATUS, LNKCTL2, L1SS)
AUDIO_SILENT = {(GPU_AUDIO, r) for r in EVERY_REGISTER}
PORT_CUT = {(PORT, ASPM), (PORT, LINK_STATUS), (PORT, LNKCTL2)}
GPU_CUT = {(GPU, LNKCTL2)}
ASPM_ON = {PORT: dict(aspm=2), GPU: dict(aspm=3), GPU_AUDIO: dict(aspm=2), SWITCH: dict(aspm=1),
           ROOT_PORT: dict(aspm=2)}
L1SS_ON = {GPU: dict(l1ss=0x4000000f), GPU_AUDIO: dict(l1ss=0x5), PORT: dict(l1ss=0x0),
           ROOT_PORT: dict(l1ss=0x3)}
LOCKED = {PORT: dict(target=4, autonomous=False), GPU: dict(target=4, autonomous=False)}

print("== the dry run: each write of v4's five steps, from the registers by v4's rules")
# The model above, against the plan for this laptop written out by hand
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
    "Would then wait for the link to train and check that the GPU answers, at 16GT/s (Gen4) or "
    "below",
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
    fail("the model of v4's rules for this laptop",
         "\n".join(f"got  {g!r}\nwant {w!r}" for g, w in zip(modelled, LAPTOP_PLAN) if g != w))

for gen, clocks in ((4, "none"), (1, "low"), (2, "p0"), (3, "none"), (4, "low"), (4, "p0")):
    scenario(f"this laptop, {gen} {clocks}", fakesys.laptop, dry_run(gen=gen, clocks=clocks),
             args=(str(gen), clocks), modes=(True,))
scenario("ASPM on everywhere: the retrain starts from the port with ASPM off",
         laptop_with(**ASPM_ON), dry_run(), modes=(True,))
scenario("L1 PM Substates, enabled and not", laptop_with(**L1SS_ON), dry_run(), modes=(True,))
scenario("Link Control 2 locked already, as v4 leaves it", laptop_with(**LOCKED), dry_run(),
         modes=(True,))
scenario("power/control on already, missing, and odd", power_controls, dry_run(),
         modes=(True,))
scenario("nvidia-smi not installed",
         lambda s: (fakesys.laptop(s), s.add_program("nvidia-smi", installed=False)),
         dry_run(smi=False), modes=(True,))
scenario("a GPU function that doesn't answer: a warning, as in v4, and on", audio_silent,
         dry_run(unreadable=AUDIO_SILENT), modes=(True,))
scenario("a GPU function without a PCI Express capability", audio_without_pcie,
         dry_run(absent={GPU_AUDIO}), modes=(True,))
scenario("the port's Link Control 2 can't be read: v4's failure, after a warning",
         port_capability_at_end, dry_run(unreadable=PORT_CUT),
         fails=lambda s: plan(s, unreadable=PORT_CUT)[1], modes=(True,))
scenario("the GPU's Link Control 2 can't be read: v4's failure, after a warning",
         gpu_lnkctl2_absent_after_checks, dry_run(unreadable=GPU_CUT),
         fails=lambda s: plan(s, unreadable=GPU_CUT)[1], modes=(True,))

print("== without --dry-run: steps 1 to 3, the lock; the fake modprobe loads nothing")
# The model above, against this laptop's run written out by hand: the lock on the port and the
# GPU, the retrain on the port, each byte that changes, power/control "on" on every device on
# the path and every function of the GPU, in step 1 and again in step 4, the programs called,
# the lines of steps 4 and 5, and the lock record
LAPTOP_BYTES = {PORT: [(0x80, 0x40, 0x60), (0xa0, 0x04, 0x24)], GPU: [(0xa0, 0x05, 0x24)]}
LAPTOP_AWAKE = [GPU, PORT, SWITCH, ROOT_PORT, GPU, GPU_AUDIO]
LAPTOP_CALLS = [
    ("udevadm", ["settle", "--timeout=10"]),
    ("modprobe", ["--show-depends", "nvidia"]),     # the block's check (since step 17)
    ("modprobe", ["--show-depends", "nvidia_modeset"]),
    ("modprobe", ["--show-depends", "nvidia_drm"]),
    ("modprobe", ["--show-depends", "nvidia_uvm"]),
    ("journalctl", ["--sync"]), ("sync", []),       # right before the retrain (R4)
    ("journalctl", ["--sync"]), ("sync", []),       # before the driver loads (R4)
    ("modprobe", ["--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00"]),
    ("modprobe", ["--ignore-install", "nvidia_modeset"]),
    ("modprobe", ["--ignore-install", "nvidia_drm"]),
    ("modprobe", ["--ignore-install", "nvidia_uvm"]),
    ("udevadm", ["settle", "--timeout=30"]),
    ("nvidia-smi", ["-pm", "1"]),
    ("journalctl", ["--sync"]), ("sync", []),       # at the end (R4)
]
LAPTOP_LOCKED = [
    "GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))",
    "0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
    "0000:03:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
]
LAPTOP_END = ([step(4, "Loading the NVIDIA driver with runtime D3 off")]
              + [info(text) for text in LAPTOP_LOCKED]
              + [step(5, "Clocks: none"), info("Clocks and power left at driver defaults"),
                 info("Setup finished: Gen4 lock, clocks=none")])
LAPTOP_RECORD = dict(v=1, version="1.0.0-dev", gpu=GPU, port=PORT, gen=4, clocks="none", ok=True,
                     code="done", text="Setup finished: Gen4 lock, clocks=none", port_lnkctl2=0x24,
                     gpu_lnkctl2=0x24)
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
NVIDIA_LOAD = next(call for call in LAPTOP_CALLS if call[1][:2] == [IGNORE_INSTALL, "nvidia"])
if (stops.failure, stops.calls[-1], stops.awake) == (LOAD_FAILED, NVIDIA_LOAD, LAPTOP_AWAKE):
    ok("the model of v4's rules: with nothing loaded, this laptop's run stops at nvidia's load")
else:
    fail("the model of v4's rules, nothing loaded",
         f"end {stops.failure}, last call {stops.calls[-1]}, power/control {stops.awake}")
tail = whole.events[-len(LAPTOP_END):]
if (modelled, whole.awake, whole.calls, whole.failure, whole.modules, tail, record,
        inode_right) == (LAPTOP_BYTES, LAPTOP_AWAKE * 2, LAPTOP_CALLS, None, MODULES, LAPTOP_END,
                         LAPTOP_RECORD, True):
    ok("the model of v4's rules gives this laptop's whole run, as written out: 3 bytes, "
       f"{len(LAPTOP_AWAKE) * 2} power/control writes, {len(LAPTOP_CALLS)} programs, the lines "
       "of steps 4 and 5, and the lock record")
else:
    fail("the model of v4's rules for this laptop's whole run",
         f"bytes {modelled}, power/control {whole.awake}, calls {whole.calls}, end "
         f"{whole.failure}, modules {whole.modules}, last lines {tail}, record {record}, "
         f"inode right {inode_right}")

scenario("this laptop", fakesys.laptop, **real_run())
scenario("GEN 3: the link stays at Gen4, so the lock didn't take", fakesys.laptop,
         **real_run(gen=3), args=("3", "none"))
scenario("the link trained below GEN: v4's warning", laptop_with(**{GPU: dict(speed=3)}),
         **real_run())
scenario("ASPM on everywhere: off, then the links say so", laptop_with(**ASPM_ON),
         **real_run())
scenario("L1 PM Substates, enabled and not: the enable bits off", laptop_with(**L1SS_ON),
         **real_run())
scenario("Link Control 2 locked already, as v4 leaves it", laptop_with(**LOCKED), **real_run())


def power_control_folder(system):
    """power/control of the port is a folder, which egpuctl may write to but not into"""
    fakesys.laptop(system)
    system.set_folder(f"/sys/{system.devices[PORT]}/power/control")


def power_states(system):
    fakesys.laptop(system)
    system.set_power_state(ROOT_PORT, "D3hot")
    system.set_power_state(SWITCH, "D3\x1bcold")
    system.set_power_state(PORT, None)


scenario("power/control on already, missing, and odd", power_controls, **real_run())
scenario("power/control a folder: v4's warning", power_control_folder, **real_run())
scenario("power states but D0: v4's warnings", power_states, **real_run())
scenario("a root port above the GPU, --force", desktop,
         **real_run(path=DESKTOP, functions=[DESKTOP_GPU, DESKTOP_AUDIO]),
         args=("4", "none", "--force"))
scenario("the link keeps training: v4's two warnings, after its waits (R1)",
         laptop_with(**{PORT: dict(training=True)}), **real_run(), outputs=(False,),
         seconds=(WAITS, WAITS + 3))

print("== registers that can't be written: a warning, then on, or v4's failure in the lock")
scenario("a GPU function that doesn't answer: a warning, as in v4, and on", audio_silent,
         **real_run(unreadable=AUDIO_SILENT))
scenario("a GPU function without a PCI Express capability", audio_without_pcie,
         **real_run(absent={GPU_AUDIO}))
scenario("the port's Link Control 2 can't be read: v4's failure, after a warning",
         port_capability_at_end, **real_run(unreadable=PORT_CUT))
scenario("the GPU's Link Control 2 can't be read: v4's failure, after a warning",
         gpu_lnkctl2_absent_after_checks, **real_run(unreadable=GPU_CUT))

print("== writes that fail, as the kernel refuses them: a warning, then on, or v4's failure")


def port_read_only_at_sync(system):
    """The port's config file turns read-only at the sync before the retrain"""
    fakesys.laptop(system)
    config = config_file(PORT)
    system.add_program("journalctl", at_sync(
        f'[[ -w {config} ]] && mount --bind -o ro {config} {config}\n'))


scenario("a GPU function's writes fail: v4 goes on", fakesys.laptop,
         **real_run(read_only={GPU_AUDIO}), prefix=read_only(GPU_AUDIO))
scenario("the GPU's writes fail: v4's failure at its Link Control 2", fakesys.laptop,
         **real_run(read_only={GPU}), prefix=read_only(GPU))
scenario("the port's writes fail from the sync on: v4's failure at the retrain",
         port_read_only_at_sync, **real_run(read_only_at_sync={PORT}))

print("== the lock checked after the retrain, as v4 checks it")


def port_link_down(system):
    """The port's Link Status with Data Link Layer Link Active clear: its link is down"""
    return {(PORT, LINK_STATUS): system.pcie[PORT].registers()[LINK_STATUS][3] & ~0x2000}


scenario("the link goes down at the sync: the GPU doesn't come back after the retrain",
         writes_at_sync(port_link_down), **real_run(at_sync=port_link_down))

print("== H1: the target checked again before the retrain, after the sync")


def gpu_comes_back(system):
    """bash that has the GPU go away and come back: the same files in a new folder"""
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    return f"cp -a {gpu} {gpu}.new && rm -rf {gpu} && mv {gpu}.new {gpu}\n"


def gpu_back_at_sync(system):
    """The GPU goes away and comes back at the sync"""
    fakesys.laptop(system)
    system.add_program("journalctl", at_sync(gpu_comes_back(system)))


MOVED_BELOW = "0000:02:01.0"


def gpu_moved_at_sync(system):
    """The GPU's folder moves below another port at the sync, with its bus link: the same
    folder, so the same inode, but another parent"""
    fakesys.laptop(system)
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    other = shlex.quote(f"/sys/{system.devices[MOVED_BELOW]}")
    links_folder = os.path.join(system.sys, "bus", "pci", "devices")
    target = os.path.relpath(os.path.join(system.sys, system.devices[MOVED_BELOW], GPU),
                             links_folder)
    system.add_program("journalctl", at_sync(
        f"if [[ -d {gpu} ]]; then mv {gpu} {other}/ && "
        f"ln -sfn {shlex.quote(target)} /sys/bus/pci/devices/{GPU}; fi\n"))


def gpu_moved_back(system):
    """Undoes gpu_moved_at_sync()'s move, so the files can be compared"""
    old = os.path.join(system.sys, system.devices[GPU])
    os.rename(os.path.join(system.sys, system.devices[MOVED_BELOW], GPU), old)
    link = os.path.join(system.sys, "bus", "pci", "devices", GPU)
    os.remove(link)
    os.symlink(os.path.relpath(old, os.path.dirname(link)), link)


def port_upstream(system):
    """The port's Device/Port Type: a switch upstream port"""
    return {(PORT, "CAP_EXP+02.w"): 0x0002 | TYPE_UPSTREAM << 4}


scenario("the GPU comes back at the sync", gpu_back_at_sync,
         **real_run(changed_at_sync=GPU_GONE))
scenario("the GPU moves below another port at the sync", gpu_moved_at_sync,
         **real_run(changed_at_sync=PORT_MOVED), restore=gpu_moved_back)
scenario("the port turns into an upstream port at the sync", writes_at_sync(port_upstream),
         **real_run(at_sync=port_upstream, changed_at_sync=(
             "not-switch-port", NOT_SWITCH.replace("$DSP", PORT)
             .replace('$(type_name "$pt")', "switch upstream port"))))

print("== R3: Ctrl+C and termination signals held from the lock's first write until it is "
      "checked")


def signal_at_sync(name):
    """This laptop, whose fake journalctl sends egpuctl the signal NAME, such as INT, at the
    sync before the retrain, in the middle of the lock"""
    def build(system):
        fakesys.laptop(system)
        system.add_program("journalctl", at_sync(f"kill -{name} $PPID\n"))
    return build


scenario("Ctrl+C during the lock: the lock goes on, then the run stops", signal_at_sync("INT"),
         **real_run(after_lock=interrupted("SIGINT")), prefix=DEFAULT_SIGNALS)
scenario("SIGTERM during the lock: the same", signal_at_sync("TERM"),
         **real_run(after_lock=interrupted("SIGTERM")), prefix=DEFAULT_SIGNALS)
scenario("SIGHUP during the lock, ignored as under nohup: it stops nothing",
         signal_at_sync("HUP"), **real_run(), prefix=NOHUP)

with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    system.add_program("udevadm", "kill -INT $PPID\n")
    want_after = expected_files(system, everything(system), {}, True)
    got = run([*DEFAULT_SIGNALS, egpuctl, "run", "4", "none"], system.root)
    untouched = everything(system) == want_after
if got == (128 + signal.SIGINT, b"", b"", [], [SETTLE]) and untouched:
    ok("Ctrl+C before the lock, during udevadm settle: egpuctl ends at once, as in v4, and "
       "nothing is written but the run lock")
else:
    fail("Ctrl+C before the lock", f"got {got}, files as expected: {untouched}")

print("== step 4: the driver, as v4 loads it, and its checks once it is loaded")
NOT_INSERTED = "modprobe: ERROR: could not insert 'nvidia': No such device\n"
UVM_MISSING = ("modprobe: FATAL: Module nvidia_uvm not found in directory "
               "/lib/modules/7.2.9-1-MANJARO\nmodprobe: a second line\n")


def driver_changes_lnkctl2(system):
    """As the driver loads: the port's Link Control 2 without the lock's autonomous speed
    disable, but with a bit outside the lock's mask, and the GPU's back at Gen5, autonomous
    speed changes on"""
    return {(PORT, LNKCTL2): 0x0044, (GPU, LNKCTL2): 0x0005}


def driver_turns_aspm_on(system):
    """As the driver loads: ASPM L1 on the GPU and on the root port"""
    return {(GPU, ASPM): 0x0042, (ROOT_PORT, ASPM): 0x0042}


def gpu_lnkctl2_cut(system):
    """The GPU's config file as the driver might leave it: its Link Control 2 past the end of
    its part, the rest as it starts out"""
    return {GPU: (fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU], exp_at=0xd0).data,
                  {LNKCTL2})}


def gpu_all_ones(system):
    return {GPU: (b"\xff" * fakesys.CONFIG_SIZE, set(EVERY_REGISTER))}


def gpu_link_at_gen5(system):
    """The GPU's link at Gen5"""
    return {(GPU, LINK_STATUS): system.pcie[GPU].registers()[LINK_STATUS][3] & ~0xf | 5}


scenario("this laptop: the driver loads, as v4 loads it", fakesys.laptop, **real_run(load=Load()))
scenario("nvidia doesn't load: modprobe's message, then v4's failure", fakesys.laptop,
         **real_run(load=Load(fails=("nvidia",), output=NOT_INSERTED, exits=1)))
scenario("nvidia_uvm doesn't load: modprobe's lines as one warning, then v4's, and on",
         fakesys.laptop, **real_run(load=Load(fails=("nvidia_uvm",), output=UVM_MISSING,
                                              exits=1)), outputs=(False,))
scenario("modprobe fails, but the modules are there: loaded, as v4 judges it", fakesys.laptop,
         **real_run(load=Load(exits=1)), outputs=(False,))
scenario("the driver changes Link Control 2, and power states but D0: v4's warnings, the lock "
         "written again", power_states, **real_run(load=Load(at_load=driver_changes_lnkctl2)),
         outputs=(False,))
scenario("the driver turns ASPM on again: off again on every link, L1 substates too",
         laptop_with(**L1SS_ON), **real_run(load=Load(at_load=driver_turns_aspm_on)),
         outputs=(False,))
scenario("the GPU's Link Control 2 can't be read after the load: v4's warning, and on",
         fakesys.laptop, **real_run(load=Load(replace=gpu_lnkctl2_cut)), outputs=(False,))
scenario("the link above GEN after the load: v4's warning, and on", fakesys.laptop,
         **real_run(load=Load(at_load=gpu_link_at_gen5)), outputs=(False,))
scenario("the port's link goes down as the driver loads: v4's failure", fakesys.laptop,
         **real_run(load=Load(at_load=port_link_down)), outputs=(False,))

print("== H1 once the driver is loaded, before step 4's writes: the lock is lost")
scenario("the GPU doesn't answer once the driver is loaded: v4's failure, nothing more written",
         fakesys.laptop, **real_run(load=Load(replace=gpu_all_ones, changed=GPU_LOST_AFTER_LOAD)),
         outputs=(False,))
scenario("the GPU comes back as the driver loads", fakesys.laptop,
         **real_run(load=Load(script=gpu_comes_back, changed=GPU_GONE_LOADED)),
         outputs=(False,))
scenario("the port turns into an upstream port as the driver loads", fakesys.laptop,
         **real_run(load=Load(at_load=port_upstream, changed=PORT_CHANGED_LOADED)),
         outputs=(False,))

print("== R3 while the driver loads: held until it is checked, then the run stops")
scenario("Ctrl+C as the driver loads: step 4 goes on, then the run stops before the clocks",
         fakesys.laptop,
         **real_run(load=Load(script="kill -INT $PPID\n", interrupted="SIGINT")),
         prefix=DEFAULT_SIGNALS, outputs=(False,))
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    real_run(load=Load())["setup"](system)
    system.add_program("nvidia-smi", "kill -INT $PPID\n")
    rc, out, _, _, calls = run([*DEFAULT_SIGNALS, egpuctl, "run", "4", "none"], system.root)
    recorded = os.path.lexists(record_path(system))
    loaded_all = all(os.path.isdir(os.path.join(system.sys, "module", m)) for m in MODULES)
if (rc, calls[-1], recorded, loaded_all) == (128 + signal.SIGINT, smi_call(PERSISTENCE), False,
                                            True) and out.endswith(b"== 5/5 Clocks: none\n"):
    ok("Ctrl+C in step 5: egpuctl ends at once, as in v4; the driver is loaded, and no lock "
       "record is written")
else:
    fail("Ctrl+C in step 5", f"exit {rc}, last call {calls[-1:]}, recorded {recorded}, "
         f"modules {loaded_all}, stdout ends {out[-60:]!r}")

print("== step 5: the clocks, as v4's set_clocks() sets them through nvidia-smi")
scenario("low: the clocks limited, and the power limit its minimum, rounded up", fakesys.laptop,
         **real_run(load=Load(), clocks="low"), args=("4", "low"), outputs=(False,))
scenario("low: a minimum of whole watts, after spaces and before another line; neither "
         "setting takes", fakesys.laptop,
         **real_run(load=Load(), clocks="low", smi=Smi(lgc=1, pl=1, min_power=" 100.00 \n90\n")),
         args=("4", "low"), outputs=(False,))
scenario("low: a minimum that isn't a number", fakesys.laptop,
         **real_run(load=Load(), clocks="low", smi=Smi(min_power="[N/A]\n")),
         args=("4", "low"), outputs=(False,))
scenario("p0: the clocks pinned from 2000 MHz up to their maximum", fakesys.laptop,
         **real_run(load=Load(), clocks="p0"), args=("4", "p0"), outputs=(False,))
scenario("p0: a maximum below 2000 MHz; neither pin takes", fakesys.laptop,
         **real_run(load=Load(), clocks="p0", smi=Smi(lgc=1, lmc=1, max_graphics="1800\n")),
         args=("4", "p0"), outputs=(False,))
scenario("p0: a maximum it can't read", fakesys.laptop,
         **real_run(load=Load(), clocks="p0", smi=Smi(max_memory="")), args=("4", "p0"),
         outputs=(False,))
scenario("persistence mode fails: v4's warning, and on", fakesys.laptop,
         **real_run(load=Load(), smi=Smi(pm=1)), outputs=(False,))
scenario("neither udevadm nor nvidia-smi installed: no settle, and v4's warning", fakesys.laptop,
         **real_run(load=Load(), smi=None, udevadm=False), outputs=(False,))

print("== H7: one egpuctl at a time changes the system, through the run lock in /run/egpuctl")
for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        with system.hold_run_lock():
            snapshot = everything(system)
            out, err, journal = expected([], json_mode, BUSY)
            check(f"a run while another egpuctl holds the lock: busy, before anything"
                  f"{', --json' if json_mode else ''}",
                  [egpuctl, "run", "4", "none"] + (["--json"] if json_mode else []), 1, out, err,
                  journal, root=system.root, calls=SYNC)
            if everything(system) != snapshot:
                changed.append(f"busy{', --json' if json_mode else ''}")
held = []
scenario("a dry run while another egpuctl holds the lock: as ever, as it takes none",
         fakesys.laptop, dry_run(), modes=(True,), setup=lambda s: held.append(s.hold_run_lock()))
for holder in held:
    holder.close()


def nested(system):
    """A fake udevadm that, at the settle before the checks, while the run holds the lock,
    starts egpuctl's run, prepare and undo, and keeps what each printed and how it ended"""
    started = "".join(
        f'{shlex.quote(egpuctl)} {command} > "$call/{command.split()[0]}" 2>&1; '
        f'echo "exit $?" >> "$call/{command.split()[0]}"\n'
        for command in ("run 4 none --json", "prepare --json", "undo"))
    system.add_program("udevadm", f"[[ $2 == --timeout=10 ]] || exit 0\n{started}")


with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    nested(system)
    rc, out, _, _, _ = run([egpuctl, "run", "4", "none", "--json"], system.root)
    inner = {}
    for name in ("run", "prepare", "undo"):
        with open(os.path.join(system.root, "calls", "0", name), "rb") as f:
            inner[name] = f.read()
json_busy = result(False, *BUSY) + b"exit 1\n"
if (rc, inner) == (1, {"run": json_busy, "prepare": json_busy,
                       "undo": f"\n[X] {BUSY[1]}\nexit 1\n".encode()}) \
        and out.endswith(result(False, *LOAD_FAILED)):
    ok("run, prepare and undo started while a run goes on: busy, each; the run goes on")
else:
    fail("run, prepare and undo during a run", f"exit {rc}, they printed {inner}, the run ended "
         f"{out[-200:]!r}")

print("== the lock record: from step 1 on, root's and readable by all, written whole (S6)")
UMASK = ("/usr/bin/bash", "-c", 'umask 077; exec "$@"', "umask")


def run_folder_closed(system):
    """/run/egpuctl there already, but only for root's eyes"""
    fakesys.laptop(system)
    os.makedirs(run_folder(system), mode=0o700)
    os.chmod(run_folder(system), 0o700)


scenario("umask 077, and /run/egpuctl closed to others: the folder and the record readable by "
         "all, whatever the umask", run_folder_closed, **real_run(), prefix=UMASK)
scenario("the record a link to a file of its own: the link replaced, never followed",
         lambda s: (fakesys.laptop(s), fakesys.write(os.path.join(run_folder(s), "mine"), "mine\n"),
                    os.symlink("mine", record_path(s))),
         **real_run())


def record_folder(system):
    """A folder where the record goes: it can't be written"""
    fakesys.laptop(system)
    fakesys.write(os.path.join(record_path(system), "inside"), "")


for json_mode in (False, True):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        record_folder(system)
        model = real_run()
        want = (checks(dry=False) + before(system, dry=False) + model_run(system).events
                + [warn(RECORD_WRITE_FAILED + "Is a directory")])
        out, err, journal = expected(want, json_mode, LOAD_FAILED)
        check(f"a folder where the record goes: a warning, the run's own result stands"
              f"{', --json' if json_mode else ''}",
              [egpuctl, "run", "4", "none"] + (["--json"] if json_mode else []), 1, out, err,
              journal, root=system.root, calls=model["calls"](system) + SYNC)
        leftovers = [name for name in os.listdir(run_folder(system))
                     if name.startswith("state.json.")]
        if leftovers:
            changed.append(f"a folder where the record goes: {leftovers}")
for name, bad, reason in (("/run/egpuctl a link", "folder", "Not a directory"),
                          ("the lock a link", "lock", "Too many levels of symbolic links"),
                          ("the lock a folder", "lock folder", "Is a directory")):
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
        check(f"{name}: the run stops before anything, as it can't take the lock",
              [egpuctl, "run", "4", "none"], 1, out, err, journal, root=system.root, calls=SYNC)
        if everything(system) != snapshot:
            changed.append(name)

print("== the lock record, as status reads it back, and a second run leaves it")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    real_run(load=Load())["setup"](system)
    rc = run([egpuctl, "run", "4", "none"], system.root)[0]
    with open(record_path(system), "rb") as f:
        written = f.read()
    status = run([egpuctl, "status", "--json"], system.root)[1]
    lock = json.loads(status.splitlines()[-1]).get("lock") if status else None
    again = run([egpuctl, "run", "4", "none"], system.root)
    with open(record_path(system), "rb") as f:
        kept = f.read()
members = json.loads(written)
want_lock = dict(state="applies", ok=True, code="done", text=finished(4, "none"), gen=4,
                 clocks="none", time=members.get("time"), uptime=members.get("uptime"), gpu=GPU)
if (rc, lock, again[0], kept) == (0, want_lock, 1, written) \
        and again[2].endswith(f"\n[X] {loaded(LOADED, None)[1]}\n".encode()):
    ok("status finds the record of a run that locked the link, and it applies; a second run "
       "stops, the driver loaded, and leaves the record as it was")
else:
    fail("the record as status reads it", f"exit {rc}, lock {lock}, second run {again[:3]}, "
         f"record kept {kept == written}")

print("== v4's closing text, when stdout is a terminal")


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


with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    model = real_run(load=Load())
    model["setup"](system)
    want_out, want_err, want_journal = expected(model["events"](system, False), False, None,
                                                model["done"])
    master, slave = os.openpty()
    tty.setraw(slave)   # the bytes as egpuctl writes them, line breaks too
    chunks = []
    reader = threading.Thread(target=read_terminal, args=(master, chunks))
    reader.start()
    try:
        rc, _, err, journal, _ = run([egpuctl, "run", "4", "none"], system.root, stdout=slave)
    finally:
        os.close(slave)
        reader.join()
        os.close(master)
    shown = b"".join(chunks)
ready = ("\n" + READY.replace('$(gen_name "$gen")', speed(4)) + "\n").encode()
if (rc, shown, err, journal) == (0, want_out + ready, want_err, want_journal):
    ok("on a terminal, v4's closing text, after a blank line, and not in the journal")
else:
    fail("the closing text on a terminal", f"exit {rc}, stdout ends {shown[-400:]!r}, want "
         f"{ready!r}, stderr {err!r:.200}")

print("== R4: the journal synced right before the retrain, after the lock's writes, and before "
      "the driver loads")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    # At each sync the fake journalctl keeps a copy of the port's and the GPU's config files.
    system.add_program("journalctl", at_sync(f'cp {config_file(PORT)} "$call/port"\n'
                                             f'cp {config_file(GPU)} "$call/gpu"\n'))
    rc, _, _, _, calls = run([egpuctl, "run", "4", "none"], system.root)
    syncs = [n for n, call in enumerate(calls) if call == ("journalctl", ["--sync"])]

    def held_value(n, device, register):
        with open(os.path.join(system.root, "calls", str(n), device), "rb") as f:
            data = f.read()
        offset, width = fakesys.register_at(data, register)
        return int.from_bytes(data[offset:offset + width], "little")

    seen = [(held_value(n, "port", LNKCTL2), held_value(n, "gpu", LNKCTL2),
             held_value(n, "port", ASPM)) for n in syncs]
# At the first sync the lock is written on both, the retrain not yet; at the next ones, it is.
# The second comes right before nvidia's modprobe.
if rc == 1 and seen == [(0x0024, 0x0024, 0x0040), (0x0024, 0x0024, 0x0060),
                        (0x0024, 0x0024, 0x0060)] \
        and calls[syncs[1] + 2][0] == "modprobe":
    ok("the sync before the retrain comes after Link Control 2 of the port and the GPU, and "
       "before Retrain Link; the next one right before the driver loads")
else:
    fail("the syncs of R4", f"exit {rc}, calls {calls}, at each sync {seen}")

if changed:
    fail("every run changes what it must, and a dry run nothing",
         "not as expected after: " + ", ".join(changed))
else:
    ok(f"every run changed exactly what it wrote, and a dry run or a failed check nothing but "
       f"the run lock: {scenarios} runs, every file of sys, run, etc and boot")

print("== JSON lines, and R2: nobody reads stdout; a run still finishes and logs it all")
for args in (["4", "none", "--dry-run", "--json"], ["4", "none", "--json"],
             ["4", "fast", "--json"]):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        check_json_lines("run " + " ".join(args), run([egpuctl, "run"] + args, system.root)[1])
for dry, label in ((True, "run --dry-run --json"), (False, "run --json")):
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
            rc, _, err, journal, calls = run([egpuctl, "run", "4", "none", "--json"]
                                             + (["--dry-run"] if dry else []),
                                             system.root, stdout=write_end)
        finally:
            os.close(write_end)
        ended = clocks_now()
        after_run = everything(system)
        if want_record is not None:
            want_after[record_path(system)] = record_state(after_run.get(record_path(system)),
                                                           want_record, started, ended)
    if (rc, err, journal, calls, after_run == want_after) == (0, b"", want_journal, want_calls,
                                                              True):
        ok(f"{label} into a closed pipe: exit {rc}, the whole journal, every program called"
           + ("" if dry else ", every write made, the lock record"))
    else:
        fail(f"{label} into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal[:3]}..., calls {calls}, "
             f"files as expected {after_run == want_after}")

finish()
