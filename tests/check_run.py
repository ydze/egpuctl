"""check_run.py EGPUCTL V4: egpuctl run on fake systems: v4's checks, and the dry run.

Builds this laptop in many states and runs run on each, on the terminal and with --json.
stdout, stderr, the journal and the programs called are compared byte for byte with what v4
does, apart from the changes under Feature parity in docs/DESIGN.md. v4's messages, its step
titles, its writes in setpci's notation and its modules are taken from V4 itself, with
egpuctl's commands where v4 named its own.

The checks, in v4's order: the command line, not root and kernel lockdown (v4's preflight),
udevadm settle, the driver loaded already (each of v4's three explanations, with the time from
the kernel log or without it), no eGPU, a GPU bound to a driver, the port above it, USB4
low-power states and the block file, and GEN above the link's speed. Without --dry-run, run
stops after them with not-written-yet, until steps 12 and 13 write the rest.

The dry run: each write v4's five steps would make, with what is there and what the write would
leave, worked out here from the fake devices' registers by v4's rules (plan()); the programs
they would run; and registers that can't be written. No run changes any file of the fake
system, and none runs a program but udevadm settle, and the journal's sync after a failure.
Last, R2: a dry run finishes when nobody reads what it prints.
"""
import json
import os
import re
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check, check_json_lines, fail, finish, ok, result, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT,  # noqa: E402
                     SWITCH, TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie)

egpuctl, v4 = sys.argv[1], sys.argv[2]

LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]     # this laptop's PCI path, from the GPU up
LAPTOP_FUNCTIONS = [GPU, GPU_AUDIO]
SETTLE = ("udevadm", ["settle", "--timeout=10"])
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")
STEPS = 5

# ---- v4 itself: its messages and what it writes, as egpuctl must say and plan them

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

# egpuctl's own words for what is new: the dry run, --gpu, and the steps not written yet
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


# ---- v4's words for registers, from the fake devices' Pcie (fakesys.py)

def speed(gen):
    """v4's gen_name()"""
    return {1: "2.5GT/s (Gen1)", 2: "5GT/s (Gen2)", 3: "8GT/s (Gen3)", 4: "16GT/s (Gen4)",
            5: "32GT/s (Gen5)"}.get(gen, f"unknown ({gen})")


def device_line(address, pcie, unreadable=()):
    """v4's "$dev: $(lnkctl2_line "$dev"); $(aspm_line "$dev"); $(l1ss_line "$dev")" """
    if (address, "CAP_EXP+30.w") in unreadable:
        target = "LnkCtl2 unreadable"
    else:
        target = (f"target {speed(pcie.target)}, autonomous speed changes "
                  f"{'on' if pcie.autonomous else 'OFF'}")
    aspm = ("ASPM ?" if (address, "CAP_EXP+10.w") in unreadable
            else ("ASPM off", "ASPM L0s", "ASPM L1", "ASPM L0s+L1")[pcie.aspm])
    if pcie.l1ss is None:
        l1ss = "no L1 substates"
    elif pcie.l1ss & 0xf == 0:
        l1ss = "L1 substates off"
    else:
        l1ss = f"L1 substates ON (0x{pcie.l1ss & 0xf:x})"
    return f"{address}: {target}; {aspm}; {l1ss}"


def checks(path=LAPTOP, functions=LAPTOP_FUNCTIONS, dry=True, warnings=()):
    """v4's "Checks" when they pass"""
    return [step(0, STEP_CHECKS + (DRY if dry else "")), *map(warn, warnings),
            info(GPU_LINE.replace("$GPU", path[0])
                 .replace("${GPU_FUNCS[*]}", " ".join(functions))),
            info(PATH_LINE.replace("${CHAIN[*]}", " ".join(path)))]


def before(system, path=LAPTOP, dry=True, unreadable=()):
    """v4's "Before": show_state()"""
    gpu, port = path[0], path[1]
    g, p = system.pcie[gpu], system.pcie[port]
    return [step(0, STEP_BEFORE + (DRY if dry else "")),
            info(f"GPU link now: {speed(g.speed)} x{g.width}   (GPU max {speed(g.max_speed)}, "
                 f"port max {speed(p.max_speed)})"),
            info(device_line(port, p, unreadable)), info(device_line(gpu, g, unreadable))]


def functions_of(system, address):
    """v4's funcs_of(): the device's functions on the bus, in order"""
    return sorted(a for a in system.devices if a[:-1] == address[:-1])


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


def plan(system, gen=4, clocks="none", path=LAPTOP, smi=True, unreadable=(), absent=()):
    """v4's five steps on SYSTEM, as a dry run shows them: v4's writes, worked out from the fake
    devices' registers, and the programs v4 runs. UNREADABLE: (device, register) pairs that
    can't be read; ABSENT: devices without a PCI Express capability. Gives the events and how
    the dry run ends: None, or the failure (result code, message)."""
    events = []
    regs = {}   # (device, register) -> what it would hold after the writes so far

    def register(device, name):
        if (device, name) not in regs:
            values = system.pcie[device].registers()
            regs[device, name] = values[name][3] if name in values else None
        return regs[device, name]

    def write(device, notation):
        """v4's wr DEVICE NOTATION, REG=VALUE:MASK, as setpci does it"""
        name, change = notation.split("=")
        if device in absent:
            events.append(warn(f"Cannot write {device} {notation}: it doesn't have that "
                               "register"))
            return False
        if (device, name) in unreadable:
            events.append(warn(f"Cannot write {device} {notation}: it doesn't answer"))
            return False
        value, mask = (int(part, 16) for part in change.split(":"))
        now = register(device, name)
        then = (now & ~mask) | (value & mask)
        regs[device, name] = then
        digits = 8 if name.endswith(".l") else 4
        events.append(info(would_write(device, notation, f"{now:0{digits}x}",
                                       f"{then:0{digits}x}")))
        return True

    def dry(title):
        return title + DRY

    # 1/5 keep_awake: power/control of the path, then of the GPU's functions
    events.append(step(1, dry(STEP_AWAKE)))
    awake = set()
    for device in path + functions_of(system, path[0]):
        control = os.path.join(system.sys, system.devices[device], "power", "control")
        if not os.path.exists(control):
            continue
        now = "on" if device in awake else file_value(control)
        awake.add(device)
        events.append(info(would_write(device, "power/control=on", now, "on")))

    # 2/5 each_link aspm_off_link: below root ports and downstream ports
    events.append(step(2, dry(STEP_ASPM)))
    for child, parent in zip(path, path[1:]):
        if system.pcie[parent].type not in (TYPE_ROOT_PORT, TYPE_DOWNSTREAM):
            continue
        devices = functions_of(system, child) + [parent]
        for device in devices:
            write(device, ASPM_OFF)
        for device in devices:
            if (device not in absent and (device, "ECAP_L1PM+08.l") not in unreadable
                    and register(device, "ECAP_L1PM+08.l") is not None):
                write(device, L1SS_OFF)

    # 3/5 the lock, on the port and the GPU, then the retrain
    gpu, port = path[0], path[1]
    events.append(step(3, dry(STEP_LOCK.replace('$(gen_name "$gen")', speed(gen)))))
    lock = f"CAP_EXP+30.w={LOCK_BITS | gen:04x}:{LOCK_MASK}"
    for device in (port, gpu):
        if not write(device, lock):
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


def dry_run(path=LAPTOP, functions=LAPTOP_FUNCTIONS, warnings=(), **model):
    """The events of a dry run that passes every check: for scenario()"""
    def events(system, dry):
        planned, _ = plan(system, path=path, **model)
        return (checks(path, functions, dry, warnings)
                + before(system, path, dry, model.get("unreadable", ())) + planned)
    return events


# ---- the scenarios

changed = []    # scenarios after which the fake system wasn't as before
scenarios = 0


def everything(system):
    """Every file of the fake system, with its kind, permissions and data; but the programs'
    calls, and /run/mount, where run.sh's mount keeps notes of its own (libmount's utab)"""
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
             calls=(SETTLE,), prefix=()):
    """Runs run ARGS on a fake system that BUILD makes, with --dry-run and without (MODES), each
    on a fresh system, on the terminal and with --json. Expects EVENTS(system, dry), then the
    failure FAILS, (result code, message) or a function of the system that gives it, or else
    the dry run's end. The programs called are CALLS, then the journal's sync after a failure.
    No run may change the fake system."""
    global scenarios
    for dry in modes:
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            build(system)
            want = events(system, dry)
            failure = fails(system) if callable(fails) else fails
            snapshot = everything(system)
            label = f"{name}{', --dry-run' if dry else ''}"
            for json_mode in (False, True):
                out, err, journal = expected(want, json_mode, failure)
                command = ([*prefix, egpuctl, "run", *args] + (["--dry-run"] if dry else [])
                           + (["--json"] if json_mode else []))
                check(f"{label}{', --json' if json_mode else ''}", command,
                      1 if failure else 0, out, err, journal, root=system.root,
                      calls=list(calls) + (SYNC if failure else []))
            scenarios += 1
            now = everything(system)
            if now != snapshot:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | snapshot.keys()
                               if now.get(p) != snapshot.get(p))
                changed.append(f"{label}: {', '.join(paths[:4])}")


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

print("== without --dry-run: the checks and the link before, then not written yet")
scenario("this laptop", fakesys.laptop,
         lambda s, dry: checks(dry=False) + before(s, dry=False), fails=NOT_WRITTEN,
         modes=(False,))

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
         laptop_with(**{PORT: dict(aspm=2), GPU: dict(aspm=3), GPU_AUDIO: dict(aspm=2),
                        SWITCH: dict(aspm=1), ROOT_PORT: dict(aspm=2)}),
         dry_run(), modes=(True,))
scenario("L1 PM Substates, enabled and not",
         laptop_with(**{GPU: dict(l1ss=0x4000000f), GPU_AUDIO: dict(l1ss=0x5),
                        PORT: dict(l1ss=0x0), ROOT_PORT: dict(l1ss=0x3)}),
         dry_run(), modes=(True,))
scenario("Link Control 2 locked already, as v4 leaves it",
         laptop_with(**{PORT: dict(target=4, autonomous=False),
                        GPU: dict(target=4, autonomous=False)}),
         dry_run(), modes=(True,))


def power_controls(system):
    fakesys.laptop(system)
    system.set_power_control(PORT, "on")
    system.set_power_control(GPU, "on")
    system.set_power_control(GPU_AUDIO, None)
    system.set_power_control(SWITCH, "\x1b[31mauto")


scenario("power/control on already, missing, and odd", power_controls, dry_run(),
         modes=(True,))
scenario("nvidia-smi not installed",
         lambda s: (fakesys.laptop(s), s.add_program("nvidia-smi", installed=False)),
         dry_run(smi=False), modes=(True,))


def audio_silent(system):
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, b"\xff" * fakesys.CONFIG_SIZE)


def audio_without_pcie(system):
    fakesys.laptop(system)
    system.set_config(GPU_AUDIO, fakesys.config_space(NVIDIA, 0x22eb, AUDIO).data)


EVERY_REGISTER = ("CAP_EXP+02.w", "CAP_EXP+0c.l", "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+30.w",
                  "ECAP_L1PM+08.l")
scenario("a GPU function that doesn't answer: a warning, as in v4, and on", audio_silent,
         dry_run(unreadable={(GPU_AUDIO, r) for r in EVERY_REGISTER}), modes=(True,))
scenario("a GPU function without a PCI Express capability", audio_without_pcie,
         dry_run(absent={GPU_AUDIO}), modes=(True,))


def port_capability_at_end(system):
    """The port's PCI Express capability so near the end of its part that Link Control, Link
    Status and Link Control 2 lie past it: they can't be read, but its type and speed can"""
    fakesys.laptop(system)
    system.set_config(PORT, fakesys.config_space(fakesys.INTEL, 0x5786, BRIDGE,
                                                 system.pcie[PORT], exp_at=0xf0).data)


PORT_CUT = {(PORT, "CAP_EXP+10.w"), (PORT, "CAP_EXP+12.w"), (PORT, "CAP_EXP+30.w")}
scenario("the port's Link Control 2 can't be read: v4's failure, after a warning",
         port_capability_at_end, dry_run(unreadable=PORT_CUT),
         fails=lambda s: plan(s, unreadable=PORT_CUT)[1], modes=(True,))


def gpu_lnkctl2_absent_after_checks(system):
    """Only the GPU's Link Control 2 lies past the end of its part: the run stops at it"""
    fakesys.laptop(system)
    system.set_config(GPU, fakesys.config_space(NVIDIA, 0x2d04, VGA, system.pcie[GPU],
                                                exp_at=0xd0).data)


GPU_CUT = {(GPU, "CAP_EXP+30.w")}
scenario("the GPU's Link Control 2 can't be read: v4's failure, after a warning",
         gpu_lnkctl2_absent_after_checks, dry_run(unreadable=GPU_CUT),
         fails=lambda s: plan(s, unreadable=GPU_CUT)[1], modes=(True,))

if changed:
    fail("no run changes the fake system", "changed after: " + ", ".join(changed))
else:
    ok(f"no run changed a file of the fake system: {scenarios} scenarios, sys, run, etc and boot")

print("== JSON lines, and R2: nobody reads stdout; a dry run still finishes and logs it all")
with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
    system = fakesys.laptop(fakesys.FakeSystem(os.path.join(folder, "root")))
    for args in (["4", "none", "--dry-run", "--json"], ["4", "none", "--json"],
                 ["4", "fast", "--json"]):
        check_json_lines("run " + " ".join(args), run([egpuctl, "run"] + args, system.root)[1])
    _, _, want_journal = expected(dry_run()(system, True), True, None)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl, "run", "4", "none", "--dry-run", "--json"],
                                         system.root, stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (0, b"", want_journal, [SETTLE]):
        ok("run --dry-run --json into a closed pipe: exit 0, the whole journal, udevadm called")
    else:
        fail("run --dry-run --json into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal[:3]}..., calls {calls}")

finish()
