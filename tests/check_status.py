"""Checks egpuctl status on fake systems, on the terminal and with --json.

It builds the reference in many states and runs status on each, on the terminal and with --json.
stdout, stderr, the journal and the programs called are compared byte for byte with the lines
status must show, made here from the texts in texts.py, and with --json the result line and its
data too. It is needed because status is what the user and the tray read to know whether the link
is locked and safe to use, so every state must show for what it is, and the JSON must give the
tray the same facts; and status must run nothing that could wake a GPU whose link isn't locked.
It runs as CTest's test status, in every build.

The states: not root and kernel lockdown (the preflight), the lock record in every state it can
be in, supergfxd, the driver autoload blocks, the driver loaded with and without the lock, a GPU
that doesn't answer, no box, and what nvidia-smi prints. Whether the block works, as modprobe
--show-depends tells it: the fake modprobe answers as kmod would (fakesystem/kmod.py), with the
NVIDIA driver 620's softdeps and the softdep file, or as a scenario says. The clock record in
every state it can be in, and the unlock's record. Last, R2: status finishes even when nobody
reads its output.

The scenarios go on side by side (testlib.py), as most of their time goes to starting programs.

Usage: check_status.py EGPUCTL

EGPUCTL is the egpuctl built. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import shlex
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import check, fail, finish, heading, ok, result, run, settle, side_by_side
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import EXP_AT, GPU, PORT, ROOT_PORT, SWITCH

# The egpuctl built, as CTest gives it.
egpuctl = sys.argv[1]

# The reference's PCI path, from the GPU up.
REFERENCE = [GPU, PORT, SWITCH, ROOT_PORT]

# The block file's path.
BLOCK = "/etc/modprobe.d/egpuctl-block.conf"

# Where the fakes have Link Status and Link Control 2.
LINK_STATUS, LINK_CONTROL_2 = EXP_AT + 0x12, EXP_AT + 0x30

# The first program status runs, which asks whether supergfxd is enabled.
IS_ENABLED = ("systemctl", ["is-enabled", "supergfxd.service"])

# The program that asks whether supergfxd is running, which status runs where it isn't enabled.
IS_ACTIVE = ("systemctl", ["is-active", "supergfxd.service"])

# The modules the block's check asks modprobe about, in its order.
MODULES = ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm")

# The block's check: modprobe --show-depends for each module.
SHOW = [("modprobe", ["--show-depends", module]) for module in MODULES]

# The programs status runs on the reference before nvidia-smi.
CHECKED = (IS_ENABLED, IS_ACTIVE, *SHOW)

# status's nvidia-smi query.
SMI = ("nvidia-smi", ["--query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,clocks.gr,clocks.mem,power.draw", "--format=csv"])

# The programs egpuctl runs when it fails, to get the journal onto the disk.
SYNC = [("journalctl", ["--sync"]), ("sync", [])]

# The header nvidia-smi prints for the query.
SMI_HEADER = "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]"

# The values the fake nvidia-smi prints for the query by default.
SMI_VALUES = "4, 4, P8, 210 MHz, 405 MHz, 9.87 W"

# Those values, as the result line's data gives them.
NUMBERS = dict(link_gen="4", link_width="4", pstate="P8", graphics_clock="210 MHz", memory_clock="405 MHz", power_draw="9.87 W")

# What status says when this boot has no lock record.
NO_RECORD = texts.RECORD_NONE

# The text of the record of a lock that succeeded, as fakesys.record() writes it.
DONE_TEXT = "Setup finished: Gen4 lock, clocks=none"

# What status says of that record.
RECORDED = texts.RECORD_DONE.format(text=DONE_TEXT, uptime=754)

# What status says when the lock still applies.
APPLIES = texts.RECORD_APPLIES

# What status says when the GPU changed since the lock.
GPU_CHANGED = texts.RECORD_GPU_CHANGED

# What status says of a lock record it can't read.
UNREADABLE = texts.RECORD_UNREADABLE.format(file="/run/egpuctl/state.json")

# The warning about supergfxd, line by line.
SUPERGFXD = [texts.HOST_SUPERGFXD_1, texts.HOST_SUPERGFXD_2, texts.HOST_SUPERGFXD_3]

# What status says when it doesn't run nvidia-smi because the link isn't locked.
NOT_LOCKED = texts.STATUS_SMI_SKIPPED.format(why=texts.STATUS_SMI_NOT_LOCKED)

# What status says when it doesn't run nvidia-smi because the GPU doesn't answer.
NOT_ANSWERING = texts.STATUS_SMI_SKIPPED.format(why=texts.STATUS_SMI_NOT_ANSWERING)

# The failure when no NVIDIA GPU is on the bus: (result code, message).
NO_GPU = ("no-gpu", texts.EGPU_NO_GPU)

# The text of the record of a run that failed.
FAILED_TEXT = "The GPU did not come back after retraining. The driver was NOT loaded. Reboot (box connected) before trying again."

# The softdep file's path, which system --prepare writes.
SOFTDEP_FILE = "/etc/modprobe.d/egpuctl-softdep.conf"

# What status says when the block works.
WORKS = texts.HOST_BLOCK_WORKS

# What status says to fix a block that doesn't work.
FIX = texts.HOST_BLOCK_FIX.format(block=BLOCK, softdep=SOFTDEP_FILE)


def skipped(asked, loaded):
    """Gives the warning when the block doesn't work: modprobe would load a module.

    It is needed for the block's check. It is used for every case where modprobe gets past the
    block.

    Args:
        asked: the module modprobe was asked about.
        loaded: the module it would load.

    Returns:
        The warning's text.
    """
    return texts.HOST_BLOCK_SKIPPED.format(module=asked, loaded=loaded)


# pcie.c's words for the port's Link Control 2 on the reference, before the lock.
PORT_TARGET = texts.PCIE_LNKCTL2.format(target=texts.PCIE_SPEED_GEN4, autonomous=texts.PCIE_AUTONOMOUS_ON)

# pcie.c's words for the GPU's, before the lock.
GPU_TARGET = texts.PCIE_LNKCTL2.format(target=texts.PCIE_SPEED_GEN5, autonomous=texts.PCIE_AUTONOMOUS_ON)

# pcie.c's words for either, after the lock.
LOCKED = texts.PCIE_LNKCTL2.format(target=texts.PCIE_SPEED_GEN4, autonomous=texts.PCIE_AUTONOMOUS_OFF)


def lnkctl2_changed(device, now):
    """Gives what status says when a device's Link Control 2 no longer holds the lock.

    It is needed for the lock record's check. It is used where the GPU's was reset or can't be read,
    and where the port's isn't locked.

    Args:
        device: the device's address.
        now: what its Link Control 2 holds now, in pcie.c's words.

    Returns:
        The warning's text.
    """
    return texts.RECORD_LNKCTL2_CHANGED.format(device=device, lnkctl2=now)


# ---- status's messages, as (kind, text), and what output.c makes of them

def step(title):
    """Gives a step's message, as expected() takes it.

    It is needed so that a list of messages reads as what status shows. It is used for every
    step a check expects.

    Args:
        title: the step's title.

    Returns:
        A tuple ("step", title).
    """
    return ("step", title)


def info(text):
    """Gives an info message, as expected() takes it.

    It is needed so that a list of messages reads as what status shows. It is used for every
    info a check expects.

    Args:
        text: the message's text.

    Returns:
        A tuple ("info", text).
    """
    return ("info", text)


def warn(text):
    """Gives a warning, as expected() takes it.

    It is needed so that a list of messages reads as what status shows. It is used for every
    warning a check expects.

    Args:
        text: the warning's text.

    Returns:
        A tuple ("warn", text).
    """
    return ("warn", text)


def lock(*lines):
    """Gives status's first step, Link lock, with its lines.

    It says what the lock record says of this boot's lock, and whether the lock still applies. It
    is needed by every run that gets past the preflight. It is used for each of them.

    Args:
        *lines: the step's lines, as info() and warn() give them.

    Returns:
        The messages.
    """
    return [step(texts.STATUS_STEP_LOCK), *lines]


def blocks(blacklist=True, block=True, driver=False, checked=(info(WORKS),)):
    """Gives the step "Driver autoload blocks", with its lines.

    Where the block file is in place, what the block's check says is among them. It is needed
    by every run that gets past the preflight. It is used for each of them.

    Args:
        blacklist: whether the boot blacklist is active.
        block: whether the block file is in place.
        driver: whether the driver is loaded.
        checked: what the block's check says, when the block file is in place.

    Returns:
        The messages.
    """
    return [
        step(texts.STATUS_STEP_BLOCKS),
        info(texts.STATUS_BLACKLIST_ACTIVE if blacklist else texts.STATUS_BLACKLIST_INACTIVE),
        info(texts.STATUS_BLOCK_IN_PLACE.format(file=BLOCK) if block else texts.STATUS_BLOCK_MISSING),
        *(checked if block else ()),
        info(texts.STATUS_DRIVER_LOADED if driver else texts.STATUS_DRIVER_NOT_LOADED),
    ]


def link_lines(port=PORT_TARGET, gpu=GPU_TARGET, now=texts.PCIE_LINK.format(speed=texts.PCIE_SPEED_GEN4, width=4), gpu_max=texts.PCIE_SPEED_GEN5, gpu_aspm=texts.PCIE_ASPM_OFF):
    """Gives link_show()'s lines for the reference, with the values given.

    It is needed so that each scenario says only the values that differ. It is used by
    link_state().

    Args:
        port: the port's Link Control 2, in pcie.c's words.
        gpu: the GPU's Link Control 2, in pcie.c's words.
        now: the link's speed and width now.
        gpu_max: the GPU's Max Link Speed.
        gpu_aspm: the GPU's ASPM, in pcie.c's words.

    Returns:
        The lines, as info() gives them.
    """
    return [
        info(texts.LINK_NOW.format(link=now, gpu_max=gpu_max, port_max=texts.PCIE_SPEED_GEN4)),
        info(texts.LINK_DEVICE.format(device=PORT, lnkctl2=port, aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE)),
        info(texts.LINK_DEVICE.format(device=GPU, lnkctl2=gpu, aspm=gpu_aspm, l1ss=texts.PCIE_L1SS_NONE)),
    ]


def link_state(lines=None, answers=True):
    """Gives the step "eGPU link state", up to nvidia-smi.

    It is needed by every run that finds the GPU. It is used for each of them.

    Args:
        lines: the lines of link_show(), as link_lines() gives them, or None for the reference's
            before the lock.
        answers: whether the GPU answers on the bus.

    Returns:
        The messages.
    """
    return [
        step(texts.STATUS_STEP_LINK),
        info(texts.EGPU_PATH.format(path=" ".join(REFERENCE))),
        *(lines or link_lines()),
        info(texts.STATUS_ANSWERS) if answers else warn(texts.STATUS_NOT_ANSWERING),
    ]


def smi_lines(output):
    """Gives nvidia-smi's output as status shows it: each line as an info.

    It is needed for the runs where status runs nvidia-smi. It is used for each of them.

    Args:
        output: what nvidia-smi printed, without its last line break.

    Returns:
        The messages.
    """
    return [info(line) for line in output.splitlines()]


# link_show()'s lines for the reference locked.
LOCKED_LINES = link_lines(port=LOCKED, gpu=LOCKED)

# What status shows on the reference ready to lock.
READY = lock(info(NO_RECORD)) + blocks() + link_state()

# ---- the result line's data

# The link in the result line's data, on the reference.
LINK = dict(speed=4, width=4, gpu_max_speed=5, port_max_speed=4)

# The port in the data, before the lock.
PORT_OPEN = dict(address=PORT, target_speed=4, autonomous=True, aspm=0, l1ss=None)

# The GPU in the data, before the lock.
GPU_OPEN = dict(address=GPU, target_speed=5, autonomous=True, aspm=0, l1ss=None)

# The port in the data, after the lock.
PORT_LOCKED = dict(PORT_OPEN, autonomous=False)

# The GPU in the data, after the lock.
GPU_LOCKED = dict(GPU_OPEN, target_speed=4, autonomous=False)

# The ports in the data, after the lock.
LOCKED_PORTS = (PORT_LOCKED, GPU_LOCKED)


def data(lock=None, conflicts=(), blacklist=True, block=True, works=True, driver=False, answers=True, link=LINK, ports=(PORT_OPEN, GPU_OPEN), nvidia=None, clock=None):
    """Gives the result line's data, by default for the reference ready to lock.

    It is needed so that each scenario says only the members that differ. It is used for every
    run that succeeds.

    Args:
        lock: the member lock, or None for no record.
        conflicts: the services that conflict, such as supergfxd.
        blacklist: whether the boot blacklist is active.
        block: whether the block file is in place.
        works: whether the block works, when it is in place, or None where its check can't tell.
        driver: whether the driver is loaded.
        answers: whether the GPU answers on the bus.
        link: the member link.
        ports: the port's and the GPU's members.
        nvidia: nvidia-smi's values, or None.
        clock: the member clock, or None for no record.

    Returns:
        The data, as a dict in egpuctl's order.
    """
    return dict(lock=lock or dict(state="none"), clock=clock or dict(state="none"), conflicts=list(conflicts), blocks=dict(boot_blacklist=blacklist, modprobe_block=block, modprobe_block_works=works if block else None), driver_loaded=driver, gpu=dict(address=GPU, answers=answers), path=REFERENCE, link=link, ports=list(ports), nvidia=nvidia)


def lock_data(state, **changes):
    """Gives the member lock of the result line, for a record that fakesys.record() wrote.

    It is needed for every run with a lock record. It is used for each of them.

    Args:
        state: what status makes of the record, such as applies or lost.
        **changes: the record's members that differ from fakesys.record()'s.

    Returns:
        The member, as a dict in egpuctl's order.
    """
    members = dict(state=state, ok=True, code="done", text=DONE_TEXT, gen=4, clocks="none", time=1795432251, uptime=754, gpu=GPU)
    members.update(changes)
    return members


def line(event, **members):
    """Gives a JSON line as egpuctl prints it, for any event but the result, which result() gives.

    It is needed so that the JSON a check expects is egpuctl's byte for byte. It is used by
    expected() for every message in JSON mode.

    Args:
        event: the event's name.
        **members: its members after "v" and "event", in order.

    Returns:
        The line, with its line break.
    """
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, data_):
    """Gives what egpuctl prints and logs for messages, as output.c does, then its result.

    It is needed so that a check gives the messages once, and gets the terminal's, the JSON's and
    the journal's from them. It is used by scenario() for every run, and by the check of R2.

    Args:
        events: the messages, as step(), info() and warn() give them.
        json_mode: whether egpuctl runs with --json.
        fails: the failure it ends with, a tuple (result code, message), or None.
        data_: the result line's data, when it succeeds.

    Returns:
        A tuple (stdout, as bytes; stderr, as bytes; the journal).
    """
    out, err, journal = [], [], []
    for kind, text in events:
        if kind == "step":
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n{texts.OUTPUT_BULLET}{text}\n")
            journal.append(f"egpuctl user.notice {texts.OUTPUT_BULLET}{text}")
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
    elif json_mode:
        out.append(result(True, "done", texts.STATUS_DONE.format(gpu=GPU), **data_).decode())
    return "".join(out).encode(), "".join(err).encode(), journal


def scenario(name, build, events, data_=None, fails=None, calls=CHECKED, args=(), prefix=()):
    """Runs status on a fake system, on the terminal and with --json, and checks what it did.

    The two runs go one after the other, side by side with the script's other scenarios. It is
    needed so that every state is checked alike, in both modes. It is used for every state.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        events: the messages status must show, as step(), info() and warn() give them.
        data_: the result line's data, as data() gives it, when it succeeds.
        fails: the failure it must end with, a tuple (result code, message), or None.
        calls: the programs it must call, before the journal's sync after a failure.
        args: its arguments after status, such as ("--gpu", GPU).
        prefix: a command to run egpuctl through.
    """
    def both():
        """Runs status in both modes on one fresh system, and checks each run.

        It is needed as the work of one thread. It is used once per scenario.
        """
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            build(system)
            for json_mode in (False, True):
                out, err, journal = expected(events, json_mode, fails, data_)
                command = [*prefix, egpuctl, "status", *args] + (["--json"] if json_mode else [])
                check(f"{name}{', --json' if json_mode else ''}", command, 1 if fails else 0, out, err, journal, root=system.root, calls=list(calls) + (SYNC if fails else []))
    side_by_side(name, both)


def printing(text):
    """Gives a bash command that prints a text exactly.

    It is needed for the fake nvidia-smi's answers, which must reach egpuctl byte for byte. It is
    used for every answer that prints something.

    Args:
        text: the text.

    Returns:
        The command.
    """
    return "printf '%s' " + shlex.quote(text)


# The fake nvidia-smi's default answer: the header and the reference's values.
SMI_PRINTS = printing(f"{SMI_HEADER}\n{SMI_VALUES}\n")


def locked_reference(system, driver=True, smi=SMI_PRINTS):
    """Builds the reference, locked, with the driver loaded and the fake nvidia-smi.

    It is needed for the states where status runs nvidia-smi, and for those where a single thing
    keeps it from that, such as a GPU that doesn't answer. It is used for each of them.

    Args:
        system: the FakeSystem to build on.
        driver: whether the driver is loaded.
        smi: the fake nvidia-smi's script.
    """
    fakesys.reference(system, driver=driver, locked=True)
    system.add_program("nvidia-smi", smi)


def with_record(locked=True, driver=False, inode=0, **changes):
    """Gives a builder of the reference with a lock record.

    It is needed for the lock record's states. It is used for each of them.

    Args:
        locked: whether the link is locked.
        driver: whether the driver is loaded.
        inode: what to add to the GPU's inode in the record, so that it no longer matches.
        **changes: the record's members that differ from fakesys.record()'s.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference with the lock record on a fake system.

        It is needed as the builder with_record() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system, driver=driver, locked=locked)
        system.set_record(fakesys.record(inode=system.inode(GPU) + inode, **changes))
    return build


# ---- the scenarios

heading("the preflight: root, then kernel lockdown")
scenario("not root", fakesys.reference, [], fails=("not-root", texts.PREFLIGHT_NOT_ROOT), calls=(), prefix=("/usr/bin/unshare", "--map-user=1000", "--map-group=1000"))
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
    scenario(f"lockdown {mode}", locked_down, [], calls=(), fails=("lockdown", texts.PREFLIGHT_LOCKDOWN))


def no_lockdown_file(system):
    """Builds the reference without the lockdown file, as on a kernel built without lockdown.

    It is needed to show that status goes on, as such a kernel has no lockdown to refuse register
    writes. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    os.remove(os.path.join(system.sys, "kernel", "security", "lockdown"))


scenario("no lockdown file: nothing stops it", no_lockdown_file, READY, data())

heading("the reference: ready to lock, locked without a record or by egpuctl, and the driver loaded without the lock")
scenario("ready to lock", fakesys.reference, READY, data())
scenario("--gpu the eGPU", fakesys.reference, READY, data(), args=("--gpu", GPU))
# The run locks taken, as another egpuctl would hold them, until the scenario has run.
held = []
scenario("while another egpuctl holds the run lock (H7): the same output, as status takes none", lambda system: (fakesys.reference(system), held.append(system.hold_run_lock())), READY, data())
# Only once its runs are over: closed earlier, a lock would no longer be held during them.
settle()
for holder in held:
    holder.close()
scenario("locked without a record, the driver loaded: nvidia-smi's numbers", locked_reference, lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES) + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}"), data(driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS), calls=(*CHECKED, SMI))


def locked_by_egpuctl(system):
    """Builds the reference locked by egpuctl, the driver loaded: its lock record applies.

    It is needed for the reference as link --lock leaves it, and for the clock record's states, each
    of which is on it. It is used for each of them.

    Args:
        system: the FakeSystem to build on.
    """
    locked_reference(system)
    system.set_record(fakesys.record(inode=system.inode(GPU)))


scenario("locked by egpuctl, the driver loaded: the record applies", locked_by_egpuctl, lock(info(RECORDED), info(APPLIES)) + blocks(driver=True) + link_state(LOCKED_LINES) + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}"), data(lock=lock_data("applies"), driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS), calls=(*CHECKED, SMI))
scenario("the driver loaded without the lock: no nvidia-smi", lambda s: fakesys.reference(s, driver=True), lock(info(NO_RECORD)) + blocks(driver=True) + link_state() + [warn(NOT_LOCKED)], data(driver=True))


def gpu_gone_silent(system):
    """Builds the reference, locked, whose GPU's configuration space reads as all ones.

    That is what a GPU gives once it has fallen off the bus. It is needed to show that status runs
    no nvidia-smi then. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    locked_reference(system)
    system.set_config(GPU, b"\xff" * fakesys.CONFIG_SIZE)


def port_link_down(system):
    """Builds the reference, locked, whose port above the GPU reports its link down.

    The port's Data Link Layer Link Active bit is clear. It is needed to show that status runs no
    nvidia-smi then. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    locked_reference(system)
    # Gen4 x4, slot clock.
    system.patch_config(PORT, LINK_STATUS, 2, 0x1044)


heading("a GPU that doesn't answer: no nvidia-smi")
scenario("the GPU reads as all ones", gpu_gone_silent, lock(info(NO_RECORD)) + blocks(driver=True) + link_state(link_lines(port=LOCKED, gpu=texts.PCIE_LNKCTL2_UNREADABLE, now=texts.PCIE_LINK_UNREADABLE, gpu_max=texts.PCIE_SPEED_UNKNOWN.format(value=0), gpu_aspm=texts.PCIE_ASPM_UNREADABLE), answers=False) + [warn(NOT_ANSWERING)], data(driver=True, answers=False, link=dict(speed=None, width=None, gpu_max_speed=None, port_max_speed=4), ports=(PORT_LOCKED, dict(address=GPU, target_speed=None, autonomous=None, aspm=None, l1ss=None))))
scenario("the port reports its link down", port_link_down, lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES, answers=False) + [warn(NOT_ANSWERING)], data(driver=True, answers=False, ports=LOCKED_PORTS))

heading("no box: the failure, after the lines of the driver autoload blocks")
scenario("no box", lambda s: fakesys.reference(s, box=False), lock(info(NO_RECORD)) + blocks(), fails=NO_GPU)
scenario("no box, --gpu", lambda s: fakesys.reference(s, box=False), lock(info(NO_RECORD)) + blocks(), fails=("gpu-not-found", texts.EGPU_NOT_FOUND.format(address=GPU)), args=("--gpu", GPU))
scenario("no box, the driver loaded", lambda s: fakesys.reference(s, box=False, driver=True), lock(info(NO_RECORD)) + blocks(driver=True), fails=NO_GPU)

heading("the lock record: what the last link command in this boot did, and whether its lock still applies")
scenario("it applies", with_record(), lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES), data(lock=lock_data("applies"), ports=LOCKED_PORTS))
scenario("a member it doesn't know is passed over", with_record(later=1), lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES), data(lock=lock_data("applies"), ports=LOCKED_PORTS))
scenario("the run failed", with_record(locked=False, ok=False, code="gpu-lost-after-retrain", text=FAILED_TEXT), lock(warn(texts.RECORD_FAILED.format(uptime=754, text=FAILED_TEXT))) + blocks() + link_state(), data(lock=lock_data("failed", ok=False, code="gpu-lost-after-retrain", text=FAILED_TEXT)))


def failed_early(system):
    """Builds the reference with the record of a run that stopped before it found the GPU.

    The record has no GPU and no lock. It is needed to show that status reads it as a failure
    all the same. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_record(fakesys.record(ok=False, code="no-gpu", text=NO_GPU[1], gpu=None, inode=None, port=None, port_lnkctl2=None, gpu_lnkctl2=None))


scenario("the run failed before it found the GPU", failed_early, lock(warn(texts.RECORD_FAILED.format(uptime=754, text=NO_GPU[1]))) + blocks() + link_state(), data(lock=lock_data("failed", ok=False, code="no-gpu", text=NO_GPU[1], gpu=None)))
scenario("control codes in its text are shown as '?'", with_record(locked=False, ok=False, code="lock-not-taken", text="a\x1b[31mb\tc\x7f\nd"), lock(warn(texts.RECORD_FAILED.format(uptime=754, text="a?[31mb?c?\nd"))) + blocks() + link_state(), data(lock=lock_data("failed", ok=False, code="lock-not-taken", text="a?[31mb?c?\nd")))
scenario("the GPU came back since: a new sysfs inode", with_record(inode=1), lock(info(RECORDED), warn(GPU_CHANGED)) + blocks() + link_state(LOCKED_LINES), data(lock=lock_data("lost"), ports=LOCKED_PORTS))


def gpu_gone(system):
    """Builds the reference without the box, but with a lock record of a GPU.

    It is needed to show that status says the lock is lost, then fails as it does where no box is
    connected. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system, box=False)
    system.set_record(fakesys.record(inode=4711))


scenario("the GPU has gone", gpu_gone, lock(info(RECORDED), warn(GPU_CHANGED)) + blocks(), fails=NO_GPU)


def gpu_reset(system, value=0x0005):
    """Builds the reference with a lock record, and the GPU's Link Control 2 back as it starts out.

    That is what a reset of the GPU leaves. It is needed to show that status says the lock is
    lost. It is used with the value after a reset, and with all ones.

    Args:
        system: the FakeSystem to build on.
        value: the GPU's Link Control 2.
    """
    with_record()(system)
    system.patch_config(GPU, LINK_CONTROL_2, 2, value)


scenario("the GPU's Link Control 2 was reset", gpu_reset, lock(info(RECORDED), warn(lnkctl2_changed(GPU, GPU_TARGET))) + blocks() + link_state(link_lines(port=LOCKED)), data(lock=lock_data("lost"), ports=(PORT_LOCKED, GPU_OPEN)))
scenario("the GPU's Link Control 2 reads as all ones", lambda s: gpu_reset(s, 0xffff), lock(info(RECORDED), warn(lnkctl2_changed(GPU, texts.PCIE_LNKCTL2_UNREADABLE))) + blocks() + link_state(link_lines(port=LOCKED, gpu=texts.PCIE_LNKCTL2_UNREADABLE)), data(lock=lock_data("lost"), ports=(PORT_LOCKED, dict(GPU_OPEN, target_speed=None, autonomous=None))))
scenario("neither end's Link Control 2 holds the lock: the port's is shown, as it is checked first", with_record(locked=False), lock(info(RECORDED), warn(lnkctl2_changed(PORT, PORT_TARGET))) + blocks() + link_state(), data(lock=lock_data("lost")))
scenario("a lock's record with its action", with_record(action="lock"), lock(info(RECORDED), info(APPLIES)) + blocks() + link_state(LOCKED_LINES), data(lock=lock_data("applies"), ports=LOCKED_PORTS))

heading("the unlock's record: the last link command unlocked the link")
# What status says of the unlock's record, as fakesys.unlock_record() writes it.
UNLOCKED = texts.RECORD_DONE.format(text=fakesys.UNLOCKED_TEXT, uptime=1903)


def unlock_data(**changes):
    """Gives the member lock of the result line, for a record that fakesys.unlock_record() wrote.

    It is needed for every run with an unlock's record. It is used for each of them.

    Args:
        **changes: the record's members that differ from fakesys.unlock_record()'s.

    Returns:
        The member, as a dict in egpuctl's order.
    """
    return lock_data("unlocked", text=fakesys.UNLOCKED_TEXT, gen=None, clocks=None, time=1795433400, uptime=1903, **changes)


def with_unlock_record(locked=False, driver=False, box=True, inode=0):
    """Gives a builder of the reference with an unlock's record.

    It is needed for the states of the unlock's record. It is used for each of them.

    Args:
        locked: whether the link is locked.
        driver: whether the driver is loaded.
        box: whether the box is connected.
        inode: what to add to the GPU's inode in the record, so that it no longer matches.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference with the unlock's record on a fake system.

        It is needed as the builder with_unlock_record() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system, locked=locked, driver=driver, box=box)
        system.set_record(fakesys.unlock_record(inode=(system.inode(GPU) if box else 4711) + inode))
    return build


scenario("unlocked: nothing to check, the link's lines show it", with_unlock_record(), lock(info(UNLOCKED)) + blocks() + link_state(), data(lock=unlock_data()))
scenario("unlocked, and the GPU came back since: still nothing to check", with_unlock_record(inode=1), lock(info(UNLOCKED)) + blocks() + link_state(), data(lock=unlock_data()))
scenario("unlocked, then locked without a record: Link Control 2 shows it", with_unlock_record(locked=True), lock(info(UNLOCKED)) + blocks() + link_state(LOCKED_LINES), data(lock=unlock_data(), ports=LOCKED_PORTS))
scenario("unlocked, then the driver loaded: no nvidia-smi", with_unlock_record(driver=True), lock(info(UNLOCKED)) + blocks(driver=True) + link_state() + [warn(NOT_LOCKED)], data(lock=unlock_data(), driver=True))
scenario("unlocked, and the GPU has gone", with_unlock_record(box=False), lock(info(UNLOCKED)) + blocks(), fails=NO_GPU)

heading("lock records egpuctl can't read")
# A good lock record, whose text some of the records below change.
GOOD = fakesys.record()
# Each record status can't read, with what is wrong with it.
for name, text in (
    ("that isn't JSON", "not a record\n"),
    ("that is empty", ""),
    ("of interface 2", fakesys.record(v=2)),
    ("without its text", fakesys.record(text=None)),
    ("of a success that wrote no lock", fakesys.record(port_lnkctl2=None, gpu_lnkctl2=None)),
    ("with a member twice", '{"gen":4,' + GOOD[1:]),
    ("with ok true, but a code that isn't done", fakesys.record(code="busy")),
    ("with GEN 5", fakesys.record(gen=5)),
    ("with CLOCKS low, which only clock sets", fakesys.record(clocks="low")),
    ("of two lines", GOOD + GOOD),
    ("with white space between its members", json.dumps(json.loads(GOOD)) + "\n"),
    ("longer than any egpuctl writes", GOOD[:-2] + "," + '"x":' + '"' + "x" * 17000 + '"}\n'),
    # An unlock writes its record only where it succeeds, and without GEN or CLOCKS.
    ("of an unlock that failed", fakesys.unlock_record(ok=False, code="write-failed")),
    ("of an unlock with GEN", fakesys.unlock_record(gen=4)),
    ("of an unlock with CLOCKS", fakesys.unlock_record(clocks="none")),
    ("of an unlock without Link Control 2", fakesys.unlock_record(port_lnkctl2=None, gpu_lnkctl2=None)),
    ("of an unlock without the GPU", fakesys.unlock_record(gpu=None, inode=None, port=None)),
    ("of a lock without GEN", fakesys.record(gen=None, action="lock")),
    ("with an action it doesn't know", fakesys.unlock_record(action="relock")),
    ("with action null", fakesys.unlock_record(action=None).replace('"ok"', '"action":null,"ok"')),
):
    def unreadable(system, text=text):
        """Builds the reference, locked, with a lock record status can't read.

        It is needed to show that any record status can't read gives the same warning, and
        nothing else changes. It is used for each record.

        Args:
            system: the FakeSystem to build on.
            text: the record, with "inode":0 where the GPU's inode goes.
        """
        fakesys.reference(system, locked=True)
        system.set_record(text.replace('"inode":0', f'"inode":{system.inode(GPU)}'))
    scenario(f"a record {name}", unreadable, lock(warn(UNREADABLE)) + blocks() + link_state(LOCKED_LINES), data(lock=dict(state="unreadable"), ports=LOCKED_PORTS))


def record_link(system):
    """Builds the reference, locked, whose lock record is a link to a good record.

    egpuctl doesn't follow it, as it writes its record as a file, never as a link. It is needed to
    show that status treats it as a record it can't read. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system, locked=True)
    folder = os.path.join(system.run, "egpuctl")
    fakesys.write(os.path.join(folder, "real.json"), fakesys.record(inode=system.inode(GPU)))
    os.symlink("real.json", os.path.join(folder, "state.json"))


def record_folder(system):
    """Builds the reference, locked, with a folder where the lock record goes.

    It is needed to show that status treats it as a record it can't read. It is used for one
    scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system, locked=True)
    os.makedirs(os.path.join(system.run, "egpuctl", "state.json"))


for name, build in (("a link to a good record", record_link), ("a folder", record_folder)):
    scenario(f"a record that is {name}", build, lock(warn(UNREADABLE)) + blocks() + link_state(LOCKED_LINES), data(lock=dict(state="unreadable"), ports=LOCKED_PORTS))

heading("the clock record: what the last clock command in this boot set")
# The text of the record of clock --lock low that succeeded.
LOW_TEXT = "Clocks locked low: memory 405 MHz, graphics 180 MHz"

# The text of the record of clock --unlock that succeeded.
NONE_TEXT = "Clocks back at the driver's defaults"

# What status says of a clock record it can't read.
CLOCK_UNREADABLE = texts.CLOCK_RECORD_UNREADABLE.format(file="/run/egpuctl/clocks.json")

# What status says when the GPU changed since the clock command.
CLOCK_GPU_CHANGED = texts.CLOCK_RECORD_GPU_CHANGED


def clock_data(state, **changes):
    """Gives the member clock of the result line, for a record that fakesys.clock_record() wrote.

    It is needed for every run with a clock record. It is used for each of them.

    Args:
        state: what status makes of the record, such as applies or lost.
        **changes: the record's members that differ from fakesys.clock_record()'s.

    Returns:
        The member, as a dict in egpuctl's order.
    """
    members = dict(state=state, ok=True, code="done", text=LOW_TEXT, clocks="low", memory=405, graphics=180, time=1795433115, uptime=1618, gpu=GPU)
    members.update(changes)
    return members


def with_clock_record(inode=0, **changes):
    """Gives a builder of the reference, locked by egpuctl, with a clock record.

    It is needed for the clock record's states. It is used for each of them.

    Args:
        inode: what to add to the GPU's inode in the record, so that it no longer matches.
        **changes: the record's members that differ from fakesys.clock_record()'s.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference, locked by egpuctl, with the clock record on a fake system.

        It is needed as the builder with_clock_record() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        locked_by_egpuctl(system)
        system.set_clock_record(fakesys.clock_record(inode=system.inode(GPU) + inode, **changes))
    return build


# What status shows after its first step, on the reference locked by egpuctl.
LOCKED_STATUS = blocks(driver=True) + link_state(LOCKED_LINES) + smi_lines(f"{SMI_HEADER}\n{SMI_VALUES}")

# What data() takes for the reference locked by egpuctl, except its clock.
LOCKED_DATA = dict(lock=lock_data("applies"), driver=True, ports=LOCKED_PORTS, nvidia=NUMBERS)

# The text of the record of clock --lock low that failed.
CLOCK_FAILED = "Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); both are back at the driver's defaults"
# Each clock record status can read: its builder, what status says of it, and its member clock.
for name, build, lines, clock in (
    ("low applies", with_clock_record(), [info(texts.RECORD_DONE.format(text=LOW_TEXT, uptime=1618))], clock_data("applies")),
    ("none applies", with_clock_record(clocks="none", memory=None, graphics=None, text=NONE_TEXT), [info(texts.RECORD_DONE.format(text=NONE_TEXT, uptime=1618))], clock_data("applies", clocks="none", memory=None, graphics=None, text=NONE_TEXT)),
    ("the last clock command failed", with_clock_record(ok=False, code="clocks-not-set", text=CLOCK_FAILED), [warn(texts.CLOCK_RECORD_FAILED.format(uptime=1618, text=CLOCK_FAILED))], clock_data("failed", ok=False, code="clocks-not-set", text=CLOCK_FAILED)),
    ("the GPU came back since: a new sysfs inode", with_clock_record(inode=1), [info(texts.RECORD_DONE.format(text=LOW_TEXT, uptime=1618)), warn(CLOCK_GPU_CHANGED)], clock_data("lost")),
    ("a member it doesn't know is passed over", with_clock_record(later=1), [info(texts.RECORD_DONE.format(text=LOW_TEXT, uptime=1618))], clock_data("applies")),
    ("control codes in its text are shown as '?'", with_clock_record(ok=False, code="clocks-not-set", text="a\x1b[31mb\x7f\nc"), [warn(texts.CLOCK_RECORD_FAILED.format(uptime=1618, text="a?[31mb?\nc"))], clock_data("failed", ok=False, code="clocks-not-set", text="a?[31mb?\nc")),
):
    scenario(f"clock record: {name}", build, lock(info(RECORDED), info(APPLIES), *lines) + LOCKED_STATUS, data(**LOCKED_DATA, clock=clock), calls=(*CHECKED, SMI))
# A good clock record, whose text some of the records below change.
CLOCK_GOOD = fakesys.clock_record()
# Each clock record status can't read, with what is wrong with it.
for name, text in (
    ("that isn't JSON", "not a record\n"),
    ("that is empty", ""),
    ("of interface 2", fakesys.clock_record(v=2)),
    ("without its GPU", fakesys.clock_record(gpu=None)),
    ("of low without its clocks", fakesys.clock_record(memory=None, graphics=None)),
    ("of low with one clock", fakesys.clock_record(graphics=None)),
    ("of none with clocks", fakesys.clock_record(clocks="none")),
    ("with CLOCKS it doesn't know", fakesys.clock_record(clocks="fast", memory=None, graphics=None)),
    ("with a clock of 0 MHz", fakesys.clock_record(memory=0)),
    ("with a clock that is a string", fakesys.clock_record(graphics="180")),
    ("with ok true, but a code that isn't done", fakesys.clock_record(code="busy")),
    ("with ok false, but the code done", fakesys.clock_record(ok=False)),
    ("with a member twice", '{"memory":405,' + CLOCK_GOOD[1:]),
    ("of two lines", CLOCK_GOOD + CLOCK_GOOD),
):
    def unreadable_clock(system, text=text):
        """Builds the reference, locked by egpuctl, with a clock record status can't read.

        It is needed to show that any clock record status can't read gives the same warning,
        and nothing else changes. It is used for each record.

        Args:
            system: the FakeSystem to build on.
            text: the record, with "inode":0 where the GPU's inode goes.
        """
        locked_by_egpuctl(system)
        system.set_clock_record(text.replace('"inode":0', f'"inode":{system.inode(GPU)}'))
    scenario(f"a clock record {name}", unreadable_clock, lock(info(RECORDED), info(APPLIES), warn(CLOCK_UNREADABLE)) + LOCKED_STATUS, data(**LOCKED_DATA, clock=dict(state="unreadable")), calls=(*CHECKED, SMI))


def clock_record_link(system):
    """Builds the reference, locked by egpuctl, whose clock record is a link to a good record.

    egpuctl doesn't follow it. It is needed to show that status treats it as a record it can't
    read. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    locked_by_egpuctl(system)
    folder = os.path.join(system.run, "egpuctl")
    fakesys.write(os.path.join(folder, "real.json"), fakesys.clock_record(inode=system.inode(GPU)))
    os.symlink("real.json", os.path.join(folder, "clocks.json"))


scenario("a clock record that is a link to a good one", clock_record_link, lock(info(RECORDED), info(APPLIES), warn(CLOCK_UNREADABLE)) + LOCKED_STATUS, data(**LOCKED_DATA, clock=dict(state="unreadable")), calls=(*CHECKED, SMI))

heading("supergfxd, as systemctl reports it: enabled, or running")


def services(enabled=(), active=(), installed=True):
    """Gives a builder of the reference with services enabled or running, as systemctl tells them.

    It is needed for the warning about supergfxd. It is used for each state of the services.

    Args:
        enabled: the services enabled.
        active: the services running.
        installed: whether systemctl is installed.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference with the services on a fake system.

        It is needed as the builder services() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.set_services(enabled=enabled, active=active)
        if not installed:
            system.add_program("systemctl", installed=False)
    return build


# What status shows on the reference ready to lock, with the warning about supergfxd.
WARNED = lock(info(NO_RECORD), *map(warn, SUPERGFXD)) + blocks() + link_state()
scenario("supergfxd enabled", services(enabled=["supergfxd.service"]), WARNED, data(conflicts=["supergfxd"]), calls=(IS_ENABLED, *SHOW))
scenario("supergfxd running, not enabled", services(active=["supergfxd.service"]), WARNED, data(conflicts=["supergfxd"]))
scenario("another service enabled", services(enabled=["nvidia-powerd.service"]), READY, data())
scenario("no systemctl: no systemd to run supergfxd, no warning", services(installed=False), READY, data(), calls=SHOW)

heading("the driver autoload blocks: the boot blacklist on the command line, and the block file")


def cmdline(text):
    """Gives a builder of the reference with a kernel command line.

    It is needed for the boot blacklist's check. It is used for each command line.

    Args:
        text: the command line.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference with the command line on a fake system.

        It is needed as the builder cmdline() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.set_cmdline(text)
    return build


scenario("no boot blacklist", cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet"), lock(info(NO_RECORD)) + blocks(blacklist=False) + link_state(), data(blacklist=False))
scenario("the blacklist anywhere, as grep -F finds it", cmdline("rw xmodprobe.blacklist=nvidiax"), READY, data())


def block_file(text):
    """Gives a builder of the reference with a block file.

    It is needed for the block file's check. It is used for each form of the file.

    Args:
        text: the file's text, or None for no file.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference with the block file on a fake system.

        It is needed as the builder block_file() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system)
        system.set_block_file(text)
    return build


def block_link(system):
    """Builds the reference whose block file is a link to the block's text.

    modprobe follows the link. It is needed to show that status does too. It is used for one
    scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    fakesys.write(os.path.join(system.modprobe_d, "real"), fakesys.BLOCK_TEXT)
    system.set_block_file(None)
    os.symlink("real", os.path.join(system.modprobe_d, fakesys.BLOCK_FILE))


def block_folder(system):
    """Builds the reference with a folder where the block file goes.

    It is needed to show that status counts it as no block file. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.set_block_file(None)
    os.makedirs(os.path.join(system.modprobe_d, fakesys.BLOCK_FILE))


# What the block's check says of the block file with only nvidia's line: nvidia_modeset, which has
# no install line then, counts as loaded.
MODESET = (warn(skipped("nvidia_modeset", "nvidia_modeset")), warn(FIX))

# What it says of a block file with Windows line breaks.
WINDOWS = (warn(texts.HOST_UNCHECKED_LINE.format(module="nvidia", line="install /bin/false? ")),)

# The programs status runs where it doesn't ask modprobe about the block: the block file doesn't
# have its line, or modprobe isn't installed.
NOT_CHECKED = (IS_ENABLED, IS_ACTIVE)
# Each form of the block file: its builder, whether status counts it as in place, what the check
# says, whether the block works, and the programs status runs.
for name, build, active, checked, works, calls in (
    ("no block file", block_file(None), False, (), None, NOT_CHECKED),
    ("the block without nvidia's line", block_file(fakesys.BLOCK_TEXT.replace("install nvidia /bin/false\n", "")), False, (), None, NOT_CHECKED),
    ("nvidia's line commented out", block_file("#install nvidia /bin/false\n"), False, (), None, NOT_CHECKED),
    ("nvidia's line indented", block_file(" install nvidia /bin/false\n"), False, (), None, NOT_CHECKED),
    ("nvidia's line alone, without a line break: nvidia_modeset, which has none, counts as loaded", block_file("install nvidia /bin/false"), True, MODESET, False, CHECKED[:4]),
    ("nvidia's line alone, with more after it: the same", block_file("install nvidia /bin/false # mine\n"), True, MODESET, False, CHECKED[:4]),
    ("a file with Windows line breaks: modprobe's install line can't be judged", block_file("# mine\r\ninstall nvidia /bin/false\r\n"), True, WINDOWS, None, CHECKED[:3]),
    ("over 64 KiB: too long to read", block_file("#" * 70000 + "\n" + fakesys.BLOCK_TEXT), False, (), None, NOT_CHECKED),
    ("a link to the block's text", block_link, True, (info(WORKS),), True, CHECKED),
    ("a folder in the file's place", block_folder, False, (), None, NOT_CHECKED),
):
    scenario(name, build, lock(info(NO_RECORD)) + blocks(block=active, checked=checked) + link_state(), data(block=active, works=works), calls=calls)

heading("whether the block works, as modprobe --show-depends shows it")


def changed(*changes, driver=False):
    """Gives a builder of the reference, then changes to it.

    It is needed for the states of the block's check, each a few changes to the reference at most.
    It is used for each of them.

    Args:
        *changes: functions that change the system, in order.
        driver: whether the driver is loaded.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Builds the reference, then makes the changes, on a fake system.

        It is needed as the builder changed() gives. It is used once per scenario.

        Args:
            system: the FakeSystem to build on.
        """
        fakesys.reference(system, driver=driver)
        for change in changes:
            change(system)
    return build


def driver_620(**which):
    """Gives a change that adds the driver 620's softdeps, which make modprobe skip the block.

    It is needed for the states with either softdep or both, such as the boot of Nov 28, when the
    driver loaded past the block. It is used with changed().

    Args:
        **which: which softdeps, as FakeSystem.set_driver_620() takes them.

    Returns:
        A function that makes the change on the FakeSystem it is given.
    """
    return lambda system: system.set_driver_620(**which)


def softdep_file(system):
    """Writes egpuctl's softdep file, as system --prepare does.

    It is needed to show that the block works with it. It is used with changed().

    Args:
        system: the FakeSystem.
    """
    system.set_softdep_file(fakesys.SOFTDEP)


def show_depends(script):
    """Gives a change that has the fake modprobe answer --show-depends with a script.

    It is needed for answers the block's check can't judge, and for a warning on stderr, which it
    doesn't read. It is used with changed().

    Args:
        script: bash code.

    Returns:
        A function that makes the change on the FakeSystem it is given.
    """
    return lambda system: system.set_show_depends(script)


# What the block's check says when modprobe would load nvidia.
NVIDIA_SKIPPED = (warn(skipped("nvidia", "nvidia")), warn(FIX))
# Each state of modprobe: its builder, what the check says, whether the block works, and the
# programs status runs.
for name, build, checked, works, calls in (
    ("the driver 620: nvidia-utils.conf's softdep and nvidia.ko's own make modprobe skip it", changed(driver_620()), NVIDIA_SKIPPED, False, CHECKED[:3]),
    ("nvidia-utils.conf's post softdep alone makes modprobe skip it", changed(driver_620(module=False)), NVIDIA_SKIPPED, False, CHECKED[:3]),
    ("nvidia.ko's own softdep alone makes modprobe skip it", changed(driver_620(utils=False)), NVIDIA_SKIPPED, False, CHECKED[:3]),
    ("the driver 620 and the softdep file: it works", changed(driver_620(), softdep_file), (info(WORKS),), True, CHECKED),
    ("both of system --prepare's files, but a softdep in a file read first", changed(driver_620(), softdep_file, lambda s: s.set_file("/etc/modprobe.d/00-mine.conf", "softdep nvidia pre: ctr\n")), (warn(skipped("nvidia", "nvidia")), warn(texts.HOST_BLOCK_FIX_OTHER.format(module="nvidia"))), False, CHECKED[:3]),
    ("an install line for nvidia read first, which loads it: can't be judged", changed(lambda s: s.set_file("/etc/modprobe.d/00-load.conf", "install nvidia /sbin/modprobe --ignore-install nvidia\n")), (warn(texts.HOST_UNCHECKED_LINE.format(module="nvidia", line="install /sbin/modprobe --ignore-install ...")),), None, CHECKED[:3]),
    ("modprobe not installed", changed(lambda s: s.add_program("modprobe", installed=False)), (warn(texts.HOST_UNCHECKED_NO_MODPROBE),), None, NOT_CHECKED),
    ("modprobe fails", changed(show_depends("echo oops >&2\nexit 1\n")), (warn(texts.HOST_UNCHECKED_EXIT.format(module="nvidia", code=1)),), None, CHECKED[:3]),
    ("a signal ends modprobe", changed(show_depends("kill -KILL $$\n")), (warn(texts.HOST_UNCHECKED_ENDED.format(module="nvidia")),), None, CHECKED[:3]),
    ("modprobe prints nothing", changed(show_depends("")), (warn(texts.HOST_UNCHECKED_NO_INSTALL.format(module="nvidia")),), None, CHECKED[:3]),
    ("modprobe prints a line kmod doesn't", changed(show_depends("echo 'modprobe: WARNING: \x1b[31mx'\necho 'install /bin/false '\n")), (warn(texts.HOST_UNCHECKED_LINE.format(module="nvidia", line="modprobe: WARNING: ?[31mx")),), None, CHECKED[:3]),
    ("modprobe prints more than egpuctl reads, 64 KiB", changed(show_depends("head -c 70000 /dev/zero | tr '\\0' x\n")), (warn(texts.HOST_UNCHECKED_CUT.format(module="nvidia")),), None, CHECKED[:3]),
    ("modprobe's stderr isn't read", changed(show_depends("echo 'modprobe: WARNING: x' >&2\necho 'install /bin/false '\n")), (info(WORKS),), True, CHECKED),
):
    scenario(name, build, lock(info(NO_RECORD)) + blocks(checked=checked) + link_state(), data(works=works), calls=calls)

scenario("the boot of Nov 28: the driver 620 loaded at boot, past the block", changed(driver_620(), driver=True), lock(info(NO_RECORD)) + blocks(driver=True, checked=NVIDIA_SKIPPED) + link_state() + [warn(NOT_LOCKED)], data(driver=True, works=False), calls=CHECKED[:3])

heading("nvidia-smi: what it prints, line by line, and its values for the JSON")
# What status shows on the reference locked without a record, the driver loaded, before nvidia-smi's
# lines.
LOCKED_EVENTS = lock(info(NO_RECORD)) + blocks(driver=True) + link_state(LOCKED_LINES)

# The programs status runs there.
WITH_SMI = (*CHECKED, SMI)

# What nvidia-smi prints when it can't reach the driver.
SMI_ERROR = "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver."
# Each answer of nvidia-smi: its script, the lines status shows, and the values in the data.
for name, script, lines, nvidia in (
    ("it fails", printing(SMI_ERROR + "\n") + "; exit 9", SMI_ERROR, None),
    ("two GPUs' lines", printing(f"{SMI_HEADER}\n{SMI_VALUES}\n{SMI_VALUES}\n"), f"{SMI_HEADER}\n{SMI_VALUES}\n{SMI_VALUES}", None),
    ("a value it can't read", printing(f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz, [N/A]\n"), f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz, [N/A]", dict(NUMBERS, power_draw="[N/A]")),
    ("stderr between its lines, in order", printing(SMI_HEADER + "\n") + "; " + printing("a warning\n") + " >&2; " + printing(SMI_VALUES + "\n"), f"{SMI_HEADER}\na warning\n{SMI_VALUES}", None),
    ("five values", printing(f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz\n"), f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz", None),
    ("nothing", "", "", None),
):
    scenario(f"nvidia-smi: {name}", lambda s, script=script: locked_reference(s, smi=script), LOCKED_EVENTS + smi_lines(lines), data(driver=True, ports=LOCKED_PORTS, nvidia=nvidia), calls=WITH_SMI)


def no_smi(system):
    """Builds the reference, locked, the driver loaded, without nvidia-smi.

    It is needed to show that status then leaves out nvidia-smi's lines and says nothing of it,
    as nothing is wrong with the lock. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    locked_reference(system)
    system.add_program("nvidia-smi", installed=False)


scenario("nvidia-smi not installed: nothing said", no_smi, LOCKED_EVENTS, data(driver=True, ports=LOCKED_PORTS))

heading("R2: nobody reads stdout; status still finishes, logs everything and exits with 0")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fakesys.reference(system)
    _, _, want_journal = expected(READY, True, None, data())
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl, "status", "--json"], system.root, stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (0, b"", want_journal, list(CHECKED)):
        ok("status --json into a closed pipe: exit 0, the whole journal, systemctl and modprobe called")
    else:
        fail("status --json into a closed pipe", f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
