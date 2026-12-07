"""Fakes of setpci, logger and dmesg, which v4 runs and egpuctl doesn't, for the harness.

Each fake does what the real program does in the ways v4 calls it, on the fake system, and
fails the harness on any other call. It is needed because the harness runs v4 itself, which
writes the registers through setpci, logs through logger and reads the kernel log through
dmesg; on the fake system none of them may reach the real hardware, journal or kernel log. The
harness's fake systems have them (FakeSystem.add_v4_programs() in fakesys.py): a small script
over each in /usr/bin calls main() here with the program's name. They leave no call in
ROOT/calls; what they do shows in the timeline instead.

setpci -s SLOT REGISTER[=VALUE:MASK], as v4 calls it: setpci 3.15 and its libpci through
/sys/bus/pci, as their source does it. Without -r it scans the bus, so a device that isn't
there gives a warning and nothing else, and exits with 0. It opens the device's config file at
its first access, read-write if the operation writes. libpci finds the capability afresh,
following the device's pointers; a read that fails or comes short gives all ones. A masked
write reads the register first, then writes it at its width; a write that fails is only a
warning, and setpci still exits with 0. Before it writes, it tells the hardware simulator, so
the timeline shows v4's write in its own notation.

logger -t TAG [-p PRIORITY] [--] MESSAGE...: one message to /dev/log, as syslog() sends it.

dmesg: the kernel log from /dev/kmsg, one line per record, as dmesg prints it: [%5d.%06d] and
the message.

A call that asks for more than v4 uses exits with 125, and puts a line in the timeline that
fails the harness (trouble()).

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import re
import signal
import socket
import sys
import time

# Where libpci's sysfs method finds the devices.
DEVICES = "/sys/bus/pci/devices"

# The file the fakes tell the hardware simulator through (hardware.py).
HUB = "/sys/devices/pci0000:00/.egpuctl-hardware"

# setpci's widths: a register's suffix -> its width in bytes.
WIDTHS = {"b": 1, "w": 2, "l": 4}

# setpci's names for the registers v4 uses: (capability type, its ID), or a plain offset.
NAMES = {"VENDOR_ID": (None, 0x00), "CAP_EXP": ("normal", 0x10), "ECAP_L1PM": ("extended", 0x1e)}

# One of setpci's operations: NAME[+OFFSET].WIDTH, and for a write =VALUE:MASK.
OPERATION = re.compile(r"([A-Z0-9_]+)(?:\+([0-9a-fA-F]+))?\.([bwl])(?:=([0-9a-fA-F]+):([0-9a-fA-F]+))?")

# A device's slot, as v4 gives it: DOMAIN:BUS:DEVICE.FUNCTION.
SLOT = re.compile(r"([0-9a-fA-F]+):([0-9a-fA-F]+):([0-9a-fA-F]+)\.([0-7])")


def say(text):
    """Prints a line on stderr, as the real programs print their warnings and errors.

    It is needed so that v4's output shows what the real program would print. It is used for
    each warning and error.

    Args:
        text: the line, without its line break.
    """
    sys.stderr.write(text + "\n")


def die(text):
    """Prints setpci's error and exits with 1, as setpci's die() does.

    It is needed for the errors after which setpci stops. It is used by setpci() on each.

    Args:
        text: the error, after "setpci: ".
    """
    say(f"setpci: {text}")
    sys.exit(1)


def trouble(text):
    """Reports a call the fake can't answer, and exits with 125.

    The line goes to stderr and, through the hardware simulator, into the timeline, where the
    harness fails on it. It is needed because v4 hides much of what its tools print, so a
    message on stderr alone could go unseen. It is used for each call that asks for more than
    v4 uses.

    Args:
        text: what the fake was asked for.
    """
    say(text)
    if os.path.exists(HUB):
        with open(HUB, "w", encoding="utf-8", errors="surrogateescape") as hub:
            hub.write(f"trouble\0{text}")
    sys.exit(125)


def unsupported(what):
    """Reports a setpci call the fake can't answer, and exits with 125.

    It is needed for setpci's options and operations v4 doesn't use. It is used by setpci().

    Args:
        what: the arguments or the operation asked for.
    """
    trouble(f"fake setpci: {what} is more than v4 uses")


class Config:
    """A device's config file, as libpci's sysfs method uses it.

    It is opened at its first access, read-write when the operation writes, and stays open.

    Attributes:
        path: the config file's path, under DEVICES.
        writeable: whether it is opened for writing.
        fd: its file descriptor once opened, or -1 if it couldn't be.
        opened: whether it has been opened, or tried.
    """

    def __init__(self, slot, writeable):
        """Names the config file of a device; it is opened at its first access.

        It is needed so that a device that isn't there costs nothing until it is read. It runs
        once for each setpci call.

        Args:
            slot: the device's address: a tuple (domain, bus, device, function).
            writeable: whether to open it for writing.
        """
        domain, bus, dev, func = slot
        self.path = f"{DEVICES}/{domain:04x}:{bus:02x}:{dev:02x}.{func}/config"
        self.writeable, self.fd, self.opened = writeable, -1, False

    def setup(self):
        """Opens the config file at its first access, as libpci's sysfs_setup() does.

        A file that can't be opened gives a warning, and every read of it then fails. It is
        needed because libpci opens the file only when it is first read or written. It runs
        before each read and write.

        Returns:
            The file descriptor, or -1.
        """
        if not self.opened:
            self.opened = True
            try:
                self.fd = os.open(self.path, os.O_RDWR if self.writeable else os.O_RDONLY)
            except OSError:
                say(f"pcilib: Cannot open {self.path}")
        return self.fd

    def read(self, pos, length):
        """Reads a register, as libpci's pci_read_data() does.

        It is needed so that a read that fails, or comes short, gives all ones, as on the real
        hardware. It is used for every register read.

        Args:
            pos: the register's offset.
            length: its width in bytes.

        Returns:
            Its value, little-endian; all ones if the read failed or came short.
        """
        fd = self.setup()
        try:
            data = os.pread(fd, length, pos)
        except OSError as e:
            say(f"pcilib: sysfs_read: read failed: {os.strerror(e.errno)}")
            data = b""
        if len(data) != length:
            return (1 << 8 * length) - 1
        return int.from_bytes(data, "little")

    def write(self, pos, length, value):
        """Writes a register, as libpci's sysfs_write() does.

        A write that fails, or comes short, is only a warning. It is needed because v4 goes on
        after a failed write, as setpci exits with 0. It is used for setpci's write.

        Args:
            pos: the register's offset.
            length: its width in bytes.
            value: the value to write.
        """
        fd = self.setup()
        try:
            written = os.pwrite(fd, value.to_bytes(length, "little"), pos)
        except OSError as e:
            say(f"pcilib: sysfs_write: write failed: {os.strerror(e.errno)}")
            return
        if written != length:
            say(f"pcilib: sysfs_write: tried to write {length} bytes at {pos}, but only {written} succeeded")


def capabilities(config, extended):
    """Lists a device's capabilities in libpci's order.

    pci_scan_trad_caps(), and if asked also pci_scan_ext_caps(), which needs the PCI Express
    capability. A loop in either list ends it. It is needed because setpci finds a register by
    its capability afresh at each call, as v4's CAP_EXP and ECAP_L1PM ask. It is used by
    setpci() for every register in a capability.

    Args:
        config: the device's config file, a Config.
        extended: whether to list the extended capabilities too.

    Returns:
        A list of tuples (type, ID, where): type "normal" or "extended".
    """
    found = []
    # Status: Capabilities List
    if config.read(0x06, 2) & 0x10:
        seen = set()
        where = config.read(0x34, 1) & ~3
        while where:
            cap_id = config.read(where, 1)
            following = config.read(where + 1, 1) & ~3
            if where in seen:
                break
            seen.add(where)
            if cap_id == 0xff:
                break
            found.append(("normal", cap_id, where))
            where = following
    if extended and any(kind == "normal" and cap_id == 0x10 for kind, cap_id, _ in found):
        seen = set()
        where = 0x100
        while True:
            header = config.read(where, 4)
            if header in (0, 0xffffffff):
                break
            if where in seen:
                break
            seen.add(where)
            found.append(("extended", header & 0xffff, where))
            where = header >> 20 & ~3
            if not where:
                break
    return found


def setpci(args):
    """Does what setpci -s SLOT REGISTER[=VALUE:MASK] does, as v4 calls it.

    It scans the bus, finds the register, then prints its value or writes it, masked, as
    setpci 3.15 does (see the script's docstring). It is needed for v4's reads of the
    registers and its writes of the lock. It runs once for each setpci call v4 makes.

    Args:
        args: setpci's arguments.
    """
    if len(args) != 3 or args[0] != "-s":
        unsupported(" ".join(args))
    slot_text, operation = args[1], args[2]
    slot = SLOT.fullmatch(slot_text)
    op = OPERATION.fullmatch(operation)
    if slot is None or op is None or op.group(1) not in NAMES:
        unsupported(operation)
    wanted = (int(slot.group(1), 16), int(slot.group(2), 16), int(slot.group(3), 16), int(slot.group(4)))
    name, offset, width = op.group(1), int(op.group(2) or "0", 16), WIDTHS[op.group(3)]
    writes = op.group(4) is not None
    full = (1 << 8 * width) - 1
    if writes:
        value, mask = int(op.group(4), 16), int(op.group(5), 16)
        for number, text in ((value, op.group(4)), (mask, op.group(5))):
            if full < number < 0xffffffff - full:
                die(f'Value "{text}" is out of range' if number == value else f'Mask "{text}" is out of range')
        value &= mask
    # pci_scan_bus(): every entry of /sys/bus/pci/devices, as sysfs_scan() parses its name
    selected = False
    for entry in os.listdir(DEVICES):
        if entry.startswith("."):
            continue
        parts = re.match(r"([0-9a-fA-F]+):([0-9a-fA-F]+):([0-9a-fA-F]+)\.(\d+)", entry)
        if parts is None:
            die(f"sysfs_scan: Couldn't parse entry name {entry}")
        found = (int(parts.group(1), 16), int(parts.group(2), 16), int(parts.group(3), 16), int(parts.group(4)))
        selected = selected or found == wanted
    if not selected:
        say("setpci: Warning: No devices selected for operation group 1.")
        return
    config = Config(wanted, writes)
    shown = "%04x:%02x:%02x.%x" % wanted
    address = 0
    cap_type, cap_id = NAMES[name]
    if cap_type is not None:
        caps = [where for kind, i, where in capabilities(config, cap_type == "extended") if kind == cap_type and i == cap_id]
        if not caps:
            what = "Capability" if cap_type == "normal" else "Extended capability"
            die(f"{shown}: Instance #0 of {what} {cap_id:04x} not found - there are no capabilities with that id.")
        address = caps[0]
    else:
        address = cap_id
    address += offset
    if address & (width - 1):
        die(f"{shown}: Unaligned access of width {width} to register {address:04x}")
    if address + width > 0x1000:
        die(f"{shown}: Access of width {width} to register {address:04x} out of range")
    if not writes:
        print(f"{config.read(address, width):0{2 * width}x}")
        return
    if mask & full == full:
        result = value
    else:
        result = config.read(address, width) & ~mask | value
    if os.path.exists(HUB):
        with open(HUB, "w", encoding="ascii") as hub:
            hub.write(f"setpci\0{slot_text}\0{operation}")
    config.write(address, width, result)


# logger's facilities, as v4 names them: name -> its number.
FACILITIES = {"user": 1}

# logger's levels: name -> its number, the low three bits of a message's priority.
LEVELS = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warning": 4, "notice": 5, "info": 6, "debug": 7}

# The months as syslog() writes them in a message's time stamp.
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def logger(args):
    """Does what logger -t TAG [-p PRIORITY] [--] MESSAGE... does: one message to /dev/log.

    The message is "<PRI>Mmm dd hh:mm:ss TAG: MESSAGE", at local time and without a process ID,
    as syslog() formats one. It is needed for v4's journal, which the harness compares with
    egpuctl's. It runs once for each line v4 logs.

    Args:
        args: logger's arguments.
    """
    tag, priority = "logger", "user.notice"
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "--":
            i += 1
            break
        if args[i] in ("-t", "-p") and i + 1 < len(args):
            if args[i] == "-t":
                tag = args[i + 1]
            else:
                priority = args[i + 1]
            i += 2
            continue
        trouble(f"fake logger: {args[i]} is more than v4 uses")
    facility, _, level = priority.partition(".")
    now = time.localtime()
    stamp = f"{MONTHS[now.tm_mon - 1]} {now.tm_mday:2d} {now.tm_hour:02d}:{now.tm_min:02d}:{now.tm_sec:02d}"
    message = f"<{FACILITIES[facility] << 3 | LEVELS[level]}>{stamp} {tag}: {' '.join(args[i:])}"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as log:
        log.sendto(message.encode("utf-8", "surrogateescape"), "/dev/log")


def dmesg(args):
    """Does what dmesg does without options: prints the kernel log, one line per record.

    Each record of /dev/kmsg as "[%5d.%06d] MESSAGE", its time after boot in seconds; its
    dictionary lines and lines that aren't records are left out. It is needed because v4 reads
    the driver's load time from it. It runs once for each dmesg call v4 makes.

    Args:
        args: dmesg's arguments, which v4 never gives.
    """
    if args:
        trouble(f"fake dmesg: {' '.join(args)} is more than v4 uses")
    with open("/dev/kmsg", "rb") as f:
        lines = f.read().split(b"\n")
    out = sys.stdout.buffer
    for line in lines:
        prefix, separator, message = line.partition(b";")
        fields = prefix.split(b",")
        if not separator or line.startswith(b" ") or len(fields) < 4:
            continue
        try:
            microseconds = int(fields[2])
        except ValueError:
            continue
        out.write(b"[%5d.%06d] %s\n" % (microseconds // 1000000, microseconds % 1000000, message))


def main(program):
    """Runs the fake of a program with the script's arguments.

    It is needed as the one way in for each fake's script in /usr/bin. It runs once for each
    call of setpci, logger or dmesg.

    Args:
        program: the program's name: "setpci", "logger" or "dmesg".
    """
    # As the real programs: a signal kills them, not a Python exception.
    for number in (signal.SIGINT, signal.SIGPIPE):
        signal.signal(number, signal.SIG_DFL)
    {"setpci": setpci, "logger": logger, "dmesg": dmesg}[program](sys.argv[1:])
