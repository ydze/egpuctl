"""Checks reading and writing PCI registers through pcie.c and libpci, on fake systems.

Each fake device has a config file, its configuration space (fakesys.py). pcie_driver reads every
register egpuctl uses from it, through libpci and the real /sys paths, and puts them into pcie.c's
words; this checks both, line by line, then masked writes, as setpci makes them. It is needed
because every decision egpuctl makes about the link rests on these registers, and every change it
makes to them is one of these writes, made as root on the user's hardware (H2, H3). It runs as
CTest's test registers, in every build.

On the reference the words, put into egpuctl's lines, must give what the user's computer logged on
Nov 22, in texts.py's words. Then come the words the reference doesn't give, and configuration
spaces that are short, missing or all ones, or whose capabilities loop or point where no capability
can be. libpci must print nothing, log nothing, run no program and keep no file open.

Then writes, as setpci's masked writes: each config file afterwards is compared byte for byte
with what the writes must leave in it. Only the bits in a write's mask change, at its register's
width (H2); a register that can't be read isn't written (H3); a register egpuctl never writes is
refused; and a config file on a read-only mount can be read, but not written, which shows that a
read never opens it for writing.

Usage: check_registers.py PCIE_DRIVER

PCIE_DRIVER is the test program built from tests/unit/pcie_driver.c. It prints one line per
check, then a last line that sums up. Exits with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import fail, finish, ok, run
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AER_AT, BRIDGE, CAP_EXP, CAPABILITY_LIST, EXP_AT, EXT_CAP_L1PM, GPU, GPU_AUDIO, INTEL, NVIDIA, PM_AT, PORT, ROOT_PORT, SWITCH, TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_LEGACY_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, VGA, Pcie

# The test program pcie_driver, as CTest gives it.
driver = sys.argv[1]

# The registers pcie_driver reads, in its order, by setpci's names.
REGISTERS = (
    "VENDOR_ID.w",
    "CAP_EXP+02.w",
    "CAP_EXP+0c.l",
    "CAP_EXP+10.w",
    "CAP_EXP+12.w",
    "CAP_EXP+30.w",
    "ECAP_L1PM+08.l",
)

# The words pcie_driver puts them into, in its order.
WORDS = ("type", "max", "current", "link", "lnkctl2", "aspm", "l1ss")

# pcie.c's words for each speed, by generation.
SPEEDS = {
    1: texts.PCIE_SPEED_GEN1,
    2: texts.PCIE_SPEED_GEN2,
    3: texts.PCIE_SPEED_GEN3,
    4: texts.PCIE_SPEED_GEN4,
    5: texts.PCIE_SPEED_GEN5,
}


def speed(gen):
    """Gives a speed in pcie.c's words.

    It is needed so that a check gives a speed as its number, as the registers hold it. It is used
    for every speed a check expects.

    Args:
        gen: the speed's number, 1 to 5 for Gen1 to Gen5, or another for one pcie.c doesn't name.

    Returns:
        The words.
    """
    return SPEEDS.get(gen, texts.PCIE_SPEED_UNKNOWN.format(value=gen))


def link(gen, width):
    """Gives a link's speed and width in pcie.c's words, as Link Status holds them.

    It is needed so that a check gives a link as its numbers. It is used for every link a check
    expects.

    Args:
        gen: the speed's number.
        width: the width.

    Returns:
        The words.
    """
    return texts.PCIE_LINK.format(speed=speed(gen), width=width)


def lnkctl2(gen, autonomous=True):
    """Gives Link Control 2 in pcie.c's words: its target speed, and autonomous speed changes.

    It is needed so that a check gives Link Control 2 as what it holds. It is used for every
    Link Control 2 a check expects.

    Args:
        gen: the target speed's number.
        autonomous: whether autonomous speed changes are allowed, as the lock disallows them.

    Returns:
        The words.
    """
    return texts.PCIE_LNKCTL2.format(target=speed(gen), autonomous=texts.PCIE_AUTONOMOUS_ON if autonomous else texts.PCIE_AUTONOMOUS_OFF)


# The words for a device whose registers can't be read, or that has no PCI Express capability
# ("type" is pcie_driver's own).
NO_WORDS = dict(type="unreadable", max=speed(0), current=speed(0), link=texts.PCIE_LINK_UNREADABLE, lnkctl2=texts.PCIE_LNKCTL2_UNREADABLE, aspm=texts.PCIE_ASPM_UNREADABLE, l1ss=texts.PCIE_L1SS_NONE)

# What pcie_driver prints for every register of a device it can't read.
UNREADABLE = {name: "unreadable" for name in REGISTERS}


def values(vendor, pcie):
    """Gives what egpuctl must read in a fake device: its Vendor ID and the registers of its layout.

    A register the layout leaves out is absent. It is needed so that a check says what a device
    holds as the Pcie it was built with, and the values follow from it. It is used for every
    device whose registers can be read.

    Args:
        vendor: the device's Vendor ID.
        pcie: its PCI Express registers, as fakesys.Pcie.

    Returns:
        The values, by register name.
    """
    found = {"VENDOR_ID.w": vendor}
    for name, (_, _, _, value) in pcie.registers().items():
        if name in REGISTERS:
            found[name] = value
    return found


def shown(name, value):
    """Gives a register as pcie_driver prints it: its value as setpci does, or why there is none.

    It is needed so that a check can give a value as a number. It is used for every register a
    check expects.

    Args:
        name: the register's name, whose suffix gives its width.
        value: its value, or a word such as "absent" or "unreadable".

    Returns:
        The value in hex digits, four for a word and eight for a long, or the word.
    """
    if isinstance(value, str):
        return value
    return f"{value:0{8 if name.endswith('.l') else 4}x}"


def read_only(*addresses):
    """Gives a command prefix that mounts the config files of devices read-only, then runs the rest.

    The mounts are made inside the test's namespace. It is needed to show that a read never
    opens a config file for writing, and that a write to one that can't be written fails
    cleanly. It is used for the read-only checks at the end.

    Args:
        *addresses: the devices' addresses.

    Returns:
        The prefix, a tuple of the command and its arguments.
    """
    configs = " ".join(f"/sys/bus/pci/devices/{address}/config" for address in addresses)
    return ("/usr/bin/bash", "-c", f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"', "read-only")


def scenario(name, build, devices, prefix=()):
    """Builds a fake system, has pcie_driver read some of its devices, and checks every line.

    pcie_driver must print exactly each device's registers and words, then "files +0", with
    nothing on stderr and nothing in the journal. It is needed so that every device is checked
    alike. It is used for each fake system.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        devices: tuples (address, register values as values() gives them, pcie.c's words).
        prefix: a command to run pcie_driver through, as read_only() gives it.

    Returns:
        The words pcie_driver printed, by (address, word).
    """
    want = []
    for address, regs, words in devices:
        want += [f"{address} {r} {shown(r, regs.get(r, 'absent'))}" for r in REGISTERS]
        want += [f"{address} {w} {words[w]}" for w in WORDS]
    want.append("files +0")
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        rc, out, err, journal, calls = run([*prefix, driver] + [address for address, _, _ in devices], system.root)
    lines = out.decode("ascii", "replace").splitlines()
    wrong = [f"got {g!r}, want {w!r}" for g, w in zip(lines + [None] * len(want), want) if g != w]
    if len(lines) > len(want):
        wrong.append(f"and {len(lines) - len(want)} more line(s): {lines[len(want)]!r} ...")
    if rc != 0 or err or journal or calls or wrong:
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}"] + wrong[:8]))
    else:
        ok(f"{name}: {len(devices)} device(s), {len(want)} lines as expected")
    printed = {}
    for line in lines:
        parts = line.split(" ", 2)
        if len(parts) == 3:
            printed[(parts[0], parts[1])] = parts[2]
    return printed


# ---- the reference

# The words for the port above the reference's eGPU (fakesys.reference): all but its type are what
# the user's computer logged on Nov 22.
PORT_WORDS = dict(type=texts.PCIE_TYPE_DOWNSTREAM, max=speed(4), current=speed(4), link=link(4, 4), lnkctl2=lnkctl2(4), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE)

# The words for the reference's eGPU: all but its type are what it logged then too.
GPU_WORDS = dict(type=texts.PCIE_TYPE_ENDPOINT, max=speed(5), current=speed(4), link=link(4, 4), lnkctl2=lnkctl2(5), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE)

# The words for the link to the box, a USB4 tunnel. Its speeds and widths are assumed; ASPM and L1
# substates are what the user's computer logged.
TUNNEL_WORDS = dict(max=speed(1), current=speed(1), link=link(1, 1), lnkctl2=lnkctl2(1), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE)

# The words for Link Control 2 once the link is locked at Gen4.
LOCKED = lnkctl2(4, autonomous=False)

# What the user's computer logged on Nov 22 before the lock (docs/hardware/egpu-readings.md), in
# texts.py's words: the link at Gen4 x4, the GPU's top speed Gen5 and the port's Gen4, each target
# at its top speed with autonomous speed changes on, and ASPM off and no L1 substates on both
# links.
LOGGED_BEFORE = [
    texts.LINK_NOW.format(link=link(4, 4), gpu_max=speed(5), port_max=speed(4)),
    texts.LINK_DEVICE.format(device=PORT, lnkctl2=lnkctl2(4), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE),
    texts.LINK_DEVICE.format(device=GPU, lnkctl2=lnkctl2(5), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE),
    texts.LOCK_LINK.format(port=PORT, device=GPU, port_aspm=texts.PCIE_ASPM_OFF, device_aspm=texts.PCIE_ASPM_OFF, device_l1ss=texts.PCIE_L1SS_NONE),
    texts.LOCK_LINK.format(port=ROOT_PORT, device=SWITCH, port_aspm=texts.PCIE_ASPM_OFF, device_aspm=texts.PCIE_ASPM_OFF, device_l1ss=texts.PCIE_L1SS_NONE),
]

# What it logged after the lock: both targets at Gen4, with autonomous speed changes off.
LOGGED_AFTER = [
    texts.LINK_NOW.format(link=link(4, 4), gpu_max=speed(5), port_max=speed(4)),
    texts.LINK_DEVICE.format(device=PORT, lnkctl2=LOCKED, aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE),
    texts.LINK_DEVICE.format(device=GPU, lnkctl2=LOCKED, aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_NONE),
]


def check_lines(name, words, want):
    """Puts pcie_driver's words into the lines of link_show() and report_link(), and checks them.

    It is needed to show that the words, put together as link.c and lock.c put them, give what the
    user's computer logged on Nov 22. It is used before and after the lock.

    Args:
        name: the check, as one line.
        words: the words pcie_driver printed, as scenario() gives them.
        want: the lines the user's computer logged.
    """
    def w(address, what):
        """Gives a word pcie_driver printed for a device, or "(none)" if it printed none.

        It is needed so that a word missing shows in the lines rather than stop the check. It
        is used for every word in the lines.

        Args:
            address: the device's address.
            what: the word's name.

        Returns:
            The word.
        """
        return words.get((address, what), "(none)")
    got = [
        texts.LINK_NOW.format(link=w(GPU, "link"), gpu_max=w(GPU, "max"), port_max=w(PORT, "max")),
        *(texts.LINK_DEVICE.format(device=d, lnkctl2=w(d, "lnkctl2"), aspm=w(d, "aspm"), l1ss=w(d, "l1ss")) for d in (PORT, GPU)),
        *(texts.LOCK_LINK.format(port=p, device=c, port_aspm=w(p, "aspm"), device_aspm=w(c, "aspm"), device_l1ss=w(c, "l1ss")) for p, c in ((PORT, GPU), (ROOT_PORT, SWITCH))),
    ][:len(want)]
    if got == want:
        ok(f"{name}: egpuctl's lines are those the user's computer logged on Nov 22")
    else:
        fail(f"{name}: egpuctl's lines", "\n".join(f"got  {g}\nwant {w_}" for g, w_ in zip(got, want) if g != w_))


print("== the reference: ready to lock, locked, and without the box")
# The link of the computer's built-in AMD GPU, which isn't on the eGPU's path.
INSIDE = dict(max_speed=4, max_width=16, speed=4, width=16, target=4)

# The reference's devices ready to lock: (address, register values, pcie.c's words).
READY_TO_LOCK = [
    (ROOT_PORT, values(0x1022, Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=True, **fakesys.TUNNEL)), dict(TUNNEL_WORDS, type=texts.PCIE_TYPE_ROOT_PORT)),
    (SWITCH, values(INTEL, Pcie(TYPE_UPSTREAM, **fakesys.TUNNEL)), dict(TUNNEL_WORDS, type=texts.PCIE_TYPE_UPSTREAM)),
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4, target=4, dll_reporting=True, dll_active=True)), PORT_WORDS),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
    (GPU_AUDIO, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
    ("0000:02:01.0", values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=1, width=0, target=4, dll_reporting=True)), dict(PORT_WORDS, current=speed(1), link=link(1, 0))),
    ("0000:63:00.0", values(0x1002, Pcie(TYPE_ENDPOINT, **INSIDE)), dict(PORT_WORDS, type=texts.PCIE_TYPE_ENDPOINT, link=link(4, 16))),
]

# The words pcie_driver printed for the reference, by (address, word).
words = scenario("ready to lock", fakesys.reference, READY_TO_LOCK)
check_lines("ready to lock", words, LOGGED_BEFORE)

# The reference's port and GPU locked, the driver loaded.
LOCKED_DEVICES = [
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4, target=4, autonomous=False, dll_reporting=True, dll_active=True)), dict(PORT_WORDS, lnkctl2=LOCKED)),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=4, autonomous=False, **fakesys.GPU_LINK)), dict(GPU_WORDS, lnkctl2=LOCKED)),
    (GPU_AUDIO, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
]
# The words pcie_driver printed for the reference locked.
words = scenario("locked, the driver loaded", lambda s: fakesys.reference(s, driver=True, locked=True), LOCKED_DEVICES)
check_lines("locked", words, LOGGED_AFTER)

# The reference without the box: the root port alone, the port and the GPU gone.
NO_BOX = [
    (ROOT_PORT, values(0x1022, Pcie(TYPE_ROOT_PORT, dll_reporting=True, **fakesys.TUNNEL)), dict(TUNNEL_WORDS, type=texts.PCIE_TYPE_ROOT_PORT)),
    (GPU, UNREADABLE, NO_WORDS),
    (PORT, UNREADABLE, NO_WORDS),
]
scenario("no box", lambda s: fakesys.reference(s, box=False), NO_BOX)


# ---- the words the reference doesn't give

# An endpoint with everything on: ASPM L0s and L1, every L1 substate, autonomous changes off.
ALL_ON = Pcie(TYPE_ENDPOINT, max_speed=5, max_width=16, speed=3, width=16, target=3, autonomous=False, aspm=3, l1ss=0xf)

# A legacy endpoint with ASPM L0s and two L1 substates on.
SOME_ON = Pcie(TYPE_LEGACY_ENDPOINT, max_speed=2, max_width=2, speed=2, width=2, target=2, aspm=1, l1ss=0x5)

# A device with values pcie.c has no name for: a port type, speeds and a target. L1 substates
# supported but off: the Capabilities register says 0x1f, all supported, and Control 1, which
# pcie.c reads, that they are off.
ODD = Pcie(9, max_speed=6, max_width=32, speed=0, width=0, target=15, aspm=2, l1ss=0, l1ss_supported=0x1f)


def every_word(system):
    """Builds a fake system of three devices, ALL_ON, SOME_ON and ODD, on the host bridge.

    It is needed for the words of pcie.c that the reference doesn't give, so that the test covers
    every one. It is used for one check.

    Args:
        system: the FakeSystem to build on.
    """
    system.add_device("0000:10:00.0", None, NVIDIA, 0x2d04, VGA, pcie=ALL_ON)
    system.add_device("0000:11:00.0", None, INTEL, 0x1234, BRIDGE, pcie=SOME_ON)
    system.add_device("0000:12:00.0", None, INTEL, 0x5678, BRIDGE, pcie=ODD)


print("== the words the reference doesn't give")
# The three devices' registers and pcie.c's words for them.
EVERY_WORD = [
    ("0000:10:00.0", values(NVIDIA, ALL_ON), dict(type=texts.PCIE_TYPE_ENDPOINT, max=speed(5), current=speed(3), link=link(3, 16), lnkctl2=lnkctl2(3, autonomous=False), aspm=texts.PCIE_ASPM_L0S_L1, l1ss=texts.PCIE_L1SS_ON.format(bits=0xf))),
    ("0000:11:00.0", values(INTEL, SOME_ON), dict(type=texts.PCIE_TYPE_LEGACY_ENDPOINT, max=speed(2), current=speed(2), link=link(2, 2), lnkctl2=lnkctl2(2), aspm=texts.PCIE_ASPM_L0S, l1ss=texts.PCIE_L1SS_ON.format(bits=0x5))),
    ("0000:12:00.0", values(INTEL, ODD), dict(type=texts.PCIE_TYPE_OTHER.format(value=9), max=speed(6), current=speed(0), link=link(0, 0), lnkctl2=lnkctl2(15), aspm=texts.PCIE_ASPM_L1, l1ss=texts.PCIE_L1SS_OFF)),
]
scenario("ASPM, L1 substates, speeds and types", every_word, EVERY_WORD)


# ---- configuration spaces without the registers

# A plain PCI Express endpoint, with every L1 substate on.
PLAIN = Pcie(TYPE_ENDPOINT, max_speed=4, max_width=4, speed=4, width=4, target=4, l1ss=0xf)

# pcie.c's words for PLAIN.
PLAIN_WORDS = dict(type=texts.PCIE_TYPE_ENDPOINT, max=speed(4), current=speed(4), link=link(4, 4), lnkctl2=lnkctl2(4), aspm=texts.PCIE_ASPM_OFF, l1ss=texts.PCIE_L1SS_ON.format(bits=0xf))


def add_plain(system, address, **layout):
    """Adds a PCI Express endpoint with PLAIN's registers to a fake system, on the host bridge.

    It is needed as the device each odd configuration space starts from. It is used for every
    device of the checks of short and broken configuration spaces, except 0000:20:00.0, which has
    no capabilities at all.

    Args:
        system: the FakeSystem to add it to.
        address: its address.
        **layout: where its capabilities are, as fakesys.config_space() takes it.

    Returns:
        Its configuration space, as fakesys.config_space() gives it.
    """
    config = fakesys.config_space(NVIDIA, 0x2d04, VGA, PLAIN, **layout)
    system.add_device(address, None, NVIDIA, 0x2d04, VGA, config=config)
    return config


def without(system):
    """Builds a fake system of devices whose configuration space lacks some or all registers.

    It is needed to show that each register missing gives pcie.c's word for it, and nothing else
    goes wrong. It is used for the reads, and again for the writes that aren't made.

    Args:
        system: the FakeSystem to build on.
    """
    # No capabilities at all.
    system.add_device("0000:20:00.0", None, INTEL, 0x1234, 0x0c0330)
    data = add_plain(system, "0000:21:00.0").data
    # No extended configuration space.
    system.set_config("0000:21:00.0", bytes(data[:256]))
    add_plain(system, "0000:22:00.0")
    # The header alone.
    system.set_config("0000:22:00.0", bytes(data[:64]))
    add_plain(system, "0000:23:00.0")
    # No config file.
    system.set_config("0000:23:00.0", None)
    add_plain(system, "0000:24:00.0")
    # A device that stopped answering.
    system.set_config("0000:24:00.0", b"\xff" * 4096)
    add_plain(system, "0000:25:00.0")
    system.patch_config("0000:25:00.0", EXP_AT + 0x30, 2, 0xffff)
    add_plain(system, "0000:26:00.0")
    system.patch_config("0000:26:00.0", fakesys.L1PM_AT + 0x08, 4, 0xffffffff)


print("== configuration spaces that lack some or all of the registers")
# The devices without() builds, and one at an address with nothing there.
WITHOUT = [
    ("0000:20:00.0", {"VENDOR_ID.w": INTEL}, NO_WORDS),
    # Without the extended configuration space there are no extended capabilities.
    ("0000:21:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "absent"}, dict(PLAIN_WORDS, l1ss=texts.PCIE_L1SS_NONE)),
    # What a user without root reads: the header alone, so no capabilities.
    ("0000:22:00.0", {"VENDOR_ID.w": NVIDIA}, NO_WORDS),
    ("0000:23:00.0", UNREADABLE, NO_WORDS),
    ("0000:24:00.0", UNREADABLE, NO_WORDS),
    # One register reads all ones, H3: no value.
    ("0000:25:00.0", {**values(NVIDIA, PLAIN), "CAP_EXP+30.w": "unreadable"}, dict(PLAIN_WORDS, lnkctl2=texts.PCIE_LNKCTL2_UNREADABLE)),
    ("0000:26:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"}, dict(PLAIN_WORDS, l1ss=texts.PCIE_L1SS_NONE)),
    # Nothing at that address.
    ("0000:2f:00.0", UNREADABLE, NO_WORDS),
]
scenario("without capabilities, short, missing, or all ones in whole or in part", without, WITHOUT)


# ---- capability lists that loop, or point where no capability can be

def broken(system):
    """Builds a fake system of devices whose capability lists loop, or point where none can be.

    It is needed to show that libpci follows no list for ever, and that egpuctl reads no
    register from a place no capability can be. It is used for one check.

    Args:
        system: the FakeSystem to build on.
    """
    # The list loops before the PCI Express capability, then after it.
    add_plain(system, "0000:30:00.0")
    system.patch_config("0000:30:00.0", PM_AT + 1, 1, PM_AT)
    add_plain(system, "0000:31:00.0")
    system.patch_config("0000:31:00.0", EXP_AT + 1, 1, PM_AT)
    # The extended list loops before L1 PM Substates, then after it.
    add_plain(system, "0000:32:00.0")
    system.patch_config("0000:32:00.0", AER_AT, 4, AER_AT << 20 | 2 << 16 | 0x0001)
    add_plain(system, "0000:33:00.0")
    system.patch_config("0000:33:00.0", fakesys.L1PM_AT, 4, AER_AT << 20 | 1 << 16 | EXT_CAP_L1PM)
    # A PCI Express capability in the header, over the BARs.
    add_plain(system, "0000:34:00.0")
    system.patch_config("0000:34:00.0", CAPABILITY_LIST, 1, 0x10)
    system.patch_config("0000:34:00.0", 0x10, 2, CAP_EXP)
    # One so late that Link Control 2, at 0x100, would lie past the first 256 bytes.
    add_plain(system, "0000:35:00.0", exp_at=0xd0)
    # L1 PM Substates in the first 256 bytes, where no extended capability can be.
    add_plain(system, "0000:36:00.0", l1pm_at=0xc0)
    # L1 PM Substates so late that Control 1 would lie past the end.
    add_plain(system, "0000:37:00.0")
    system.patch_config("0000:37:00.0", AER_AT, 4, 0xff8 << 20 | 2 << 16 | 0x0001)
    system.patch_config("0000:37:00.0", 0xff8, 4, 1 << 16 | EXT_CAP_L1PM)
    # Two PCI Express capabilities: the first one counts, as in setpci.
    add_plain(system, "0000:38:00.0")
    system.patch_config("0000:38:00.0", EXP_AT + 1, 1, 0xb0)
    system.patch_config("0000:38:00.0", 0xb0, 2, CAP_EXP)
    system.patch_config("0000:38:00.0", 0xb0 + 0x30, 2, 0x0021)


# What pcie_driver reads in a device without a PCI Express capability it can use.
NO_EXP = {"VENDOR_ID.w": NVIDIA}
print("== capability lists that loop, point where no capability can be, or hold two PCI Express capabilities")
# The devices broken() builds.
BROKEN = [
    ("0000:30:00.0", NO_EXP, NO_WORDS),
    ("0000:31:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
    ("0000:32:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "absent"}, dict(PLAIN_WORDS, l1ss=texts.PCIE_L1SS_NONE)),
    ("0000:33:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
    # Only its PCI Express capability is malformed; L1 PM Substates is where it belongs.
    ("0000:34:00.0", {**UNREADABLE, "VENDOR_ID.w": NVIDIA, "ECAP_L1PM+08.l": 0xf}, dict(NO_WORDS, l1ss=texts.PCIE_L1SS_ON.format(bits=0xf))),
    ("0000:35:00.0", {**values(NVIDIA, PLAIN), "CAP_EXP+30.w": "unreadable"}, dict(PLAIN_WORDS, lnkctl2=texts.PCIE_LNKCTL2_UNREADABLE)),
    ("0000:36:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"}, dict(PLAIN_WORDS, l1ss=texts.PCIE_L1SS_NONE)),
    ("0000:37:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"}, dict(PLAIN_WORDS, l1ss=texts.PCIE_L1SS_NONE)),
    ("0000:38:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
]
scenario("broken lists", broken, BROKEN)


# ---- writes

def write_scenario(name, build, writes, prefix=()):
    """Builds a fake system, has pcie_driver make masked writes, and checks every config file after.

    pcie_driver must print what became of each write, and for one that was made ("written") also the
    value it left, then "files +0"; it must print nothing on stderr, log nothing and run no program.
    In the config files, only the registers written may have changed, and in those only the bits in
    the mask, as setpci's write VALUE:MASK changes them. It is needed because a write that changed a
    bit outside its mask, or another register, would change the user's hardware in a way the lock
    never means to (H2). It is used for each set of writes.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        writes: tuples (address, register, value, mask, what pcie_driver must say of it).
        prefix: a command to run pcie_driver through, as read_only() gives it.
    """
    args, want = [], []
    for address, register, value, mask, result in writes:
        args += [address, register, f"{value:x}", f"{mask:x}"]
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        configs = {}
        for address in system.devices:
            if os.path.exists(system.config_path(address)):
                with open(system.config_path(address), "rb") as f:
                    configs[address] = f.read()
        expected = {address: bytearray(data) for address, data in configs.items()}
        for address, register, value, mask, result in writes:
            digits = 8 if register.endswith(".l") else 4
            shown = f"{address} {register}={value:0{digits}x}:{mask:0{digits}x} {result}"
            if result == "written":
                offset, width = fakesys.register_at(expected[address], register)
                old = int.from_bytes(expected[address][offset:offset + width], "little")
                new = (old & ~mask) | (value & mask)
                expected[address][offset:offset + width] = new.to_bytes(width, "little")
                shown += f" {new:0{digits}x}"
            want.append(shown)
        want.append("files +0")
        rc, out, err, journal, calls = run([*prefix, driver, "--write", *args], system.root)
        after = {}
        for address in configs:
            with open(system.config_path(address), "rb") as f:
                after[address] = f.read()
    lines = out.decode("ascii", "replace").splitlines()
    changed = sorted(a for a in configs if after[a] != bytes(expected[a]))
    if rc != 0 or err or journal or calls or lines != want or changed:
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}", f"got  {lines}", f"want {want}", f"config files not as expected: {changed}"]))
    else:
        ok(f"{name}: {len(writes)} write(s) as expected, every config file byte for byte")


print("== writes: only the bits in the mask change, at the register's width (H2)")
# An endpoint with ASPM and L1 PM Substates on, for the lock's writes that turn them off.
L1SS_ON = Pcie(TYPE_ENDPOINT, max_speed=4, max_width=4, speed=4, width=4, target=4, aspm=3, l1ss=0x4000000f)


def with_l1ss(system):
    """Builds the reference, with an L1SS_ON device on the host bridge.

    It is needed so that every write the lock makes has a register to go to. It is used for one
    check.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.add_device("0000:40:00.0", None, NVIDIA, 0x2d04, VGA, pcie=L1SS_ON)


# The lock's writes, then two with bits outside the mask: (address, register, value, mask, what
# pcie_driver must say of it).
LOCK_WRITES = [
    # The lock: 0004 -> 0024.
    (PORT, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),
    # 0005 -> 0024.
    (GPU, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),
    # The retrain: 0040 -> 0060.
    (PORT, "CAP_EXP+10.w", 0x0020, 0x0020, "written"),
    # ASPM off.
    ("0000:40:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "written"),
    # L1 substates off.
    ("0000:40:00.0", "ECAP_L1PM+08.l", 0x00000000, 0x0000000f, "written"),
    # Bits outside the mask stay as they are, whatever the value has there.
    (GPU_AUDIO, "CAP_EXP+10.w", 0xffff, 0x0003, "written"),
    (GPU_AUDIO, "CAP_EXP+30.w", 0xffd0, 0x002f, "written"),
]
write_scenario("the lock's writes, and two with bits outside the mask, on the reference and on a device with L1 PM Substates", with_l1ss, LOCK_WRITES)

print("== writes that aren't made: to a register that can't be read (H3), that isn't there, or that egpuctl never writes")
# Writes to registers that can't be read, that aren't there, or that egpuctl never writes.
NOT_WRITTEN = [
    # All ones.
    ("0000:24:00.0", "CAP_EXP+30.w", 0x0024, 0x002f, "unreadable"),
    # That register all ones.
    ("0000:25:00.0", "CAP_EXP+30.w", 0x0024, 0x002f, "unreadable"),
    # No config file.
    ("0000:23:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "unreadable"),
    # Nothing at that address.
    ("0000:2f:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "unreadable"),
    # No PCI Express capability.
    ("0000:20:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "absent"),
    # No L1 PM Substates.
    (PORT, "ECAP_L1PM+08.l", 0x00000000, 0x0000000f, "absent"),
    # Registers the lock never writes, so pcie_write() refuses them. A write to Link Status, the
    # first of them, would clear bits in it.
    (PORT, "CAP_EXP+12.w", 0xffff, 0xffff, "failed"),
    (PORT, "VENDOR_ID.w", 0x0000, 0xffff, "failed"),
    (PORT, "CAP_EXP+02.w", 0x0000, 0x00f0, "failed"),
    (PORT, "CAP_EXP+0c.l", 0x00000000, 0x0000000f, "failed"),
]
write_scenario("not written", lambda s: (fakesys.reference(s), without(s)), NOT_WRITTEN)

print("== a config file on a read-only mount: read as before, but not written")
# The reference's port and GPU, read through read-only mounts.
READ_ONLY = [
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4, target=4, dll_reporting=True, dll_active=True)), PORT_WORDS),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
]
scenario("the reference's GPU and port, read-only", fakesys.reference, READ_ONLY, prefix=read_only(PORT, GPU))

# The lock's writes, the GPU's config file on a read-only mount.
READ_ONLY_LOCK = [
    (PORT, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),
    (GPU, "CAP_EXP+30.w", 0x0024, 0x002f, "failed"),
]
write_scenario("the lock on a read-only GPU", fakesys.reference, READ_ONLY_LOCK, prefix=read_only(GPU))

finish()
