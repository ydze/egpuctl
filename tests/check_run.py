"""check_run.py EGPUCTL V4: egpuctl run on fake systems: v4's checks, steps 1 to 3 (the lock),
and the dry run.

Builds this laptop in many states and runs run on each, on the terminal and with --json, each
on a fresh system. stdout, stderr, the journal, the programs called and every file of the fake
system afterwards are compared byte for byte with what v4 does, apart from the changes under
Feature parity in docs/DESIGN.md. v4's messages, its step titles, its writes in setpci's
notation, its waits and its modules are taken from V4 itself, with egpuctl's commands where v4
named its own.

The checks, in v4's order: the command line, not root and kernel lockdown (v4's preflight),
udevadm settle, the driver loaded already (each of v4's three explanations, with the time from
the kernel log or without it), no eGPU, a GPU bound to a driver, the port above it, USB4
low-power states and the block file, and GEN above the link's speed.

Without --dry-run, steps 1 to 3: power/control of the path and of the GPU's functions, then
their power states; ASPM and L1 substates off on every real link, then each link's report; the
lock, the retrain and the checks after it. What the run writes, says and ends with is worked
out here from the fake devices' registers by v4's rules (lock_run()), checked against this
laptop's run written out by hand; every file must then hold exactly what it wrote. The run
then stops with not-written-yet, until step 13 writes steps 4 and 5. The fake system doesn't
play the hardware's part yet (step 14's simulator will): a register keeps what is written to
it, and the link never retrains. So the fake journalctl, which the run starts right before the
retrain (R4), stands in: there it changes the fake system as the hardware or the kernel would,
or sends egpuctl a signal (R3). The link goes down, the GPU comes back or moves, the port turns
into another kind, its config file turns read-only. egpuctl must find each of these where it
checks the target again (H1) or the lock, and a signal must wait until the lock is checked.

The dry run: each write v4's five steps would make, with what is there and what the write would
leave, by the same rules (plan()); the programs they would run; and registers that can't be
written. A dry run changes no file, and runs no program but udevadm settle, and the journal's
sync after a failure.

Last, R2 and JSON lines: a run finishes when nobody reads what it prints.
"""
import json
import os
import re
import shlex
import signal
import stat
import sys
import tempfile
import time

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

# What v4's step 4 and 5 run: modprobe for each module, the first with its parameter, and
# nvidia-smi
MODULES = from_v4(r"^NV_MODULES=\(([^)]*)\)").split()
NVIDIA_PARAMETER = from_v4(r"load_mod nvidia (\S+) \|\|")
IGNORE_INSTALL = from_v4(r'modprobe (--ignore-install) "\$@"')
PERSISTENCE = from_v4(r"nvidia-smi (-pm 1) ")
LOW_CLOCKS = from_v4(r"nvidia-smi (-lgc 210,1000) ")
P0_LOWEST = from_v4(r"lo=\$\(\( mg < (\d+) \?")

# egpuctl's own words for what is new: the dry run, --gpu, the target checked again (H1), a
# write that fails, a signal held during the lock (R3), and the steps not written yet
DRY = " (dry run)"
DRY_DONE = "Dry run: nothing was changed."
SEVERAL = ("several-gpus", "Several NVIDIA GPUs found (0000:03:00.0 0000:0a:00.0). Choose one: "
           "sudo egpuctl ... --gpu <address>")
NOT_WRITTEN = ("not-written-yet", "'run' is not written yet")
CHECK_DRIVER = ("Would then keep the path awake, restore the lock and turn ASPM off again where "
                "the driver changed them, and check that the GPU still answers")
KEEP_CLOCKS = "Would leave clocks and power at driver defaults"
MIN_POWER = "Would set the power limit to its minimum, rounded up to whole watts"
PIN_CLOCKS = (f"Would pin the GPU clocks from the lower of their maximum and {P0_LOWEST} MHz up "
              "to their maximum, and the memory clock at its maximum")
CHANGED_END = (" Nothing more is written, and the driver was NOT loaded. Run it again once the "
               "box has settled.")
GPU_GONE = ("gpu-changed", f"The GPU {GPU} went away or came back since the checks.{CHANGED_END}")
GPU_SILENT = ("gpu-changed", f"The GPU {GPU} no longer answers as an NVIDIA GPU.{CHANGED_END}")
PORT_MOVED = ("gpu-changed", f"{PORT} is no longer the port above the GPU {GPU}.{CHANGED_END}")
WRITE_REFUSED = "the write failed"


def interrupted(name):
    return ("interrupted", f"Stopped by {name}, held until the lock was done: the link is "
            "locked, but the driver was NOT loaded.")


def check_lock(speed_name):
    return (f"Would then wait for the link to train and check that the GPU answers, at "
            f"{speed_name} or below")


def would_write(device, write, now, then):
    return (f"Would write {device} {write}: {now} -> {then}"
            + (" (no change)" if now == then else ""))


# ---- run's messages, as (kind, ...), and what output.c makes of them

def step(n, title):
    return ("step", n, title)


def info(text):
    return ("info", text)


def warn(text):
    return ("warn", text)


def line(event, **members):
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails):
    """What egpuctl prints and logs for EVENTS, then the failure FAILS, (result code, message),
    or the dry run's end: (stdout, stderr, journal)"""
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


def plan(system, gen=4, clocks="none", path=LAPTOP, smi=True, unreadable=(), absent=()):
    """v4's five steps on SYSTEM, as a dry run shows them: v4's writes, worked out from the fake
    devices' registers, and the programs v4 runs. UNREADABLE and ABSENT as for Registers. Gives
    the events and how the dry run ends: None, or the failure (result code, message)."""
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

    # 4/5 the modules
    events.append(step(4, dry(STEP_DRIVER)))
    for module in MODULES:
        parameter = f" {NVIDIA_PARAMETER}" if module == MODULES[0] else ""
        events.append(info(f"Would run modprobe {IGNORE_INSTALL} {module}{parameter}"))
    events.append(info(CHECK_DRIVER))

    # 5/5 the clocks
    events.append(step(5, dry(STEP_CLOCKS.replace("$clocks", clocks))))
    if not smi:
        events.append(warn(SMI_MISSING))
        return events, None
    events.append(info(f"Would run nvidia-smi {PERSISTENCE}"))
    if clocks == "none":
        events.append(info(KEEP_CLOCKS))
    elif clocks == "low":
        events += [info(f"Would run nvidia-smi {LOW_CLOCKS}"), info(MIN_POWER)]
    else:
        events.append(info(PIN_CLOCKS))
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


def lock_run(system, gen=4, path=LAPTOP, unreadable=(), absent=(), read_only=(), at_sync=None,
             read_only_at_sync=(), changed_at_sync=None, ends=NOT_WRITTEN):
    """v4's steps 1 to 3 on SYSTEM, as the run makes them, until step 13 writes steps 4 and 5.
    UNREADABLE, ABSENT and READ_ONLY as for Registers. What the fake journalctl does at the sync
    before the retrain: AT_SYNC(system) gives the registers it writes into config files,
    {(device, register): value}; READ_ONLY_AT_SYNC, the devices whose config file it puts on a
    read-only mount; CHANGED_AT_SYNC, the failure H1's check then finds. ENDS: how a run that
    gets through step 3 ends. Gives (events, failure, registers, awake, synced): the events, the
    failure, the registers the config files hold changed, the devices whose power/control the
    run writes, and whether it synced the journal before the retrain."""
    regs = Registers(system, unreadable, absent, read_only)
    events, awake = [], []
    gpu, port = path[0], path[1]

    def done(failure, synced):
        return events, failure, regs.changed, awake, synced

    def write(device, notation):
        made, event = regs.write(device, notation, dry=False)
        if event is not None:
            events.append(event)
        return made

    # 1/5 keep_awake: power/control of the path, then of the GPU's functions; then the power
    # state of each device on the path
    events.append(step(1, STEP_AWAKE))
    for device in path + functions_of(system, gpu):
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

    # 2/5 each_link aspm_off_link, then each_link report_link
    events.append(step(2, STEP_ASPM))
    for link_port, child in links(system, path):
        devices = functions_of(system, child) + [link_port]
        for device in devices:
            write(device, ASPM_OFF)
        for device in devices:
            if regs.read(device, L1SS) is not None:
                write(device, L1SS_OFF)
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
        if not write(device, lock_write(gen)):
            return done(("write-failed", LNKCTL2_FAILED.replace("$DSP", device)), False)
    if training(regs, port):
        events.append(warn(STILL_TRAINING))
    for (device, name), value in (at_sync(system) if at_sync else {}).items():
        regs.set(device, name, value)
    regs.read_only |= set(read_only_at_sync)
    if changed_at_sync is not None:
        return done(changed_at_sync, True)
    if not write(port, RETRAIN):
        return done(("write-failed", RETRAIN_FAILED.replace("$DSP", port)), True)
    if training(regs, port):
        events.append(warn(TRAINING_TIMEOUT))
    if not alive(system, regs, gpu, port):
        return done(GPU_LOST, True)
    current = (regs.read(gpu, LINK_STATUS) or 0) & 0xf
    if current > gen:
        return done(("lock-not-taken", LOCK_NOT_TAKEN.replace('$(gen_name "$cur")',
                                                              speed(current))), True)
    if current < gen:
        events.append(warn(BELOW_GEN.replace('$(gen_name "$cur")', speed(current))
                           .replace('$(gen_name "$gen")', speed(gen))))
    events.extend(state_lines(regs, path))
    return done(ends, True)


def changed_files(system, registers, awake):
    """What a run leaves in the fake system's files: the config files with REGISTERS,
    {(device, register): value}, written into them, and power/control of the devices in AWAKE
    as v4's echo on leaves it. {path: bytes}"""
    files = {}
    for (device, name), value in registers.items():
        path = system.config_path(device)
        if path not in files:
            with open(path, "rb") as f:
                files[path] = bytearray(f.read())
        offset, width = fakesys.register_at(files[path], name)
        files[path][offset:offset + width] = value.to_bytes(width, "little")
    for device in awake:
        files[power_control(system, device)] = bytearray(b"on\n")
    return {path: bytes(data) for path, data in files.items()}


def dry_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), **model):
    """The events of a dry run that passes every check: for scenario()"""
    def events(system, dry):
        planned, _ = plan(system, path=path, **model)
        return (checks(path, functions, dry, warnings)
                + before(system, path, dry, model.get("unreadable", ())) + planned)
    return events


def real_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), **model):
    """For scenario(): a run without --dry-run that passes every check, and what lock_run()
    says it does then"""
    def model_run(system):
        return lock_run(system, path=path, **model)

    def events(system, dry):
        return (checks(path, functions, False, warnings)
                + before(system, path, False, model.get("unreadable", ()))
                + model_run(system)[0])

    def changes(system):
        _, _, registers, awake, _ = model_run(system)
        return changed_files(system, registers, awake)

    def calls(system):
        return [SETTLE] + (SYNC if model_run(system)[4] else [])

    return dict(events=events, fails=lambda system: model_run(system)[1], changes=changes,
                calls=calls, modes=(False,))


# ---- the fake system: hooks in the fake programs, and egpuctl's mounts

def at_sync(script):
    """A fake journalctl that runs SCRIPT, bash, at each journalctl --sync, while egpuctl waits
    for it: first the sync right before the retrain (R4), then a failure's"""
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


def scenario(name, build, events, fails=None, args=("4", "none"), modes=(True, False),
             calls=(SETTLE,), prefix=(), changes=None, outputs=(False, True), restore=None,
             seconds=None):
    """Runs run ARGS on a fake system that BUILD makes, with --dry-run and without (MODES), on
    the terminal and with --json (OUTPUTS), each on a fresh system. Expects EVENTS(system, dry),
    then the failure FAILS, (result code, message) or a function of the system that gives it,
    or else the dry run's end. The programs called are CALLS, or a function of the system that
    gives them, then the journal's sync after a failure. Afterwards every file of the fake
    system must be as it was, but for what CHANGES(system), {path: bytes}, says a run without
    --dry-run writes; RESTORE(system) first undoes what a fake program moved. SECONDS: the
    shortest and the longest time a run may take."""
    global scenarios
    for dry in modes:
        for json_mode in outputs:
            with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
                system = fakesys.FakeSystem(os.path.join(folder, "root"))
                build(system)
                want = events(system, dry)
                failure = fails(system) if callable(fails) else fails
                called = calls(system) if callable(calls) else list(calls)
                snapshot = everything(system)
                after = dict(snapshot)
                if changes is not None and not dry:
                    for path, data in changes(system).items():
                        kind, mode, _ = snapshot[path]
                        after[path] = (kind, mode, data)
                label = f"{name}{', --dry-run' if dry else ''}{', --json' if json_mode else ''}"
                out, err, journal = expected(want, json_mode, failure)
                command = ([*prefix, egpuctl, "run", *args] + (["--dry-run"] if dry else [])
                           + (["--json"] if json_mode else []))
                start = time.monotonic()
                check(label, command, 1 if failure else 0, out, err, journal, root=system.root,
                      calls=called + (SYNC if failure else []))
                took = time.monotonic() - start
                if restore is not None:
                    restore(system)
                now = everything(system)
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

print("== v4's preflight: root, then kernel lockdown; nothing runs before them")
scenario("not root", fakesys.laptop, nothing, fails=NOT_ROOT, calls=(), prefix=AS_USER)
for mode in ("integrity", "confidentiality"):
    def locked_down(system, mode=mode):
        fakesys.laptop(system)
        system.set_lockdown(mode)
    scenario(f"lockdown {mode}", locked_down, nothing, fails=LOCKDOWN, calls=())

print("== udevadm settle, as v4 runs it before the checks")
scenario("udevadm missing: nothing runs, as in v4",
         lambda s: (fakesys.laptop(s), s.add_program("udevadm", installed=False)), dry_run(),
         modes=(True,), calls=())
scenario("udevadm settle fails: the run goes on, as in v4",
         lambda s: (fakesys.laptop(s), s.add_program("udevadm", "exit 1")), dry_run(),
         modes=(True,))

print("== the driver loaded already: v4's three explanations, and when it loaded")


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
scenario("both blocks in place", driver_loaded(), first_step, fails=loaded(LOADED))
scenario("no block file", driver_loaded(block=False), first_step,
         fails=loaded(LOADED_NO_BLOCK))
scenario("no boot blacklist", driver_loaded(blacklist=False), first_step,
         fails=loaded(LOADED_NO_BLACKLIST))
scenario("neither", driver_loaded(block=False, blacklist=False), first_step,
         fails=loaded(LOADED_NO_BLOCK))
scenario("no box: the driver comes first, as in v4", driver_loaded(box=False), first_step,
         fails=loaded(LOADED))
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


scenario("no box", lambda s: fakesys.laptop(s, box=False), first_step, fails=NO_GPU)
scenario("several GPUs", second_gpu, first_step, fails=SEVERAL)
scenario("several GPUs, --gpu picks one", second_gpu, dry_run(), args=("4", "none", "--gpu", GPU),
         modes=(True,))
scenario("--gpu not on the bus", fakesys.laptop, first_step,
         fails=("gpu-not-found", NOT_FOUND.replace("$GPU", "0000:05:00.0")),
         args=("4", "none", "--gpu", "0000:05:00.0"))

print("== the GPU bound to a driver, and the port above it")


def bound(driver):
    def build(system):
        fakesys.laptop(system)
        system.bind(GPU, driver)
    return build


scenario("bound to vfio-pci", bound("vfio-pci"), first_step,
         fails=("gpu-bound", BOUND.replace("$drv", "vfio-pci")))
scenario("bound to a driver with control codes in its name", bound("bad\x1b[31mname"),
         first_step, fails=("gpu-bound", BOUND.replace("$drv", "bad?[31mname")))


def port_silent(system):
    fakesys.laptop(system)
    system.set_config(PORT, b"\xff" * fakesys.CONFIG_SIZE)


scenario("the port reads as all ones", port_silent, first_step,
         fails=("port-unreadable", PORT_UNREADABLE.replace("$DSP", PORT)))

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
                .replace('$(type_name "$pt")', "root port")))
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


scenario("the GPU doesn't answer as NVIDIA's: nothing is written", gpu_not_nvidia,
         lambda s, dry: (checks(dry=dry) + before(s, dry=dry)
                         + [step(1, STEP_AWAKE + (DRY if dry else ""))]),
         fails=GPU_SILENT)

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
    CHECK_DRIVER,
    "Would run nvidia-smi -pm 1",
    "Would leave clocks and power at driver defaults",
]
with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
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

print("== without --dry-run: steps 1 to 3, the lock, then not written yet")
# The model above, against this laptop's run written out by hand: the lock on the port and
# the GPU, the retrain on the port, each byte that changes, and power/control "on" on every
# device on the path and every function of the GPU
LAPTOP_BYTES = {PORT: [(0x80, 0x40, 0x60), (0xa0, 0x04, 0x24)], GPU: [(0xa0, 0x05, 0x24)]}
LAPTOP_AWAKE = [GPU, PORT, SWITCH, ROOT_PORT, GPU, GPU_AUDIO]
with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
    laptop_system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    _, failure, written, awake, synced = lock_run(laptop_system)
    files = changed_files(laptop_system, written, [])
    modelled = {}
    for device in (PORT, GPU, SWITCH, ROOT_PORT, GPU_AUDIO):
        path = laptop_system.config_path(device)
        with open(path, "rb") as f:
            data = f.read()
        new = files.get(path, data)
        modelled[device] = [(i, a, b) for i, (a, b) in enumerate(zip(data, new)) if a != b]
    modelled = {device: diff for device, diff in modelled.items() if diff}
if (modelled, awake, failure, synced) == (LAPTOP_BYTES, LAPTOP_AWAKE, NOT_WRITTEN, True):
    ok("the model of v4's rules gives this laptop's run, as written out: 3 bytes, "
       f"{len(LAPTOP_AWAKE)} power/control writes")
else:
    fail("the model of v4's rules for this laptop's run",
         f"bytes {modelled}, power/control {awake}, end {failure}, synced {synced}")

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


def gpu_back_at_sync(system):
    """The GPU goes away and comes back at the sync: the same files in a new folder"""
    fakesys.laptop(system)
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    system.add_program("journalctl", at_sync(
        f"cp -a {gpu} {gpu}.new && rm -rf {gpu} && mv {gpu}.new {gpu}\n"))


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
         **real_run(ends=interrupted("SIGINT")), prefix=DEFAULT_SIGNALS)
scenario("SIGTERM during the lock: the same", signal_at_sync("TERM"),
         **real_run(ends=interrupted("SIGTERM")), prefix=DEFAULT_SIGNALS)
scenario("SIGHUP during the lock, ignored as under nohup: it stops nothing",
         signal_at_sync("HUP"), **real_run(), prefix=NOHUP)

with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    system.add_program("udevadm", "kill -INT $PPID\n")
    snapshot = everything(system)
    got = run([*DEFAULT_SIGNALS, egpuctl, "run", "4", "none"], system.root)
    untouched = everything(system) == snapshot
if got == (128 + signal.SIGINT, b"", b"", [], [SETTLE]) and untouched:
    ok("Ctrl+C before the lock, during udevadm settle: egpuctl ends at once, as in v4, and "
       "nothing is written")
else:
    fail("Ctrl+C before the lock", f"got {got}, files untouched: {untouched}")

print("== R4: the journal synced right before the retrain, after the lock's writes")
with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    # At each sync the fake journalctl keeps a copy of the port's and the GPU's config files.
    system.add_program("journalctl", at_sync(f'cp {config_file(PORT)} "$call/port"\n'
                                             f'cp {config_file(GPU)} "$call/gpu"\n'))
    rc, _, _, _, calls = run([egpuctl, "run", "4", "none"], system.root)
    syncs = [n for n, call in enumerate(calls) if call == ("journalctl", ["--sync"])]

    def held(n, device, register):
        with open(os.path.join(system.root, "calls", str(n), device), "rb") as f:
            data = f.read()
        offset, width = fakesys.register_at(data, register)
        return int.from_bytes(data[offset:offset + width], "little")

    seen = [(held(n, "port", LNKCTL2), held(n, "gpu", LNKCTL2), held(n, "port", ASPM))
            for n in syncs]
# At the first sync the lock is written on both, the retrain not yet; at the failure's, it is.
if rc == 1 and seen == [(0x0024, 0x0024, 0x0040), (0x0024, 0x0024, 0x0060)]:
    ok("the sync before the retrain comes after Link Control 2 of the port and the GPU, and "
       "before Retrain Link")
else:
    fail("the sync before the retrain", f"exit {rc}, calls {calls}, at each sync {seen}")

if changed:
    fail("every run changes what it must, and a dry run nothing",
         "not as expected after: " + ", ".join(changed))
else:
    ok(f"every run changed exactly what it wrote, and a dry run or a failed check nothing: "
       f"{scenarios} runs, every file of sys, run, etc and boot")

print("== JSON lines, and R2: nobody reads stdout; a run still finishes and logs it all")
for args in (["4", "none", "--dry-run", "--json"], ["4", "none", "--json"],
             ["4", "fast", "--json"]):
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        check_json_lines("run " + " ".join(args), run([egpuctl, "run"] + args, system.root)[1])
for dry, label in ((True, "run --dry-run --json"), (False, "run --json")):
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
        before_run = everything(system)
        if dry:
            want_events, want_end, want_calls = dry_run()(system, True), None, [SETTLE]
            want_files = {}
        else:
            model = real_run()
            want_events, want_end = model["events"](system, False), model["fails"](system)
            want_calls = model["calls"](system) + SYNC
            # the files the run writes, but those it writes back as they were
            want_files = {path: data for path, data in model["changes"](system).items()
                          if before_run[path][2] != data}
        _, _, want_journal = expected(want_events, True, want_end)
        read_end, write_end = os.pipe()
        os.close(read_end)
        try:
            rc, _, err, journal, calls = run([egpuctl, "run", "4", "none", "--json"]
                                             + (["--dry-run"] if dry else []),
                                             system.root, stdout=write_end)
        finally:
            os.close(write_end)
        after_run = everything(system)
        wrote = {path: after_run[path][2] for path in after_run
                 if after_run[path] != before_run.get(path)}
    if (rc, err, journal, calls, wrote) == (0 if dry else 1, b"", want_journal, want_calls,
                                            want_files):
        ok(f"{label} into a closed pipe: exit {rc}, the whole journal, every program called"
           + ("" if dry else ", every write made"))
    else:
        fail(f"{label} into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal[:3]}..., calls {calls}, "
             f"files written {sorted(wrote)[:4]}")

finish()
