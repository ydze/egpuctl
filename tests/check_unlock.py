"""check_unlock.py EGPUCTL: egpuctl link --unlock on fake systems (since step 20), and its plan,
link --plan unlock, on the terminal and with --json.

--unlock puts Link Control 2 of the port and the GPU back at the PCIe defaults: under the lock's
mask, 002f, the target at each device's own Max Link Speed, and hardware autonomous speed changes
allowed. stdout, stderr, the journal and the programs called are compared byte for byte.
Afterwards every file of the fake system must be as it was, but for the run lock, the two config
files where the unlock wrote them, and the lock record in /run/egpuctl, whose members are
compared too.

The scenarios: v4's preflight; the checks, which change nothing: a driver at work on the GPU, the
eGPU, the port, the Max Link Speeds; the unlock on this laptop, locked, unlocked and with its link
below full speed, over a lock's record; its plan; writes that fail, both ends or neither; the
target checked again after the sync (H1); Ctrl+C and termination signals held from the first
change to the end (R3); the run lock (H7), which a plan doesn't take; and a lock record that
can't be written.
"""
import json
import os
import shlex
import stat
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import check, fail, finish, ok, result  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AMD, AUDIO, BRIDGE, GPU, GPU_AUDIO, NVIDIA, PORT, ROOT_PORT,  # noqa: E402
                     SWITCH, TYPE_ENDPOINT, TYPE_ROOT_PORT, VGA, Pcie)

egpuctl = sys.argv[1]
LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]   # this laptop's PCI path, from the GPU up
SYNC = [("journalctl", ["--sync"]), ("sync", [])]
RECORD_FILE = "/run/egpuctl/state.json"
DRY = " (dry run)"
DRY_DONE = "Dry run: nothing was changed."
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")

# The registers, by setpci's names
ASPM, LINK_STATUS, LINK_CAPABILITIES = "CAP_EXP+10.w", "CAP_EXP+12.w", "CAP_EXP+0c.l"
LNKCTL2, L1SS = "CAP_EXP+30.w", "ECAP_L1PM+08.l"
LOCK_MASK = 0x002f

# What link --unlock says
UNLOCK_STEP = "Unlocking the GPU link"
UNLOCKED = f"Link unlocked: Link Control 2 back at the defaults on {PORT} and {GPU}"
WOULD_RECORD = f"Would record the unlock in {RECORD_FILE}"
STAYS_LOCKED = ("so the link stays locked: unlocked, it could change speed, which resets the "
                "laptop. Reboot to unlock it.")
DRIVER_LOADED = ("driver-already-loaded", f"The NVIDIA driver is loaded, {STAYS_LOCKED}")
NO_GPU = ("no-gpu",
          "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")
BUSY = ("busy", "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, "
                "system --prepare or system --restore is running. Try again once it has "
                "finished.")
CHANGED_END = (" Nothing more is written, and the driver was NOT loaded. Run it again once the "
               "box has settled.")
GPU_GONE = ("gpu-changed", f"The GPU {GPU} went away or came back since the checks.{CHANGED_END}")
RECORD_WRITE_FAILED = f"Could not write the lock record {RECORD_FILE}: "


def bound_to(driver):
    return ("gpu-bound", f"The GPU is bound to the '{driver}' driver, {STAYS_LOCKED}")


def no_max(device):
    return ("write-failed", f"Cannot read the Max Link Speed of {device}, so its default target "
                            "is unknown; nothing was changed.")


def unlock_failed(device):
    return ("write-failed", f"Could not unlock the link: Link Control 2 of {device} couldn't be "
                            "written; nothing was changed.")


UNDONE = ("write-failed", f"Could not unlock the link: Link Control 2 of {GPU} couldn't be "
                          f"written, and {PORT} is back as it was, so the link stays as it was.")


def held(name):
    return (f"{name} came while egpuctl unlocked the link; held until both ends were back at the "
            "defaults")


def speed_stays(now, can):
    return (f"The link stays at {now} until it trains again, at a reboot or a replug; both ends "
            f"can do {can}")


def unlock_write(value):
    return f"{LNKCTL2}={value:04x}:{LOCK_MASK:04x}"


def would_write(device, write, now, then):
    return (f"Would write {device} {write}: {now:04x} -> {then:04x}"
            + (" (no change)" if now == then else ""))


def cannot_write(device, write):
    return f"Cannot write {device} {write}: the write failed"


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


# ---- the fake devices' registers, and v4's words for them

def register(system, device, name):
    """What register NAME of DEVICE holds in its config file now, or None if it isn't there"""
    with open(system.config_path(device), "rb") as f:
        data = f.read()
    at = fakesys.register_at(data, name)
    if at is None:
        return None
    offset, width = at
    return int.from_bytes(data[offset:offset + width], "little")


def unlocked_value(system, device):
    """Link Control 2 of DEVICE as the unlock leaves it: its own Max Link Speed as the target,
    autonomous speed changes allowed, under the lock's mask"""
    return ((register(system, device, LNKCTL2) & ~LOCK_MASK)
            | (register(system, device, LINK_CAPABILITIES) & 0xf))


def speed(gen):
    """v4's gen_name()"""
    return {1: "2.5GT/s (Gen1)", 2: "5GT/s (Gen2)", 3: "8GT/s (Gen3)", 4: "16GT/s (Gen4)",
            5: "32GT/s (Gen5)"}.get(gen, f"unknown ({gen})")


def state_lines(system, path=LAPTOP, lnkctl2=None):
    """v4's show_state() of the fake system as it is, but for Link Control 2 where LNKCTL2,
    {device: value}, says"""
    gpu, port = path[0], path[1]
    lnkctl2 = lnkctl2 or {}
    status = register(system, gpu, LINK_STATUS)

    def max_speed(device):
        return speed(register(system, device, LINK_CAPABILITIES) & 0xf)

    lines = [info(f"GPU link now: {speed(status & 0xf)} x{status >> 4 & 0x3f}   "
                  f"(GPU max {max_speed(gpu)}, port max {max_speed(port)})")]
    for device in (port, gpu):
        value = lnkctl2.get(device, register(system, device, LNKCTL2))
        aspm = ("ASPM off", "ASPM L0s", "ASPM L1",
                "ASPM L0s+L1")[register(system, device, ASPM) & 3]
        l1ss = register(system, device, L1SS)
        lines.append(info(f"{device}: target {speed(value & 0xf)}, autonomous speed changes "
                          f"{'OFF' if value & 0x20 else 'on'}; {aspm}; "
                          f"{'no L1 substates' if l1ss is None else 'L1 substates off'}"))
    return lines


def checks(path=LAPTOP, functions=(GPU, GPU_AUDIO), dry=False):
    """The checks when they pass"""
    return [step("Checks" + (DRY if dry else "")),
            info(f"GPU {path[0]} (functions: {' '.join(functions)})"),
            info(f"Path from GPU to the laptop: {' '.join(path)}")]


def before(system, path=LAPTOP, dry=False):
    return [step("Before" + (DRY if dry else "")), *state_lines(system, path)]


def unlocking(system, path=LAPTOP):
    """The unlock that succeeds on SYSTEM: its step, then show_state() of what it wrote"""
    gpu, port = path[0], path[1]
    return [step(UNLOCK_STEP), *state_lines(system, path, {
        port: unlocked_value(system, port), gpu: unlocked_value(system, gpu)})]


def unlock_plan(system, path=LAPTOP):
    """The plan's step and its two writes on SYSTEM, then where it would record the unlock"""
    events = [step(UNLOCK_STEP + DRY)]
    for device in (path[1], path[0]):
        events.append(info(would_write(
            device, unlock_write(register(system, device, LINK_CAPABILITIES) & 0xf),
            register(system, device, LNKCTL2), unlocked_value(system, device))))
    return events + [info(WOULD_RECORD)]


# ---- the fake system

def laptop(locked=True, **changes):
    """This laptop, by default locked as link --lock leaves it before the driver loads, or
    rather, as v4 does: link --unlock is for a link locked in a boot where the driver didn't
    load after it"""
    def build(system):
        fakesys.laptop(system, locked=locked, **changes)
    return build


def then(build, *changes):
    """BUILD, then each of CHANGES, a function of the system"""
    def both(system):
        build(system)
        for change in changes:
            change(system)
    return both


def at_sync(script):
    """A fake journalctl that runs SCRIPT, bash, at each journalctl --sync, while egpuctl waits
    for it: first the sync right before the writes (R4), then the next ones"""
    return f'[[ ${{1-}} == --sync ]] || exit 0\n{script}'


def config_file(address):
    """The config file of the device at ADDRESS, as the test's namespace has it"""
    return f"/sys/bus/pci/devices/{address}/config"


def read_only(*addresses):
    """Runs egpuctl with the config files of ADDRESSES on read-only mounts: read as ever, but a
    write to them fails, as one the kernel refuses"""
    configs = " ".join(config_file(address) for address in addresses)
    return ("/usr/bin/bash", "-c",
            f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"',
            "read-only")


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


def unlocked_files(system, path=LAPTOP):
    """The config files of the port and the GPU as the unlock leaves them"""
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
    """The state the lock record's file must be in: root's and readable by all, one line with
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


def recorded(system, path=LAPTOP):
    """The unlock's record but its times, as link --unlock writes it on SYSTEM"""
    gpu, port = path[0], path[1]
    return dict(gpu=gpu, inode=system.inode(gpu), port=port, action="unlock", ok=True,
                code="done", text=unlocked(path), port_lnkctl2=unlocked_value(system, port),
                gpu_lnkctl2=unlocked_value(system, gpu))


# ---- the scenarios

scenarios = 0


def scenario(name, build, events, calls=(), fails=None, done=None, record=None, locks=None,
             args=(), prefix=(), changes=None, plan=False, outputs=(False, True)):
    """Runs egpuctl link --unlock ARGS, or with PLAN link --plan unlock ARGS, on a fake system
    that BUILD makes, on the terminal and with --json (OUTPUTS), each on a fresh system. Expects
    EVENTS, then the failure FAILS, (result code, message), or the result DONE, or a plan's end;
    CALLS, then the journal's sync after a failure. Afterwards every file must be as it was, but
    for the run lock, which an unlock takes (LOCKS, by default unless it is a plan), the lock
    record with RECORD(system)'s members if given, and CHANGES(system), {path: state}, which
    are worked out before the run."""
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
            out, err, journal = expected(events(system) if callable(events) else events,
                                         json_mode, fails, done)
            command = [*prefix, egpuctl, "link", *action, *args] + (["--json"] if json_mode
                                                                     else [])
            started = clocks_now()
            check(label, command, 1 if fails else 0, out, err, journal, root=system.root,
                  calls=list(calls) + (SYNC if fails else []))
            ended = clocks_now()
            now = everything(system)
            path = system.path(RECORD_FILE)
            if want_record is not None:
                after[path] = record_state(now.get(path), want_record, started, ended)
            scenarios += 1
            if now != after:
                paths = sorted(os.path.relpath(p, system.root) for p in now.keys() | after.keys()
                               if now.get(p) != after.get(p))
                detail = [f"{p}: got {now.get(os.path.join(system.root, p))!r:.300}, want "
                          f"{after.get(os.path.join(system.root, p))!r:.300}" for p in paths]
                fail(f"{label}: the files afterwards", "\n".join(detail))
            else:
                ok(f"{label}: the files afterwards")


def unlocked(path=LAPTOP):
    """The unlock's last message, and the text of its result line and of its record"""
    return f"Link unlocked: Link Control 2 back at the defaults on {path[1]} and {path[0]}"


def unlock(system, path=LAPTOP, functions=(GPU, GPU_AUDIO), end=()):
    """The events of an unlock that succeeds on SYSTEM, with END before its last message"""
    return (checks(path, functions) + before(system, path) + unlocking(system, path)
            + list(end) + [info(unlocked(path))])


UNLOCK_CALLS = [*SYNC, *SYNC]   # before the writes, and at the end (R4)

print("== v4's preflight: root, then kernel lockdown, before anything")
scenario("not root", laptop(), [], fails=("not-root", "Please run with sudo."), locks=False,
         prefix=AS_USER)
scenario("lockdown", then(laptop(), lambda s: s.set_lockdown("integrity")), [],
         fails=("lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks "
                            "PCI register writes."), locks=False)

print("== the unlock on this laptop: Link Control 2 of the port, then of the GPU, at the defaults")
scenario("locked by link --lock: unlocked", laptop(), unlock, UNLOCK_CALLS, done=UNLOCKED,
         record=recorded, changes=unlocked_files)
scenario("--gpu the eGPU", laptop(), unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded,
         changes=unlocked_files, args=("--gpu", GPU))
scenario("over the lock's record, which the unlock's replaces",
         then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))), unlock,
         UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)
scenario("not locked: the same writes, which change nothing", laptop(locked=False), unlock,
         UNLOCK_CALLS, done=UNLOCKED, record=recorded)


def other_bits(system):
    """Link Control 2 with bits outside the lock's mask set, as the unlock must keep them:
    Enter Compliance, Selectable De-emphasis, and Compliance Preset/De-emphasis"""
    for device in (PORT, GPU):
        config = system.config_path(device)
        with open(config, "rb") as f:
            offset, width = fakesys.register_at(f.read(), LNKCTL2)
        system.patch_config(device, offset, width, register(system, device, LNKCTL2) | 0x7050)


scenario("the bits outside the lock's mask stay as they are", then(laptop(), other_bits), unlock,
         UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)


def link_at_gen3(system):
    """The GPU's Link Status: the link trained at Gen3"""
    with open(system.config_path(GPU), "rb") as f:
        offset, width = fakesys.register_at(f.read(), LINK_STATUS)
    system.patch_config(GPU, offset, width, register(system, GPU, LINK_STATUS) & ~0xf | 3)


scenario("the link below what both ends can do: it stays there, as nothing retrains it",
         then(laptop(), link_at_gen3),
         lambda s: unlock(s, end=[info(speed_stays("8GT/s (Gen3)", "16GT/s (Gen4)"))]),
         UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files)

print("== its plan: every check, and the two writes; no change, no run lock, no record")
scenario("--plan unlock", laptop(),
         lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
scenario("--plan unlock, not locked: no change", laptop(locked=False),
         lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
DESKTOP = ["0000:01:00.0", ROOT_PORT]
DESKTOP_FUNCTIONS = ("0000:01:00.0", "0000:01:00.1")


def desktop(system):
    """A GPU right below a root port, locked at Gen4"""
    link = dict(max_speed=4, max_width=16, speed=4, width=16, target=4, autonomous=False)
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport",
                      pcie=Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=True, **link))
    system.add_device(DESKTOP[0], ROOT_PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, **link))
    system.add_device(DESKTOP_FUNCTIONS[1], ROOT_PORT, NVIDIA, 0x22eb, AUDIO,
                      driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, **link))


NOT_SWITCH = ("not-switch-port", f"{ROOT_PORT} above the GPU is a root port, not an eGPU switch "
                                 "port. Stopping.")
scenario("a root port above the GPU", desktop, [step("Checks")], fails=NOT_SWITCH)
scenario("--plan unlock, a root port above the GPU", desktop, [step("Checks" + DRY)],
         fails=NOT_SWITCH, plan=True)
scenario("--plan unlock --force, a root port above the GPU", desktop,
         lambda s: (checks(DESKTOP, DESKTOP_FUNCTIONS, dry=True) + before(s, DESKTOP, dry=True)
                    + unlock_plan(s, DESKTOP)), plan=True, args=("--force",))
scenario("--unlock --force, a root port above the GPU", desktop,
         lambda s: unlock(s, DESKTOP, DESKTOP_FUNCTIONS), UNLOCK_CALLS, done=unlocked(DESKTOP),
         record=lambda s: recorded(s, DESKTOP), changes=lambda s: unlocked_files(s, DESKTOP),
         args=("--force",))

print("== the checks: a driver at work on the GPU, the eGPU, the Max Link Speeds; no change")


def bound(driver):
    def build(system):
        fakesys.laptop(system, locked=True)
        system.bind(GPU, driver)
    return build


def max_speed_unreadable(device):
    """DEVICE's Link Capabilities with Max Link Speed 0, which no device has"""
    def change(system):
        with open(system.config_path(device), "rb") as f:
            offset, width = fakesys.register_at(f.read(), LINK_CAPABILITIES)
        system.patch_config(device, offset, width,
                            register(system, device, LINK_CAPABILITIES) & ~0xf)
    return change


for plan in (False, True):
    checks_step = [step("Checks" + (DRY if plan else ""))]
    word = "--plan unlock" if plan else "--unlock"
    scenario(f"{word}: the driver loaded", laptop(driver=True), checks_step, fails=DRIVER_LOADED,
             plan=plan)
    scenario(f"{word}: the driver loaded, not locked", laptop(locked=False, driver=True),
             checks_step, fails=DRIVER_LOADED, plan=plan)
    scenario(f"{word}: the GPU bound to vfio-pci", bound("vfio-pci"), checks_step,
             fails=bound_to("vfio-pci"), plan=plan)
    scenario(f"{word}: no box", laptop(box=False), checks_step, fails=NO_GPU, plan=plan)
    scenario(f"{word}: --gpu an address not on the bus", laptop(), checks_step,
             fails=("gpu-not-found", "GPU address '0000:04:00.0' not found"),
             args=("--gpu", "0000:04:00.0"), plan=plan)
    for device in (PORT, GPU):
        scenario(f"{word}: the Max Link Speed of {device} unreadable",
                 then(laptop(), max_speed_unreadable(device)), checks(dry=plan),
                 fails=no_max(device), plan=plan)

print("== writes that fail: both ends or neither")
scenario("the port's write fails: nothing changed, the record as it was",
         then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))),
         lambda s: (checks() + before(s) + [step(UNLOCK_STEP),
                                            warn(cannot_write(PORT, unlock_write(4)))]),
         SYNC, fails=unlock_failed(PORT), prefix=read_only(PORT))
scenario("the GPU's write fails: the port back as it was, the record as it was",
         then(laptop(), lambda s: s.set_record(fakesys.record(inode=s.inode(GPU)))),
         lambda s: (checks() + before(s) + [
             step(UNLOCK_STEP), warn(cannot_write(GPU, unlock_write(5))),
             warn(f"Could not write Link Control 2 on {GPU}; putting {PORT} back as it was")]),
         SYNC, fails=UNDONE, prefix=read_only(GPU))
scenario("both writes fail", laptop(),
         lambda s: (checks() + before(s) + [step(UNLOCK_STEP),
                                            warn(cannot_write(PORT, unlock_write(4)))]),
         SYNC, fails=unlock_failed(PORT), prefix=read_only(PORT, GPU))

print("== H1: the target checked again after the sync, right before the writes")


def gpu_back_at_sync(system):
    """The GPU goes away and comes back at the sync: the same files in a new folder"""
    fakesys.laptop(system, locked=True)
    gpu = shlex.quote(f"/sys/{system.devices[GPU]}")
    system.add_program("journalctl", at_sync(
        f"cp -a {gpu} {gpu}.new && rm -rf {gpu} && mv {gpu}.new {gpu}\n"))


scenario("the GPU comes back at the sync: nothing written",
         gpu_back_at_sync, lambda s: checks() + before(s) + [step(UNLOCK_STEP)], SYNC,
         fails=GPU_GONE)

print("== R3: Ctrl+C and termination signals held from the first change to the end")
# Runs egpuctl with the signals R3 holds as they are by default, however the tests were started,
# since an ignored one is inherited; and then with SIGHUP ignored, as nohup does it
DEFAULT_SIGNALS = ("/usr/bin/env", "--default-signal=INT,TERM,HUP,QUIT")
NOHUP = DEFAULT_SIGNALS + ("/usr/bin/bash", "-c", 'trap "" HUP; exec "$@"', "nohup")


def signal_at_sync(name):
    """This laptop, locked, whose fake journalctl sends egpuctl the signal NAME, such as INT, at
    each sync: the first right before the writes"""
    def build(system):
        fakesys.laptop(system, locked=True)
        system.add_program("journalctl", at_sync(f"kill -{name} $PPID\n"))
    return build


for name in ("INT", "TERM"):
    scenario(f"SIG{name} at the sync: held, both written, then a warning",
             signal_at_sync(name), lambda s, name=name: unlock(s, end=[warn(held(f"SIG{name}"))]),
             UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files,
             prefix=DEFAULT_SIGNALS)
scenario("SIGHUP at the sync, ignored as under nohup: nothing said", signal_at_sync("HUP"),
         unlock, UNLOCK_CALLS, done=UNLOCKED, record=recorded, changes=unlocked_files,
         prefix=NOHUP)

print("== the run lock (H7): taken before anything; a plan takes none")
holders = []   # run locks taken, as another egpuctl would hold them


def holding(system):
    holders.append(system.hold_run_lock())


scenario("--unlock while another egpuctl holds the run lock: busy", then(laptop(), holding), [],
         fails=BUSY, locks=True)
scenario("--plan unlock while another egpuctl holds it: as ever", then(laptop(), holding),
         lambda s: checks(dry=True) + before(s, dry=True) + unlock_plan(s), plan=True)
for holder in holders:
    holder.close()

print("== a lock record that can't be written: a warning; the result stands")
scenario("the record's path a folder",
         then(laptop(), lambda s: os.makedirs(s.path(RECORD_FILE))),
         lambda s: unlock(s)[:-1] + [info(UNLOCKED),
                                     warn(RECORD_WRITE_FAILED + "Is a directory")],
         UNLOCK_CALLS, done=UNLOCKED, changes=unlocked_files)

print(f"  ({scenarios} runs)")
finish()
