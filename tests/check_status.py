"""check_status.py EGPUCTL: egpuctl status on fake systems, as v4's cmd_status() shows it.

Builds this laptop in many states and runs status on each, on the terminal and with --json.
stdout, stderr, the journal and the programs called are compared byte for byte with v4's
lines (apart from the changes under Feature parity in docs/parity.md), and with --json the
result line and its data too. The states: not root and kernel lockdown (v4's preflight), the
lock record in every state it can be in, supergfxd, the driver autoload blocks, the driver
loaded with and without the lock, a GPU that doesn't answer, no box, and what nvidia-smi
prints. Since step 17, whether the block works, as modprobe --show-depends tells it: the fake
modprobe answers as kmod would (fakesystem/kmod.py), with the NVIDIA driver 620's softdeps and
the softdep file, or as a scenario says. Since step 19, the clock record in every state it can
be in; since step 20, the unlock's record. Last, R2: status finishes when nobody reads its
output.
"""
import json
import os
import shlex
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import check, fail, finish, ok, result, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import EXP_AT, GPU, PORT, ROOT_PORT, SWITCH  # noqa: E402

egpuctl = sys.argv[1]
LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]   # this laptop's PCI path, from the GPU up
BLOCK = "/etc/modprobe.d/egpu-linklock.conf"
LINK_STATUS, LINK_CONTROL_2 = EXP_AT + 0x12, EXP_AT + 0x30   # where the fakes have them

# The programs status runs: v4's warn_conflicts(), the check of the block (since step 17), its
# nvidia-smi query, and after a failure the journal's sync
IS_ENABLED = ("systemctl", ["is-enabled", "supergfxd.service"])
IS_ACTIVE = ("systemctl", ["is-active", "supergfxd.service"])
MODULES = ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm")
SHOW = [("modprobe", ["--show-depends", module]) for module in MODULES]
CHECKED = (IS_ENABLED, IS_ACTIVE, *SHOW)
SMI = ("nvidia-smi", ["--query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,"
                      "clocks.gr,clocks.mem,power.draw", "--format=csv"])
SYNC = [("journalctl", ["--sync"]), ("sync", [])]
SMI_HEADER = ("pcie.link.gen.current, pcie.link.width.current, pstate, "
              "clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]")
SMI_VALUES = "4, 4, P8, 210 MHz, 405 MHz, 9.87 W"
NUMBERS = dict(link_gen="4", link_width="4", pstate="P8", graphics_clock="210 MHz",
               memory_clock="405 MHz", power_draw="9.87 W")

# What status says, in v4's words where v4 had them
NO_RECORD = ("In this boot: no lock recorded ('sudo egpuctl link --lock 4' locks the link and "
             "loads the driver)")
DONE_TEXT = "Setup finished: Gen4 lock, clocks=none"
RECORDED = f"In this boot: {DONE_TEXT} (754 s after boot)"
APPLIES = "The lock still applies: the same GPU, and Link Control 2 still holds it"
GPU_CHANGED = ("The lock is lost: the GPU went away or came back since. Don't use the eGPU; "
               "reboot.")
UNREADABLE = "The lock record /run/egpuctl/state.json can't be read"
SUPERGFXD = [
    "supergfxd (ASUS GPU switching) is enabled. It treats the eGPU as a built-in laptop GPU:",
    "it tries to load the driver, changes its power management and starts nvidia-powerd.",
    "Turn it off with:  sudo systemctl disable --now supergfxd"]
NOT_LOCKED = "nvidia-smi not run: the link isn't locked, so waking the GPU could reset the laptop"
NOT_ANSWERING = "nvidia-smi not run: the GPU doesn't answer"
NO_GPU = ("no-gpu",
          "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")
FAILED_TEXT = ("The GPU did not come back after retraining. The driver was NOT loaded. Reboot "
               "(box connected) before trying again.")
SOFTDEP_FILE = "/etc/modprobe.d/egpuctl-softdep.conf"
WORKS = ("The block works: modprobe would load none of nvidia, nvidia_modeset, nvidia_drm and "
         "nvidia_uvm (modprobe --show-depends)")
FIX = (f"'sudo egpuctl system --prepare', then a reboot, should fix it: it writes {BLOCK} as v4 "
       f"did, and {SOFTDEP_FILE}, without which modprobe skips the install line of a module with "
       "a softdep")


def skipped(asked, loaded):
    return (f"The block doesn't work: 'modprobe {asked}' would load {loaded}, as modprobe "
            "--show-depends shows")


def unchecked(why):
    return f"Could not check the block: {why}"

# v4's words for this laptop's Link Control 2, before and after the lock
PORT_TARGET = "target 16GT/s (Gen4), autonomous speed changes on"
GPU_TARGET = "target 32GT/s (Gen5), autonomous speed changes on"
LOCKED = "target 16GT/s (Gen4), autonomous speed changes OFF"


def lnkctl2_changed(device, now):
    return (f"The lock is lost: Link Control 2 of {device} no longer holds it ({now}). "
            "Don't use the eGPU; reboot.")


# ---- status's messages, as (kind, text), and what output.c makes of them

def step(title):
    return ("step", title)


def info(text):
    return ("info", text)


def warn(text):
    return ("warn", text)


def lock(*lines):
    """v4's first step, "Automatic setup", which became the lock record"""
    return [step("Link lock"), *lines]


def blocks(blacklist=True, block=True, driver=False, checked=(info(WORKS),)):
    """v4's "Driver autoload blocks", and with the block file in place what its check says,
    CHECKED (since step 17)"""
    return [step("Driver autoload blocks"),
            info("Boot blacklist: active in this boot" if blacklist
                 else "Boot blacklist: not active in this boot"),
            info(f"Block for apps / nvidia-modprobe: in place ({BLOCK})" if block
                 else "Block for apps / nvidia-modprobe: not in place"),
            *(checked if block else ()),
            info("NVIDIA driver: loaded" if driver else "NVIDIA driver: not loaded")]


def link_lines(port=PORT_TARGET, gpu=GPU_TARGET, now="16GT/s (Gen4) x4", gpu_max="32GT/s (Gen5)",
               gpu_aspm="ASPM off"):
    """v4's show_state()"""
    return [info(f"GPU link now: {now}   (GPU max {gpu_max}, port max 16GT/s (Gen4))"),
            info(f"{PORT}: {port}; ASPM off; no L1 substates"),
            info(f"{GPU}: {gpu}; {gpu_aspm}; no L1 substates")]


def link_state(lines=None, answers=True):
    """v4's "eGPU link state", up to nvidia-smi"""
    return [step("eGPU link state"), info(f"Path from GPU to the laptop: {' '.join(LAPTOP)}"),
            *(lines or link_lines()),
            info("GPU answers on the bus") if answers else warn("GPU does NOT answer on the bus")]


def smi_lines(output):
    return [info(line) for line in output.splitlines()]


LOCKED_LINES = link_lines(port=LOCKED, gpu=LOCKED)
READY = lock(info(NO_RECORD)) + blocks() + link_state()

# ---- the result line's data

LINK = dict(speed=4, width=4, gpu_max_speed=5, port_max_speed=4)
PORT_OPEN = dict(address=PORT, target_speed=4, autonomous=True, aspm=0, l1ss=None)
GPU_OPEN = dict(address=GPU, target_speed=5, autonomous=True, aspm=0, l1ss=None)
PORT_LOCKED = dict(PORT_OPEN, autonomous=False)
GPU_LOCKED = dict(GPU_OPEN, target_speed=4, autonomous=False)
LOCKED_PORTS = (PORT_LOCKED, GPU_LOCKED)


def data(lock=None, conflicts=(), blacklist=True, block=True, works=True, driver=False,
         answers=True, link=LINK, ports=(PORT_OPEN, GPU_OPEN), nvidia=None, clock=None):
    return dict(lock=lock or dict(state="none"), clock=clock or dict(state="none"),
                conflicts=list(conflicts),
                blocks=dict(boot_blacklist=blacklist, modprobe_block=block,
                            modprobe_block_works=works if block else None),
                driver_loaded=driver, gpu=dict(address=GPU, answers=answers), path=LAPTOP,
                link=link, ports=list(ports), nvidia=nvidia)


def lock_data(state, **changes):
    """lock in the result line, for a record that fakesys.record(**CHANGES) wrote"""
    members = dict(state=state, ok=True, code="done", text=DONE_TEXT, gen=4, clocks="none",
                   time=1795432251, uptime=754, gpu=GPU)
    members.update(changes)
    return members


def line(event, **members):
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, data_):
    """What egpuctl prints and logs for EVENTS, as output.c does, then its result: (stdout,
    stderr, journal)"""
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
    elif json_mode:
        out.append(result(True, "done", f"Status of the eGPU at {GPU}", **data_).decode())
    return "".join(out).encode(), "".join(err).encode(), journal


def scenario(name, build, events, data_=None, fails=None, calls=CHECKED, args=(), prefix=()):
    """Runs status on a fake system that BUILD makes, on the terminal and with --json. Expects
    EVENTS, then the result line with DATA_, or the failure FAILS: (result code, message). The
    programs called are CALLS, then the journal's sync after a failure. PREFIX goes before
    egpuctl's own command."""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        for json_mode in (False, True):
            out, err, journal = expected(events, json_mode, fails, data_)
            command = [*prefix, egpuctl, "status", *args] + (["--json"] if json_mode else [])
            check(f"{name}{', --json' if json_mode else ''}", command, 1 if fails else 0, out,
                  err, journal, root=system.root, calls=list(calls) + (SYNC if fails else []))


def printing(text):
    """A bash command that prints TEXT exactly"""
    return "printf '%s' " + shlex.quote(text)


SMI_PRINTS = printing(f"{SMI_HEADER}\n{SMI_VALUES}\n")


def locked_laptop(system, driver=True, smi=SMI_PRINTS):
    """This laptop, locked, with the driver loaded and nvidia-smi printing SMI_PRINTS"""
    fakesys.laptop(system, driver=driver, locked=True)
    system.add_program("nvidia-smi", smi)


def with_record(locked=True, driver=False, inode=0, **changes):
    """This laptop with a lock record: CHANGES go into it, INODE is added to the GPU's"""
    def build(system):
        fakesys.laptop(system, driver=driver, locked=locked)
        system.set_record(fakesys.record(inode=system.inode(GPU) + inode, **changes))
    return build


# ---- the scenarios

print("== v4's preflight: root, then kernel lockdown")
scenario("not root", fakesys.laptop, [], fails=("not-root", "Please run with sudo."), calls=(),
         prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
for mode in ("integrity", "confidentiality"):
    def locked_down(system, mode=mode):
        fakesys.laptop(system)
        system.set_lockdown(mode)
    scenario(f"lockdown {mode}", locked_down, [], calls=(), fails=(
        "lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks PCI "
        "register writes."))


def no_lockdown_file(system):
    fakesys.laptop(system)
    os.remove(os.path.join(system.sys, "kernel", "security", "lockdown"))


scenario("no lockdown file: as v4, nothing stops it", no_lockdown_file, READY, data())

print("== this laptop: ready to lock, locked by v4 or egpuctl, and the driver loaded without it")
scenario("ready to lock", fakesys.laptop, READY, data())
scenario("--gpu the eGPU", fakesys.laptop, READY, data(), args=("--gpu", GPU))
held = []   # run locks taken, as another egpuctl would hold them
scenario("while another egpuctl holds the run lock (H7): as ever, as status takes none",
         lambda system: (fakesys.laptop(system), held.append(system.hold_run_lock())), READY,
         data())
for holder in held:
    holder.close()
scenario("locked by v4, the driver loaded: nvidia-smi's numbers", locked_laptop,
         lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES)
         + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}"),
         data(driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS), calls=(*CHECKED, SMI))


def locked_by_egpuctl(system):
    locked_laptop(system)
    system.set_record(fakesys.record(inode=system.inode(GPU)))


scenario("locked by egpuctl, the driver loaded: the record applies", locked_by_egpuctl,
         lock(info(RECORDED), info(APPLIES)) + blocks(driver=True) + link_state(LOCKED_LINES)
         + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}"),
         data(lock=lock_data("applies"), driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS),
         calls=(*CHECKED, SMI))
scenario("the driver loaded without the lock: no nvidia-smi",
         lambda s: fakesys.laptop(s, driver=True),
         lock(info(NO_RECORD)) + blocks(driver=True) + link_state() + [warn(NOT_LOCKED)],
         data(driver=True))


def gpu_gone_silent(system):
    """The GPU's configuration space reads as all ones, as when it fell off the bus"""
    locked_laptop(system)
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


def port_link_down(system):
    """The port above the GPU reports its link down: no Data Link Layer Link Active"""
    locked_laptop(system)
    system.patch_config(PORT, LINK_STATUS, 2, 0x1044)   # Gen4 x4, slot clock


print("== a GPU that doesn't answer: no nvidia-smi")
scenario("the GPU reads as all ones", gpu_gone_silent,
         lock(info(NO_RECORD)) + blocks(driver=True)
         + link_state(link_lines(port=LOCKED, gpu="LnkCtl2 unreadable", now="unreadable",
                                 gpu_max="unknown (0)", gpu_aspm="ASPM ?"), answers=False)
         + [warn(NOT_ANSWERING)],
         data(driver=True, answers=False,
              link=dict(speed=None, width=None, gpu_max_speed=None, port_max_speed=4),
              ports=(PORT_LOCKED, dict(address=GPU, target_speed=None, autonomous=None,
                                       aspm=None, l1ss=None))))
scenario("the port reports its link down", port_link_down,
         lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES, answers=False)
         + [warn(NOT_ANSWERING)],
         data(driver=True, answers=False, ports=LOCKED_PORTS))

print("== no box: v4's message, after the blocks")
scenario("no box", lambda s: fakesys.laptop(s, box=False), lock(info(NO_RECORD)) + blocks(),
         fails=NO_GPU)
scenario("no box, --gpu", lambda s: fakesys.laptop(s, box=False),
         lock(info(NO_RECORD)) + blocks(),
         fails=("gpu-not-found", f"GPU address '{GPU}' not found"), args=("--gpu", GPU))
scenario("no box, the driver loaded", lambda s: fakesys.laptop(s, box=False, driver=True),
         lock(info(NO_RECORD)) + blocks(driver=True), fails=NO_GPU)

print("== the lock record: what the last run in this boot did, and whether it still applies")
scenario("it applies", with_record(),
         lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES),
         data(lock=lock_data("applies"), ports=LOCKED_PORTS))
scenario("a member it doesn't know is passed over", with_record(later=1),
         lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES),
         data(lock=lock_data("applies"), ports=LOCKED_PORTS))
scenario("the run failed", with_record(locked=False, ok=False, code="gpu-lost-after-retrain",
                                       text=FAILED_TEXT),
         lock(warn(f"In this boot, the last run FAILED (754 s after boot): {FAILED_TEXT}"))
         + blocks() + link_state(),
         data(lock=lock_data("failed", ok=False, code="gpu-lost-after-retrain", text=FAILED_TEXT)))
def failed_early(system):
    """A run that stopped before it found the GPU: the record has no GPU and no lock"""
    fakesys.laptop(system)
    system.set_record(fakesys.record(ok=False, code="no-gpu", text=NO_GPU[1], gpu=None,
                                     inode=None, port=None, port_lnkctl2=None, gpu_lnkctl2=None))


scenario("the run failed before it found the GPU", failed_early,
         lock(warn(f"In this boot, the last run FAILED (754 s after boot): {NO_GPU[1]}"))
         + blocks() + link_state(),
         data(lock=lock_data("failed", ok=False, code="no-gpu", text=NO_GPU[1], gpu=None)))
scenario("control codes in its text reach nobody", with_record(
             locked=False, ok=False, code="lock-not-taken", text="a\x1b[31mb\tc\x7f\nd"),
         lock(warn("In this boot, the last run FAILED (754 s after boot): a?[31mb?c?\nd"))
         + blocks() + link_state(),
         data(lock=lock_data("failed", ok=False, code="lock-not-taken", text="a?[31mb?c?\nd")))
scenario("the GPU came back since: a new sysfs inode", with_record(inode=1),
         lock(info(RECORDED), warn(GPU_CHANGED)) + blocks() + link_state(LOCKED_LINES),
         data(lock=lock_data("lost"), ports=LOCKED_PORTS))


def gpu_gone(system):
    fakesys.laptop(system, box=False)
    system.set_record(fakesys.record(inode=4711))


scenario("the GPU has gone", gpu_gone, lock(info(RECORDED), warn(GPU_CHANGED)) + blocks(),
         fails=NO_GPU)


def gpu_reset(system, value=0x0005):
    """The GPU's Link Control 2 back as it starts out, as after a reset"""
    with_record()(system)
    system.patch_config(GPU, LINK_CONTROL_2, 2, value)


scenario("the GPU's Link Control 2 was reset", gpu_reset,
         lock(info(RECORDED), warn(lnkctl2_changed(GPU, GPU_TARGET))) + blocks()
         + link_state(link_lines(port=LOCKED)),
         data(lock=lock_data("lost"), ports=(PORT_LOCKED, GPU_OPEN)))
scenario("the GPU's Link Control 2 reads as all ones", lambda s: gpu_reset(s, 0xffff),
         lock(info(RECORDED), warn(lnkctl2_changed(GPU, "LnkCtl2 unreadable"))) + blocks()
         + link_state(link_lines(port=LOCKED, gpu="LnkCtl2 unreadable")),
         data(lock=lock_data("lost"),
              ports=(PORT_LOCKED, dict(GPU_OPEN, target_speed=None, autonomous=None))))
scenario("the port's Link Control 2 doesn't hold the lock", with_record(locked=False),
         lock(info(RECORDED), warn(lnkctl2_changed(PORT, PORT_TARGET))) + blocks() + link_state(),
         data(lock=lock_data("lost")))
scenario("a lock's record with its action", with_record(action="lock"),
         lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES),
         data(lock=lock_data("applies"), ports=LOCKED_PORTS))

print("== the unlock's record (since step 20): the last link command unlocked the link")
UNLOCKED = f"In this boot: {fakesys.UNLOCKED_TEXT} (1903 s after boot)"


def unlock_data(**changes):
    """lock in the result line, for a record that fakesys.unlock_record(**CHANGES) wrote"""
    return lock_data("unlocked", text=fakesys.UNLOCKED_TEXT, gen=None, clocks=None,
                     time=1795433400, uptime=1903, **changes)


def with_unlock_record(locked=False, driver=False, box=True, inode=0):
    """This laptop with an unlock's record, INODE added to the GPU's"""
    def build(system):
        fakesys.laptop(system, locked=locked, driver=driver, box=box)
        system.set_record(fakesys.unlock_record(inode=(system.inode(GPU) if box else 4711)
                                                + inode))
    return build


scenario("unlocked: nothing to check, the link's lines show it", with_unlock_record(),
         lock(info(UNLOCKED)) + blocks() + link_state(), data(lock=unlock_data()))
scenario("unlocked, and the GPU came back since: still nothing to check",
         with_unlock_record(inode=1), lock(info(UNLOCKED)) + blocks() + link_state(),
         data(lock=unlock_data()))
scenario("unlocked, then locked by v4: Link Control 2 shows it", with_unlock_record(locked=True),
         lock(info(UNLOCKED)) + blocks() + link_state(LOCKED_LINES),
         data(lock=unlock_data(), ports=LOCKED_PORTS))
scenario("unlocked, then the driver loaded: no nvidia-smi", with_unlock_record(driver=True),
         lock(info(UNLOCKED)) + blocks(driver=True) + link_state() + [warn(NOT_LOCKED)],
         data(lock=unlock_data(), driver=True))
scenario("unlocked, and the GPU has gone", with_unlock_record(box=False),
         lock(info(UNLOCKED)) + blocks(), fails=NO_GPU)

print("== lock records egpuctl can't read")
GOOD = fakesys.record()
for name, text in (
        ("not JSON", "not a record\n"),
        ("empty", ""),
        ("of interface 2", fakesys.record(v=2)),
        ("without its text", fakesys.record(text=None)),
        ("a success that wrote no lock", fakesys.record(port_lnkctl2=None, gpu_lnkctl2=None)),
        ("a member twice", '{"gen":4,' + GOOD[1:]),
        ("ok, but its code isn't done", fakesys.record(code="busy")),
        ("GEN 5", fakesys.record(gen=5)),
        ("two lines", GOOD + GOOD),
        ("white space", json.dumps(json.loads(GOOD)) + "\n"),
        ("longer than any record", GOOD[:-2] + "," + '"x":' + '"' + "x" * 17000 + '"}\n'),
        # an unlock's (since step 20): never of one that failed, never with GEN or CLOCKS
        ("of an unlock that failed", fakesys.unlock_record(ok=False, code="write-failed")),
        ("of an unlock with GEN", fakesys.unlock_record(gen=4)),
        ("of an unlock with CLOCKS", fakesys.unlock_record(clocks="none")),
        ("of an unlock without Link Control 2",
         fakesys.unlock_record(port_lnkctl2=None, gpu_lnkctl2=None)),
        ("of an unlock without the GPU", fakesys.unlock_record(gpu=None, inode=None, port=None)),
        ("of a lock without GEN", fakesys.record(gen=None, action="lock")),
        ("with an action it doesn't know", fakesys.unlock_record(action="relock")),
        ("with action null", fakesys.unlock_record(action=None).replace('"ok"',
                                                                        '"action":null,"ok"'))):
    def unreadable(system, text=text):
        fakesys.laptop(system, locked=True)
        system.set_record(text.replace('"inode":0', f'"inode":{system.inode(GPU)}'))
    scenario(f"a record {name}", unreadable,
             lock(warn(UNREADABLE)) + blocks() + link_state(LOCKED_LINES),
             data(lock=dict(state="unreadable"), ports=LOCKED_PORTS))


def record_link(system):
    """state.json is a link to a good record: egpuctl doesn't follow it"""
    fakesys.laptop(system, locked=True)
    folder = os.path.join(system.run, "egpuctl")
    fakesys.write(os.path.join(folder, "real.json"), fakesys.record(inode=system.inode(GPU)))
    os.symlink("real.json", os.path.join(folder, "state.json"))


def record_folder(system):
    fakesys.laptop(system, locked=True)
    os.makedirs(os.path.join(system.run, "egpuctl", "state.json"))


for name, build in (("a link to a good record", record_link), ("a folder", record_folder)):
    scenario(f"a record that is {name}", build,
             lock(warn(UNREADABLE)) + blocks() + link_state(LOCKED_LINES),
             data(lock=dict(state="unreadable"), ports=LOCKED_PORTS))

print("== the clock record (since step 19): what the last clock command in this boot set")
LOW_TEXT = "Clocks locked low: memory 405 MHz, graphics 180 MHz"
NONE_TEXT = "Clocks back at the driver's defaults"
CLOCK_UNREADABLE = "The clock record /run/egpuctl/clocks.json can't be read"
CLOCK_GPU_CHANGED = "Those clocks no longer apply: the GPU went away or came back since"


def clock_data(state, **changes):
    """clock in the result line, for a record that fakesys.clock_record(**CHANGES) wrote"""
    members = dict(state=state, ok=True, code="done", text=LOW_TEXT, clocks="low", memory=405,
                   graphics=180, time=1795433115, uptime=1618, gpu=GPU)
    members.update(changes)
    return members


def with_clock_record(inode=0, **changes):
    """This laptop, locked by egpuctl, and a clock record: CHANGES go into it, INODE is added to
    the GPU's"""
    def build(system):
        locked_by_egpuctl(system)
        system.set_clock_record(fakesys.clock_record(inode=system.inode(GPU) + inode, **changes))
    return build


LOCKED_STATUS = (blocks(driver=True) + link_state(LOCKED_LINES)
                 + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}"))
LOCKED_DATA = dict(lock=lock_data("applies"), driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS)
CLOCK_FAILED = ("Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); both are back "
                "at the driver's defaults")
for name, build, lines, clock in (
        ("low applies", with_clock_record(),
         [info(f"In this boot: {LOW_TEXT} (1618 s after boot)")], clock_data("applies")),
        ("none applies",
         with_clock_record(clocks="none", memory=None, graphics=None, text=NONE_TEXT),
         [info(f"In this boot: {NONE_TEXT} (1618 s after boot)")],
         clock_data("applies", clocks="none", memory=None, graphics=None, text=NONE_TEXT)),
        ("the last clock command failed",
         with_clock_record(ok=False, code="clocks-not-set", text=CLOCK_FAILED),
         [warn(f"In this boot, the last clock command FAILED (1618 s after boot): "
               f"{CLOCK_FAILED}")],
         clock_data("failed", ok=False, code="clocks-not-set", text=CLOCK_FAILED)),
        ("the GPU came back since: a new sysfs inode", with_clock_record(inode=1),
         [info(f"In this boot: {LOW_TEXT} (1618 s after boot)"), warn(CLOCK_GPU_CHANGED)],
         clock_data("lost")),
        ("a member it doesn't know is passed over", with_clock_record(later=1),
         [info(f"In this boot: {LOW_TEXT} (1618 s after boot)")], clock_data("applies")),
        ("control codes in its text reach nobody",
         with_clock_record(ok=False, code="clocks-not-set", text="a\x1b[31mb\x7f\nc"),
         [warn("In this boot, the last clock command FAILED (1618 s after boot): a?[31mb?\nc")],
         clock_data("failed", ok=False, code="clocks-not-set", text="a?[31mb?\nc"))):
    scenario(f"clock record: {name}", build,
             lock(info(RECORDED), info(APPLIES), *lines) + LOCKED_STATUS,
             data(**LOCKED_DATA, clock=clock), calls=(*CHECKED, SMI))
CLOCK_GOOD = fakesys.clock_record()
for name, text in (
        ("not JSON", "not a record\n"),
        ("empty", ""),
        ("of interface 2", fakesys.clock_record(v=2)),
        ("without its GPU", fakesys.clock_record(gpu=None)),
        ("low without its clocks", fakesys.clock_record(memory=None, graphics=None)),
        ("low with one clock", fakesys.clock_record(graphics=None)),
        ("none with clocks", fakesys.clock_record(clocks="none")),
        ("p0, v4's", fakesys.clock_record(clocks="p0", memory=None, graphics=None)),
        ("a clock of 0 MHz", fakesys.clock_record(memory=0)),
        ("a clock of a string", fakesys.clock_record(graphics="180")),
        ("ok, but its code isn't done", fakesys.clock_record(code="busy")),
        ("failed, but its code is done", fakesys.clock_record(ok=False)),
        ("a member twice", '{"memory":405,' + CLOCK_GOOD[1:]),
        ("two lines", CLOCK_GOOD + CLOCK_GOOD)):
    def unreadable_clock(system, text=text):
        locked_by_egpuctl(system)
        system.set_clock_record(text.replace('"inode":0', f'"inode":{system.inode(GPU)}'))
    scenario(f"a clock record {name}", unreadable_clock,
             lock(info(RECORDED), info(APPLIES), warn(CLOCK_UNREADABLE)) + LOCKED_STATUS,
             data(**LOCKED_DATA, clock=dict(state="unreadable")), calls=(*CHECKED, SMI))


def clock_record_link(system):
    """clocks.json is a link to a good record: egpuctl doesn't follow it"""
    locked_by_egpuctl(system)
    folder = os.path.join(system.run, "egpuctl")
    fakesys.write(os.path.join(folder, "real.json"),
                  fakesys.clock_record(inode=system.inode(GPU)))
    os.symlink("real.json", os.path.join(folder, "clocks.json"))


scenario("a clock record that is a link to a good one", clock_record_link,
         lock(info(RECORDED), info(APPLIES), warn(CLOCK_UNREADABLE)) + LOCKED_STATUS,
         data(**LOCKED_DATA, clock=dict(state="unreadable")), calls=(*CHECKED, SMI))

print("== supergfxd, as v4's warn_conflicts() asks systemctl")


def services(enabled=(), active=(), installed=True):
    def build(system):
        fakesys.laptop(system)
        system.set_services(enabled=enabled, active=active)
        if not installed:
            system.add_program("systemctl", installed=False)
    return build


WARNED = lock(info(NO_RECORD), *map(warn, SUPERGFXD)) + blocks() + link_state()
scenario("supergfxd enabled", services(enabled=["supergfxd.service"]), WARNED,
         data(conflicts=["supergfxd"]), calls=(IS_ENABLED, *SHOW))
scenario("supergfxd running, not enabled", services(active=["supergfxd.service"]), WARNED,
         data(conflicts=["supergfxd"]))
scenario("another service enabled", services(enabled=["nvidia-powerd.service"]), READY, data())
scenario("no systemctl: as in v4, no warning", services(installed=False), READY, data(),
         calls=SHOW)

print("== the driver autoload blocks, as v4's cmdline_active() and modconf_active() look")


def cmdline(text):
    def build(system):
        fakesys.laptop(system)
        system.set_cmdline(text)
    return build


scenario("no boot blacklist", cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet"),
         lock(info(NO_RECORD)) + blocks(blacklist=False) + link_state(), data(blacklist=False))
scenario("the blacklist anywhere, as grep -F finds it", cmdline("rw xmodprobe.blacklist=nvidiax"),
         READY, data())


def block_file(text):
    def build(system):
        fakesys.laptop(system)
        system.set_block_file(text)
    return build


def block_link(system):
    """The block file is a link to v4's block, which v4's [[ -f ]] and modprobe follow"""
    fakesys.laptop(system)
    fakesys.write(os.path.join(system.modprobe_d, "real"), fakesys.V4_BLOCK)
    system.set_block_file(None)
    os.symlink("real", os.path.join(system.modprobe_d, fakesys.BLOCK_FILE))


def block_folder(system):
    fakesys.laptop(system)
    system.set_block_file(None)
    os.makedirs(os.path.join(system.modprobe_d, fakesys.BLOCK_FILE))


# The block file with only nvidia's line: a load of nvidia_modeset gets past it (since step 17)
MODESET = (warn(skipped("nvidia_modeset", "nvidia_modeset")), warn(FIX))
WINDOWS = (warn(unchecked("'modprobe --show-depends nvidia' printed 'install /bin/false? ', "
                          "which egpuctl can't judge")),)
NOT_CHECKED = (IS_ENABLED, IS_ACTIVE)
for name, build, active, checked, works, calls in (
        ("no block file", block_file(None), False, (), None, NOT_CHECKED),
        ("v4's block without its first line",
         block_file(fakesys.V4_BLOCK.replace("install nvidia /bin/false\n", "")), False, (), None,
         NOT_CHECKED),
        ("the line commented out", block_file("#install nvidia /bin/false\n"), False, (), None,
         NOT_CHECKED),
        ("the line indented", block_file(" install nvidia /bin/false\n"), False, (), None,
         NOT_CHECKED),
        ("the line alone, without a line break: modprobe gets past it for nvidia_modeset",
         block_file("install nvidia /bin/false"), True, MODESET, False, CHECKED[:4]),
        ("the line with more after it: the same",
         block_file("install nvidia /bin/false # mine\n"), True, MODESET, False, CHECKED[:4]),
        ("the line last, after Windows line breaks: install's line can't be judged",
         block_file("# mine\r\ninstall nvidia /bin/false\r\n"), True, WINDOWS, None, CHECKED[:3]),
        ("over 64 KiB: too long to read", block_file("#" * 70000 + "\n" + fakesys.V4_BLOCK),
         False, (), None, NOT_CHECKED),
        ("a link to v4's block", block_link, True, (info(WORKS),), True, CHECKED),
        ("a folder", block_folder, False, (), None, NOT_CHECKED)):
    scenario(name, build,
             lock(info(NO_RECORD)) + blocks(block=active, checked=checked) + link_state(),
             data(block=active, works=works), calls=calls)

print("== whether the block works, as modprobe --show-depends tells it (since step 17)")


def changed(*changes, driver=False):
    """This laptop, then CHANGES, each a function of the system"""
    def build(system):
        fakesys.laptop(system, driver=driver)
        for change in changes:
            change(system)
    return build


def driver_620(**which):
    return lambda system: system.set_driver_620(**which)


def softdep_file(system):
    system.set_softdep_file(fakesys.SOFTDEP)


def show_depends(script):
    return lambda system: system.set_show_depends(script)


NVIDIA_SKIPPED = (warn(skipped("nvidia", "nvidia")), warn(FIX))
for name, build, checked, works, calls in (
        ("the driver 620: nvidia-utils.conf's softdep and nvidia.ko's own make modprobe skip it",
         changed(driver_620()), NVIDIA_SKIPPED, False, CHECKED[:3]),
        ("nvidia-utils.conf's post softdep alone does it", changed(driver_620(module=False)),
         NVIDIA_SKIPPED, False, CHECKED[:3]),
        ("nvidia.ko's own alone does it", changed(driver_620(utils=False)), NVIDIA_SKIPPED,
         False, CHECKED[:3]),
        ("the driver 620 and the softdep file: it works", changed(driver_620(), softdep_file),
         (info(WORKS),), True, CHECKED),
        ("both of system --prepare's files, but a softdep in a file read first",
         changed(driver_620(), softdep_file,
                 lambda s: s.set_file("/etc/modprobe.d/00-mine.conf", "softdep nvidia pre: ctr\n")),
         (warn(skipped("nvidia", "nvidia")),
          warn("Both files of system --prepare are in place, so something else gets past the "
               "block: see what 'modprobe --show-depends nvidia' prints")), False, CHECKED[:3]),
        ("an install line for nvidia read first, which loads it: can't be judged",
         changed(lambda s: s.set_file("/etc/modprobe.d/00-load.conf",
                                      "install nvidia /sbin/modprobe --ignore-install nvidia\n")),
         (warn(unchecked("'modprobe --show-depends nvidia' printed 'install /sbin/modprobe "
                         "--ignore-install ...', which egpuctl can't judge")),), None, CHECKED[:3]),
        ("modprobe not installed",
         changed(lambda s: s.add_program("modprobe", installed=False)),
         (warn(unchecked("modprobe isn't installed")),), None, NOT_CHECKED),
        ("modprobe fails", changed(show_depends("echo oops >&2\nexit 1\n")),
         (warn(unchecked("'modprobe --show-depends nvidia' exited with 1")),), None, CHECKED[:3]),
        ("a signal ends it", changed(show_depends("kill -KILL $$\n")),
         (warn(unchecked("'modprobe --show-depends nvidia' didn't finish")),), None, CHECKED[:3]),
        ("it prints nothing", changed(show_depends("")),
         (warn(unchecked("'modprobe --show-depends nvidia' printed no install line")),), None,
         CHECKED[:3]),
        ("it prints a line kmod doesn't",
         changed(show_depends("echo 'modprobe: WARNING: \x1b[31mx'\necho 'install /bin/false '\n")),
         (warn(unchecked("'modprobe --show-depends nvidia' printed 'modprobe: WARNING: ?[31mx', "
                         "which egpuctl can't judge")),), None, CHECKED[:3]),
        ("it prints more than egpuctl reads, 64 KiB",
         changed(show_depends("head -c 70000 /dev/zero | tr '\\0' x\n")),
         (warn(unchecked("'modprobe --show-depends nvidia' printed more than egpuctl reads")),),
         None, CHECKED[:3]),
        ("its stderr isn't read", changed(show_depends("echo 'modprobe: WARNING: x' >&2\n"
                                                       "echo 'install /bin/false '\n")),
         (info(WORKS),), True, CHECKED)):
    scenario(name, build, lock(info(NO_RECORD)) + blocks(checked=checked) + link_state(),
             data(works=works), calls=calls)

scenario("the boot of Nov 28: the driver 620 loaded at boot, past the block",
         changed(driver_620(), driver=True),
         lock(info(NO_RECORD)) + blocks(driver=True, checked=NVIDIA_SKIPPED) + link_state()
         + [warn(NOT_LOCKED)], data(driver=True, works=False), calls=CHECKED[:3])

print("== nvidia-smi: what it prints, line by line, and its values for the JSON")
LOCKED_EVENTS = lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES)
WITH_SMI = (*CHECKED, SMI)
SMI_ERROR = "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver."
for name, script, lines, nvidia in (
        ("it fails", printing(SMI_ERROR + "\n") + "; exit 9", SMI_ERROR, None),
        ("two GPUs' lines", printing(f"{SMI_HEADER}\n{SMI_VALUES}\n{SMI_VALUES}\n"),
         f"{SMI_HEADER}\n{SMI_VALUES}\n{SMI_VALUES}", None),
        ("a value it can't read", printing(f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz, [N/A]\n"),
         f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz, [N/A]", dict(NUMBERS, power_draw="[N/A]")),
        ("stderr between its lines, in order",
         printing(SMI_HEADER + "\n") + "; " + printing("a warning\n") + " >&2; "
         + printing(SMI_VALUES + "\n"), f"{SMI_HEADER}\na warning\n{SMI_VALUES}", None),
        ("five values", printing(f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz\n"),
         f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz", None),
        ("nothing", "", "", None)):
    scenario(f"nvidia-smi: {name}", lambda s, script=script: locked_laptop(s, smi=script),
             LOCKED_EVENTS + smi_lines(lines),
             data(driver=True, ports=LOCKED_PORTS, nvidia=nvidia), calls=WITH_SMI)


def no_smi(system):
    locked_laptop(system)
    system.add_program("nvidia-smi", installed=False)


scenario("nvidia-smi not installed: as in v4, nothing", no_smi, LOCKED_EVENTS,
         data(driver=True, ports=LOCKED_PORTS))

print("== R2: nobody reads stdout; status still finishes, logs everything and exits with 0")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fakesys.laptop(system)
    _, _, want_journal = expected(READY, True, None, data())
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl, "status", "--json"], system.root,
                                         stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (0, b"", want_journal, list(CHECKED)):
        ok("status --json into a closed pipe: exit 0, the whole journal, systemctl called")
    else:
        fail("status --json into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
