"""Checks egpuctl link --unlock on fake systems, and its plan, link --plan unlock.

--unlock puts Link Control 2 of the port and the GPU back at the PCIe defaults: under the lock's
mask, 002f, the target at each device's own Max Link Speed, and hardware autonomous speed changes
allowed. It runs on fake systems, on the terminal and with --json, and stdout, stderr, the
journal and the programs called are compared byte for byte. Afterwards every file of the fake
system must be as it was, but for the run lock, the two config files where the unlock wrote
them, and the lock record in /run/egpuctl, whose members are compared too. It is needed because
the unlock writes the link's registers as root, where a write at the wrong moment resets the
laptop, so it must refuse whenever the driver could be at work, write both ends or neither, and
change nothing when a check fails. It runs as CTest's test unlock, in every build.

The scenarios: the preflight; the checks, which change nothing: a driver at work on the GPU, the
eGPU, the port, the Max Link Speeds; the unlock on this laptop, locked, unlocked and with its link
below full speed, over a lock's record; its plan; writes that fail, both ends or neither; the
target checked again after the sync (H1); Ctrl+C and termination signals held from the first
change to the end (R3); the run lock (H7), which a plan doesn't take; and a lock record that
can't be written.

Usage: check_unlock.py EGPUCTL

EGPUCTL is the egpuctl built. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import shlex
import stat
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import check, fail, finish, ok, result
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT, SWITCH, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie

# The egpuctl built, as CTest gives it.
egpuctl = sys.argv[1]

# This laptop's PCI path, from the GPU up.
LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]

# The programs egpuctl runs to get the journal onto the disk: when it fails, and before and after
# the writes.
SYNC = [("journalctl", ["--sync"]), ("sync", [])]

# The lock record's path, which the unlock's record replaces.
RECORD_FILE = "/run/egpuctl/state.json"

# What a plan's step titles end with.
DRY = " (dry run)"

# A plan's last line.
DRY_DONE = "Dry run: nothing was changed."

# Runs egpuctl as the user, not root.
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")

# The registers of ASPM (Link Control), Link Status and Link Capabilities, by setpci's names.
ASPM, LINK_STATUS, LINK_CAPABILITIES = "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+0c.l"

# Link Control 2 and L1 PM Substates Control 1, by setpci's names.
LNKCTL2, L1SS = "CAP_EXP+30.w", "ECAP_L1PM+08.l"

# The bits of Link Control 2 the lock writes, and the unlock too: the target and autonomous
# speed changes.
LOCK_MASK = 0x002f

# The title of the unlock's step.
UNLOCK_STEP = "Unlocking the GPU link"

# The result of the unlock on this laptop.
UNLOCKED = f"Link unlocked: Link Control 2 back at the defaults on {PORT} and {GPU}"

# What a plan says of the record it would write.
WOULD_RECORD = f"Would record the unlock in {RECORD_FILE}"

# The end of a failure that keeps the link locked because something could be at work on the GPU.
STAYS_LOCKED = "so the link stays locked: unlocked, it could change speed, which resets the laptop. Reboot to unlock it."

# The failure when the driver is loaded.
DRIVER_LOADED = ("driver-already-loaded", f"The NVIDIA driver is loaded, {STAYS_LOCKED}")

# The failure when no NVIDIA GPU is on the bus.
NO_GPU = ("no-gpu", "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")

# The failure while another egpuctl holds the run lock.
BUSY = ("busy", "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished.")

# The end of the failure when the GPU changed since the checks.
CHANGED_END = " Nothing more is written, and the driver was NOT loaded. Run it again once the box has settled."

# The failure when the GPU went away or came back since the checks (H1).
GPU_GONE = ("gpu-changed", f"The GPU {GPU} went away or came back since the checks.{CHANGED_END}")

# The start of the warning when the lock record can't be written.
RECORD_WRITE_FAILED = f"Could not write the lock record {RECORD_FILE}: "


def bound_to(driver):
    """Gives the failure when the GPU is bound to a driver other than NVIDIA's.

    It is needed because any driver bound to the GPU could be at work on it. It is used for the
    check of the GPU bound to vfio-pci.

    Args:
        driver: the driver's name.

    Returns:
        A tuple (result code, message).
    """
    return ("gpu-bound", f"The GPU is bound to the '{driver}' driver, {STAYS_LOCKED}")


def no_max(device):
    """Gives the failure when a device's Max Link Speed can't be read.

    It is needed because the unlock's target is each device's own Max Link Speed. It is used for
    the port and the GPU.

    Args:
        device: the device's address.

    Returns:
        A tuple (result code, message).
    """
    return ("write-failed", f"Cannot read the Max Link Speed of {device}, so its default target is unknown; nothing was changed.")


def unlock_failed(device):
    """Gives the failure when the first write, the port's, fails.

    It is needed for the writes that fail before anything changed. It is used for the port's
    write failing, alone or with the GPU's.

    Args:
        device: the address of the device whose write failed.

    Returns:
        A tuple (result code, message).
    """
    return ("write-failed", f"Could not unlock the link: Link Control 2 of {device} couldn't be written; nothing was changed.")


# The failure when the GPU's write fails, and the port is put back.
UNDONE = ("write-failed", f"Could not unlock the link: Link Control 2 of {GPU} couldn't be written, and {PORT} is back as it was, so the link stays as it was.")


def held(name):
    """Gives the warning after an unlock during which a signal came, held (R3).

    It is needed for the checks of R3. It is used for SIGINT and SIGTERM.

    Args:
        name: the signal's name, such as SIGINT.

    Returns:
        The warning's text.
    """
    return f"{name} came while egpuctl unlocked the link; held until both ends were back at the defaults"


def speed_stays(now, can):
    """Gives the line the unlock shows when the link is below what both ends can do.

    Nothing retrains the link, so it stays there until it trains again. It is needed for the
    check of the link at Gen3. It is used once.

    Args:
        now: the link's speed, in pcie.c's words.
        can: the speed both ends can do, in pcie.c's words.

    Returns:
        The line's text.
    """
    return f"The link stays at {now} until it trains again, at a reboot or a replug; both ends can do {can}"


def unlock_write(value):
    """Gives a write of Link Control 2 as setpci writes it: register=value:mask.

    It is needed for the messages that name a write. It is used for the plan's writes and the
    writes that fail.

    Args:
        value: the value written under the lock's mask.

    Returns:
        The write, in setpci's words.
    """
    return f"{LNKCTL2}={value:04x}:{LOCK_MASK:04x}"


def would_write(device, write, now, then):
    """Gives the line a plan shows for a write, with the register's value now and after it.

    It is needed for the plan's lines. It is used for both writes of each plan.

    Args:
        device: the device's address.
        write: the write, as unlock_write() gives it.
        now: the register's value now.
        then: its value after the write.

    Returns:
        The line's text, which ends with "(no change)" when the write changes nothing.
    """
    return f"Would write {device} {write}: {now:04x} -> {then:04x}" + (" (no change)" if now == then else "")


def cannot_write(device, write):
    """Gives the warning when a write fails.

    It is needed for the writes that fail. It is used for each of them.

    Args:
        device: the device's address.
        write: the write, as unlock_write() gives it.

    Returns:
        The warning's text.
    """
    return f"Cannot write {device} {write}: the write failed"


# ---- the messages, as (kind, text), and what output.c makes of them

def step(title):
    """Gives a step's message, as expected() takes it.

    It is needed so that a list of messages reads as what the unlock shows. It is used for every
    step a check expects.

    Args:
        title: the step's title.

    Returns:
        A tuple ("step", title).
    """
    return ("step", title)


def info(text):
    """Gives an info message, as expected() takes it.

    It is needed so that a list of messages reads as what the unlock shows. It is used for every
    info a check expects.

    Args:
        text: the message's text.

    Returns:
        A tuple ("info", text).
    """
    return ("info", text)


def warn(text):
    """Gives a warning, as expected() takes it.

    It is needed so that a list of messages reads as what the unlock shows. It is used for every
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

    A step's number and total are 0 in JSON, as the unlock's steps have none. It is needed so that
    a check gives the messages once, and gets the terminal's, the JSON's and the journal's from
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


# ---- the fake devices' registers, and pcie.c's words for them

def register(system, device, name):
    """Gives what a register of a fake device holds in its config file now.

    It is needed to work out what the unlock must show and write from the registers as the fake
    system has them. It is used for every value a check expects.

    Args:
        system: the FakeSystem.
        device: the device's address.
        name: the register, by setpci's name.

    Returns:
        Its value, or None if the device has no such register.
    """
    with open(system.config_path(device), "rb") as f:
        data = f.read()
    at = fakesys.register_at(data, name)
    if at is None:
        return None
    offset, width = at
    return int.from_bytes(data[offset:offset + width], "little")


def unlocked_value(system, device):
    """Gives Link Control 2 of a device as the unlock leaves it.

    Under the lock's mask, the target is the device's own Max Link Speed, and autonomous speed
    changes are allowed; the other bits stay. It is needed for the values the unlock must show,
    write and record. It is used for the port and the GPU of every unlock.

    Args:
        system: the FakeSystem.
        device: the device's address.

    Returns:
        The register's value.
    """
    return (register(system, device, LNKCTL2) & ~LOCK_MASK) | (register(system, device, LINK_CAPABILITIES) & 0xf)


def speed(gen):
    """Gives a link speed in words, as pcie_speed_text() does.

    It is needed for the lines of show_state(). It is used for every speed they show.

    Args:
        gen: the speed's number, 1 for 2.5GT/s and so on.

    Returns:
        The words, such as "16GT/s (Gen4)", or "unknown (N)".
    """
    return {
        1: "2.5GT/s (Gen1)",
        2: "5GT/s (Gen2)",
        3: "8GT/s (Gen3)",
        4: "16GT/s (Gen4)",
        5: "32GT/s (Gen5)",
    }.get(gen, f"unknown ({gen})")


def state_lines(system, path=LAPTOP, lnkctl2=None):
    """Gives show_state()'s lines for a fake system as it is, but for Link Control 2 where given.

    It is needed for the lines the unlock shows before it writes, and after. It is used by
    before() and unlocking().

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        lnkctl2: Link Control 2's values to show instead of the registers', {device: value}, or
            None.

    Returns:
        The lines, as info() gives them.
    """
    gpu, port = path[0], path[1]
    lnkctl2 = lnkctl2 or {}
    status = register(system, gpu, LINK_STATUS)

    def max_speed(device):
        """Gives a device's Max Link Speed in words.

        It is needed for the first line, which shows both ends'. It is used for the GPU and the
        port.

        Args:
            device: the device's address.

        Returns:
            The speed, in pcie.c's words.
        """
        return speed(register(system, device, LINK_CAPABILITIES) & 0xf)

    lines = [info(f"GPU link now: {speed(status & 0xf)} x{status >> 4 & 0x3f}   (GPU max {max_speed(gpu)}, port max {max_speed(port)})")]
    for device in (port, gpu):
        value = lnkctl2.get(device, register(system, device, LNKCTL2))
        aspm = ("ASPM off", "ASPM L0s", "ASPM L1", "ASPM L0s+L1")[register(system, device, ASPM) & 3]
        l1ss = register(system, device, L1SS)
        lines.append(info(f"{device}: target {speed(value & 0xf)}, autonomous speed changes {'OFF' if value & 0x20 else 'on'}; {aspm}; {'no L1 substates' if l1ss is None else 'L1 substates off'}"))
    return lines


def checks(path=LAPTOP, functions=(GPU, GPU_AUDIO), dry=False):
    """Gives the messages of the checks when they pass.

    It is needed by every run that gets past the checks. It is used for the unlocks and the
    plans.

    Args:
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        dry: whether it is a plan.

    Returns:
        The messages.
    """
    return [
        step("Checks" + (DRY if dry else "")),
        info(f"GPU {path[0]} (functions: {' '.join(functions)})"),
        info(f"Path from GPU to the laptop: {' '.join(path)}"),
    ]


def before(system, path=LAPTOP, dry=False):
    """Gives the step Before: show_state()'s lines for the fake system as it is.

    It is needed by every run that gets past the checks. It is used for the unlocks and the
    plans.

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        dry: whether it is a plan.

    Returns:
        The messages.
    """
    return [step("Before" + (DRY if dry else "")), *state_lines(system, path)]


def unlocking(system, path=LAPTOP):
    """Gives the unlock's step when it succeeds, then show_state() of what it wrote.

    It is needed by every unlock that succeeds. It is used by unlock().

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.

    Returns:
        The messages.
    """
    gpu, port = path[0], path[1]
    return [step(UNLOCK_STEP), *state_lines(system, path, {port: unlocked_value(system, port), gpu: unlocked_value(system, gpu)})]


def unlock_plan(system, path=LAPTOP):
    """Gives the plan's step and its two writes, then where it would record the unlock.

    It is needed by every plan that gets past the checks. It is used for each of them.

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.

    Returns:
        The messages.
    """
    events = [step(UNLOCK_STEP + DRY)]
    for device in (path[1], path[0]):
        events.append(info(would_write(device, unlock_write(register(system, device, LINK_CAPABILITIES) & 0xf), register(system, device, LNKCTL2), unlocked_value(system, device))))
    return events + [info(WOULD_RECORD)]


# ---- the fake system

def laptop(locked=True, **changes):
    """Gives a builder of this laptop, by default locked as link --lock leaves it.

    That is before the driver loads: link --unlock is for a link locked in a boot where the driver
    didn't load after it, as the unlock refuses while the driver could be at work. It is needed as
    the system the unlock runs on. It is used for nearly every scenario.

    Args:
        locked: whether the link is locked.
        **changes: the rest of fakesys.laptop()'s arguments, such as driver or box.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds this laptop on a fake system.

        It is needed as the builder laptop() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system, locked=locked, **changes)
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


def at_sync(script):
    """Gives a fake journalctl that runs a script at each journalctl --sync, while egpuctl waits.

    The first sync is the one right before the writes (R4), then come the next ones. It is
    needed to change the system, or send a signal, at that moment. It is used for the checks of
    H1 and R3.

    Args:
        script: bash code.

    Returns:
        The fake's script.
    """
    return f'[[ ${{1-}} == --sync ]] || exit 0\n{script}'


def config_file(address):
    """Gives the path of a device's config file, as the test's namespace has it.

    It is needed for the read-only mounts. It is used by read_only().

    Args:
        address: the device's address.

    Returns:
        The path.
    """
    return f"/sys/bus/pci/devices/{address}/config"


def read_only(*addresses):
    """Gives a command prefix that mounts the config files of devices read-only, then runs egpuctl.

    A config file is then read as ever, but a write to it fails, as one the kernel refuses. It
    is needed for the writes that fail. It is used for each of them.

    Args:
        *addresses: the devices' addresses.

    Returns:
        The prefix, a tuple of the command and its arguments.
    """
    configs = " ".join(config_file(address) for address in addresses)
    return ("/usr/bin/bash", "-c", f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"', "read-only")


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
    alone. It is needed because the unlock takes the run lock, and leaves its file (H7). It is
    used for every run that takes it.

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


def unlocked_files(system, path=LAPTOP):
    """Gives the config files of the port and the GPU as the unlock leaves them.

    It is needed to show that the unlock writes Link Control 2 and nothing else. It is used for
    every unlock that writes.

    Args:
        system: the FakeSystem, before the unlock.
        path: the PCI path, from the GPU up.

    Returns:
        The files' states, by their paths, in everything()'s form.
    """
    found = {}
    for device in (path[1], path[0]):
        config = system.config_path(device)
        with open(config, "rb") as f:
            data = bytearray(f.read())
        offset, width = fakesys.register_at(bytes(data), LNKCTL2)
        data[offset:offset + width] = unlocked_value(system, device).to_bytes(width, "little")
        found[config] = ("file", os.lstat(config).st_mode, bytes(data))
    return found


def record_state(got, want, started, ended):
    """Gives the state the lock record's file must be in, in everything()'s form.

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
    """Gives the time, and the time since boot, as the lock record has them.

    It is needed to check the record's time and uptime against the run's. It is used before and
    after every run.

    Returns:
        A tuple (Unix time, seconds since boot).
    """
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)


def recorded(system, path=LAPTOP):
    """Gives the unlock's record but its times, as link --unlock writes it on a fake system.

    It is needed for every unlock that succeeds, whose record the tray reads. It is used as
    scenario()'s record.

    Args:
        system: the FakeSystem, before the unlock.
        path: the PCI path, from the GPU up.

    Returns:
        The record's members, in egpuctl's order.
    """
    gpu, port = path[0], path[1]
    return dict(gpu=gpu, inode=system.inode(gpu), port=port, action="unlock", ok=True, code="done", text=unlocked(path), port_lnkctl2=unlocked_value(system, port), gpu_lnkctl2=unlocked_value(system, gpu))


# ---- the scenarios

# How many runs the scenarios have made.
scenarios = 0


def scenario(name, build, events, calls=(), fails=None, done=None, record=None, locks=None, args=(), prefix=(), changes=None, plan=False, outputs=(False, True)):
    """Runs egpuctl link --unlock, or link --plan unlock, on fake systems, and checks what it did.

    It runs on the terminal and with --json, each on a fresh system; checks its output, journal
    and calls; and afterwards every file must be as it was, but for the run lock, the lock
    record and the changes given. It is needed so that every case is checked alike, in both
    modes. It is used for every case.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        events: the messages it must show, as step(), info() and warn() give them, or a function
            of the system that gives them.
        calls: the programs it must call, before the journal's sync after a failure.
        fails: the failure it must end with, a tuple (result code, message), or None.
        done: the text of its result when it succeeds, or None for a plan's end.
        record: a function of the system that gives the lock record's members, as recorded()
            does, or None if it writes no record.
        locks: whether it takes the run lock; by default unless it is a plan.
        args: its arguments after the action, such as ("--gpu", GPU).
        prefix: a command to run egpuctl through.
        changes: a function of the system that gives the other files it changes, {path: state},
            worked out before the run, or None.
        plan: whether to run the plan, link --plan unlock.
        outputs: the modes to run in: False for the terminal, True for --json.
    """
    global scenarios
    if locks is None:
        locks = not plan
    action = ["--plan", "unlock"] if plan else ["--unlock"]
    for json_mode in outputs:
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            build(system)
            before_ = everything(system)
            after = dict(before_)
            if locks:
                after.update(lock_files(system))
            if changes is not None:
                after.update(changes(system))
            want_record = record(system) if record is not None else None
            label = f"{name}{', --json' if json_mode else ''}"
            out, err, journal = expected(events(system) if callable(events) else events, json_mode, fails, done)
            command = [*prefix, egpuctl, "link", *action, *args] + (["--json"] if json_mode else [])
            started = clocks_now()
            check(label, command, 1 if fails else 0, out, err, journal, root=system.root, calls=list(calls) + (SYNC if fails else []))
            ended = clocks_now()
            now = everything(system)
            path = system.path(RECORD_FILE)
            if want_record is not None:
                after[path] = record_state(now.get(path), want_record, started, ended)
            scenarios += 1
            if now != after:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys() if now.get(p) != after.get(p))
                detail = [f"{p}: got {now.get(os.path.join(system.root, p))!r:.300}, want {after.get(os.path.join(system.root, p))!r:.300}" for p in paths]
                fail(f"{label}: the files afterwards", "\n".join(detail))
            else:
                ok(f"{label}: the files afterwards")


def unlocked(path=LAPTOP):
    """Gives the unlock's last message, which is also the text of its result line and its record.

    It is needed for every unlock that succeeds. It is used by unlock() and recorded().

    Args:
        path: the PCI path, from the GPU up.

    Returns:
        The text.
    """
    return f"Link unlocked: Link Control 2 back at the defaults on {path[1]} and {path[0]}"


def unlock(system, path=LAPTOP, functions=(GPU, GPU_AUDIO), end=()):
    """Gives the messages of an unlock that succeeds on a fake system.

    It is needed for every unlock that succeeds. It is used as scenario()'s events.

    Args:
        system: the FakeSystem.
        path: the PCI path, from the GPU up.
        functions: the GPU's functions.
        end: messages before the last one.

    Returns:
        The messages.
    """
    return checks(path, functions) + before(system, path) + unlocking(system, path) + list(end) + [info(unlocked(path))]


# The programs an unlock calls: the journal's sync before the writes, and at the end (R4).
UNLOCK_CALLS = [*SYNC, *SYNC]

print("== the preflight: root, then kernel lockdown, before anything")
scenario("not root", laptop(), [], fails=("not-root", "Please run with sudo."), locks=False, prefix=AS_USER)
scenario("lockdown", then(laptop(), lambda s: s.set_lockdown("integrity")), [], fails=("lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks PCI register writes."), locks=False)

print("== the unlock on this laptop: Link Control 2 of the port, then of the GPU, at the defaults")
scenario("locked by link --lock: unlocked", laptop(), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)
scenario("--gpu the eGPU", laptop(), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files, args=("--gpu", GPU))
scenario("over the lock's record, which the unlock's replaces", then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)
scenario("not locked: the same writes, which change nothing", laptop(locked=False), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded)


def other_bits(system):
    """Sets bits outside the lock's mask in Link Control 2 of the port and the GPU.

    They are Enter Compliance, Selectable De-emphasis, and Compliance Preset/De-emphasis. It is
    needed to show that the unlock keeps them as they are. It is used for one scenario.

    Args:
        system: the FakeSystem.
    """
    for device in (PORT, GPU):
        config = system.config_path(device)
        with open(config, "rb") as f:
            offset, width = fakesys.register_at(f.read(), LNKCTL2)
        system.patch_config(device, offset, width, register(system, device, LNKCTL2) | 0x7050)


scenario("the bits outside the lock's mask stay as they are", then(laptop(), other_bits), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)


def link_at_gen3(system):
    """Sets the GPU's Link Status to a link trained at Gen3.

    It is needed to show that the unlock says the link stays below what both ends can do, as
    nothing retrains it. It is used for one scenario.

    Args:
        system: the FakeSystem.
    """
    with open(system.config_path(GPU), "rb") as f:
        offset, width = fakesys.register_at(f.read(), LINK_STATUS)
    system.patch_config(GPU, offset, width, register(system, GPU, LINK_STATUS) & ~0xf | 3)


scenario("the link below what both ends can do: it stays there, as nothing retrains it", then(laptop(), link_at_gen3), lambda s: unlock(s, end=[info(speed_stays("8GT/s (Gen3)", "16GT/s (Gen4)"))]), UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)

print("== its plan: every check, and the two writes; no change, no run lock, no record")
scenario("--plan unlock", laptop(), lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
scenario("--plan unlock, not locked: no change", laptop(locked=False), lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
# A desktop's PCI path: a GPU right below a root port.
DESKTOP = ["0000:01:00.0", ROOT_PORT]

# The functions of the desktop's GPU.
DESKTOP_FUNCTIONS = ("0000:01:00.0", "0000:01:00.1")


def desktop(system):
    """Builds a GPU right below a root port, locked at Gen4, as a desktop has it.

    It is needed to show that the unlock refuses a root port, as the lock does, and goes on with
    --force. It is used for four scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    link = dict(max_speed=4, max_width=16, speed=4, width=16, target=4, autonomous=False)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP[0], ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, **link))
    system.add_device(DESKTOP_FUNCTIONS[1], ROOT_PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, **link))


# The failure when the port above the GPU is a root port.
NOT_SWITCH = ("not-switch-port", f"{ROOT_PORT} above the GPU is a root port, not an eGPU switch port. Stopping.")
scenario("a root port above the GPU", desktop, [step("Checks")], fails=NOT_SWITCH)
scenario("--plan unlock, a root port above the GPU", desktop, [step("Checks" + DRY)], fails=NOT_SWITCH, plan=True)
scenario("--plan unlock --force, a root port above the GPU", desktop, lambda s: (checks(DESKTOP, DESKTOP_FUNCTIONS, dry=True) + before(s, DESKTOP, dry=True) + unlock_plan(s, DESKTOP)), plan=True, args=("--force",))
scenario("--unlock --force, a root port above the GPU", desktop, lambda s: unlock(s, DESKTOP, DESKTOP_FUNCTIONS), UNLOCK_CALLS, done=unlocked(DESKTOP), record=lambda s: recorded(s, DESKTOP), changes=lambda s: unlocked_files(s, DESKTOP), args=("--force",))

print("== the checks: a driver at work on the GPU, the eGPU, the Max Link Speeds; no change")


def bound(driver):
    """Gives a builder of this laptop, locked, with the GPU bound to a driver.

    It is needed for the check of a driver other than NVIDIA's bound to the GPU. It is used for
    vfio-pci.

    Args:
        driver: the driver's name.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds this laptop, locked, with the GPU bound to the driver.

        It is needed as the builder bound() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system, locked=True)
        system.bind(GPU, driver)
    return build


def max_speed_unreadable(device):
    """Gives a change that sets a device's Max Link Speed to 0, which no device has.

    It is needed for the check that the unlock's target is known before it writes. It is used
    for the port and the GPU.

    Args:
        device: the device's address.

    Returns:
        A function that makes the change on the FakeSystem it is given.
    """
    def change(system):
        """Sets the device's Max Link Speed to 0 in Link Capabilities.

        It is needed as the change max_speed_unreadable() gives. It is used once per run.

        Args:
            system: the FakeSystem.
        """
        with open(system.config_path(device), "rb") as f:
            offset, width = fakesys.register_at(f.read(), LINK_CAPABILITIES)
        system.patch_config(device, offset, width, register(system, device, LINK_CAPABILITIES) & ~0xf)
    return change


for plan in (False, True):
    checks_step = [step("Checks" + (DRY if plan else ""))]
    word = "--plan unlock" if plan else "--unlock"
    scenario(f"{word}: the driver loaded", laptop(driver=True), checks_step, fails=DRIVER_LOADED, plan=plan)
    scenario(f"{word}: the driver loaded, not locked", laptop(locked=False, driver=True), checks_step, fails=DRIVER_LOADED, plan=plan)
    scenario(f"{word}: the GPU bound to vfio-pci", bound("vfio-pci"), checks_step, fails=bound_to("vfio-pci"), plan=plan)
    scenario(f"{word}: no box", laptop(box=False), checks_step, fails=NO_GPU, plan=plan)
    scenario(f"{word}: --gpu an address not on the bus", laptop(), checks_step, fails=("gpu-not-found", "GPU address '0000:04:00.0' not found"), args=("--gpu", "0000:04:00.0"), plan=plan)
    for device in (PORT, GPU):
        scenario(f"{word}: the Max Link Speed of {device} unreadable", then(laptop(), max_speed_unreadable(device)), checks(dry=plan), fails=no_max(device), plan=plan)

print("== writes that fail: both ends or neither")
scenario("the port's write fails: nothing changed, the record as it was", then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), lambda s: (checks() + before(s) + [step(UNLOCK_STEP), warn(cannot_write(PORT, unlock_write(4)))]), SYNC, fails=unlock_failed(PORT), prefix=read_only(PORT))
scenario("the GPU's write fails: the port back as it was, the record as it was", then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), lambda s: (checks() + before(s) + [step(UNLOCK_STEP), warn(cannot_write(GPU, unlock_write(5))), warn(f"Could not write Link Control 2 on {GPU}; putting {PORT} back as it was")]), SYNC, fails=UNDONE, prefix=read_only(GPU))
scenario("both writes fail", laptop(), lambda s: (checks() + before(s) + [step(UNLOCK_STEP), warn(cannot_write(PORT, unlock_write(4)))]), SYNC, fails=unlock_failed(PORT), prefix=read_only(PORT, GPU))

print("== H1: the target checked again after the sync, right before the writes")


def gpu_back_at_sync(system):
    """Builds this laptop, locked, whose GPU goes away and comes back at the sync.

    It comes back as the same files in a new folder, so with a new inode. It is needed for H1:
    the target is checked again right before the writes, and a GPU that changed is not written.
    It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.laptop(system, locked=True)
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    system.add_program("journalctl", at_sync(f"cp -a {gpu} {gpu}.new && rm -rf {gpu} && mv {gpu}.new {gpu}\n"))


scenario("the GPU comes back at the sync: nothing written", gpu_back_at_sync, lambda s: checks() + before(s) + [step(UNLOCK_STEP)], SYNC, fails=GPU_GONE)

print("== R3: Ctrl+C and termination signals held from the first change to the end")
# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited.
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")

# Runs egpuctl with SIGHUP ignored, as nohup does it.
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")


def signal_at_sync(name):
    """Gives a builder of this laptop, locked, whose fake journalctl sends a signal at each sync.

    The first sync is the one right before the writes. It is needed for the checks of R3. It is
    used for SIGINT, SIGTERM and SIGHUP.

    Args:
        name: the signal's name, such as INT.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds this laptop, locked, with the fake journalctl that sends the signal.

        It is needed as the builder signal_at_sync() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.laptop(system, locked=True)
        system.add_program("journalctl", at_sync(f"kill -{name} $PPID\n"))
    return build


for name in ("INT", "TERM"):
    scenario(f"SIG{name} at the sync: held, both written, then a warning", signal_at_sync(name), lambda s, name=name: unlock(s, end=[warn(held(f"SIG{name}"))]), UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files, prefix=DEFAULT_SIGNALS)
scenario("SIGHUP at the sync, ignored as under nohup: nothing said", signal_at_sync("HUP"), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files, prefix=NOHUP)

print("== the run lock (H7): taken before anything; a plan takes none")
# The run locks taken, as another egpuctl would hold them, until the checks of the run lock end.
holders = []


def holding(system):
    """Takes a fake system's run lock, as another egpuctl would hold it, and keeps it in holders.

    It is needed for the checks of the run lock (H7). It is used with then().

    Args:
        system: the FakeSystem.
    """
    holders.append(system.hold_run_lock())


scenario("--unlock while another egpuctl holds the run lock: busy", then(laptop(), holding), [], fails=BUSY, locks=True)
scenario("--plan unlock while another egpuctl holds it: as ever", then(laptop(), holding), lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
for holder in holders:
    holder.close()

print("== a lock record that can't be written: a warning; the result stands")
scenario("the record's path a folder", then(laptop(), lambda s: os.makedirs(s.path(RECORD_FILE))), lambda s: unlock(s)[:-1] + [info(UNLOCKED), warn(RECORD_WRITE_FAILED + "Is a directory")], UNLOCK_CALLS, done=UNLOCKED, changes=unlocked_files)

print(f"  ({scenarios} runs)")
finish()
