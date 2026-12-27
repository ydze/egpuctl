"""The eGPU's hardware, simulated for the harness.

It serves the fake /sys/devices/pci0000:00 through FUSE, mounted over that real path, and plays
the hardware's part behind it: whatever reads or writes a device's registers or its
power/control there, as egpuctl does, talks to it, and every other file there is served as the
fake system has it. It is needed because the harness checks what egpuctl does to the hardware,
and a plain file keeps whatever is written to it, where a register keeps only some bits, and a
retrain changes the link. run.sh starts it inside the test's namespace once the fakes are mounted,
when the fake system has ROOT/hardware.json, the scenario (FakeSystem.simulate() in fakesys.py),
and stops it once its command has ended.

As the hardware would:
  - A register keeps only the bits software may change. Retrain Link reads as 0; the L1 PM
    Substates Capabilities register can't be written, nor Link Status, but for its two bandwidth
    bits, which writing a 1 clears; power/control takes "on" or "auto".
  - Retrain Link on a root or downstream port retrains its link: both ends then show the lowest
    of the port's target speed and each end's highest speed. Or, as the scenario says, the
    link stays at the speed it had (the hardware ignores the lock), keeps training, or goes
    down for good, the GPU no longer answering.
  - The kernel can refuse a device's writes: an I/O error.
  - A box that drops off the bus and comes back has new sysfs folders, so new inode numbers,
    and its devices' registers and power/control as they start out.
  - When the NVIDIA driver loads (the fake modprobe says so), the driver may change registers or
    retrain the link, and the link may go down. If the link isn't locked then, Link Control 2 of
    the port or the GPU allowing autonomous speed changes, the computer would reset once
    rendering starts: a hazard. The link is looked at again at the end, if the driver loaded.
Each write, each call of a fake program (program.sh reports it) and each hardware event goes
to /dev/log as a marker between the program's own messages: a datagram of \\x01 and a JSON
object. So the test sees one timeline of what the program said, ran and wrote, in order.

The fakes talk to it through /sys/devices/pci0000:00/.egpuctl-hardware, the hub. What a fake
writes to it, from opening it to closing it, is one message, with a NUL byte between its
fields, and is read once the fake closes it:
  call NAME ARG...       a fake program starts
  driver MODULE          the fake modprobe loads MODULE
  trouble TEXT           a fake was asked for more than it can do: the test fails on it

Usage: hardware.py ROOT WORK

ROOT is the fake system's root, WORK run.sh's scratch folder, where WORK/hardware.ready shows
that it serves. On SIGTERM it checks the lock once more if the driver loaded, writes
ROOT/hardware.out.json, the inode numbers the device folders had at the start and have now, and
ends. Its own errors go to ROOT/hardware.err.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import ctypes
import errno
import json
import os
import re
import select
import signal
import socket
import stat
import struct
import sys
import time

# A PCI address, as a device's folder is named.
ADDRESS = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")

# Where the simulator serves the devices: over the fake system's own folder.
MOUNT = "/sys/devices/pci0000:00"

# The hub, the file in MOUNT the fakes tell the simulator through.
CONTROL = ".egpuctl-hardware"

# The hub's node number; FUSE's root is node 1.
CONTROL_NODE = 2

# The first node number of the other files served.
FIRST_NODE = 3

# What the inode numbers in a box grow by each time it comes back.
REPLUGGED = 1 << 20

# mount()'s flags, no set-user-ID programs and no device files, and umount2()'s, a lazy unmount.
MS_NOSUID, MS_NODEV, MNT_DETACH = 0x2, 0x4, 0x2

# ---- the kernel's FUSE protocol (linux/fuse.h), version 7.31

# The protocol's version, which INIT's reply gives.
FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION = 7, 31

# Requests' opcodes (enum fuse_opcode): a node's look-up, forgetting it, reading and setting its
# attributes, reading a link.
LOOKUP, FORGET, GETATTR, SETATTR, READLINK = 1, 2, 3, 4, 5

# Requests' opcodes: opening, reading and writing a file, the file system's statistics, closing
# a file.
OPEN, READ, WRITE, STATFS, RELEASE = 14, 15, 16, 17, 18

# Requests' opcodes: flushing a file, the first request, and opening, reading and closing a
# folder.
FLUSH, INIT, OPENDIR, READDIR, RELEASEDIR = 25, 26, 27, 28, 29

# Requests' opcodes: interrupting a request, the last request, and forgetting several nodes.
INTERRUPT, DESTROY, BATCH_FORGET = 36, 38, 42

# The requests the kernel expects no reply to.
NO_REPLY = {FORGET, INTERRUPT, BATCH_FORGET}

# A request's header, struct fuse_in_header: len, opcode, unique, nodeid, uid, gid, pid, padding.
IN_HEADER = struct.Struct("<IIQQIIII")

# A reply's header, struct fuse_out_header: len, error, unique.
OUT_HEADER = struct.Struct("<IiQ")

# A node's attributes, struct fuse_attr: ino, size, blocks, atime, mtime, ctime, their
# nanoseconds, mode, nlink, uid, gid, rdev, blksize, flags.
ATTR = struct.Struct("<QQQQQQIIIIIIIIII")

# LOOKUP's reply, struct fuse_entry_out: nodeid, generation, entry_valid, attr_valid and their
# nanoseconds; then the attributes.
ENTRY_OUT = struct.Struct("<QQQQII")

# GETATTR's and SETATTR's reply, struct fuse_attr_out: attr_valid, its nanoseconds, dummy; then
# the attributes.
ATTR_OUT = struct.Struct("<QII")

# OPEN's request, struct fuse_open_in: flags, open_flags.
OPEN_IN = struct.Struct("<II")

# OPEN's and OPENDIR's reply, struct fuse_open_out: fh, open_flags, padding.
OPEN_OUT = struct.Struct("<QIi")

# READ's and READDIR's request, struct fuse_read_in: fh, offset, size, read_flags, lock_owner,
# flags, padding.
READ_IN = struct.Struct("<QQIIQII")

# WRITE's request, struct fuse_write_in: the same fields as READ_IN, then the data.
WRITE_IN = struct.Struct("<QQIIQII")

# WRITE's reply, struct fuse_write_out: size, padding.
WRITE_OUT = struct.Struct("<II")

# The start of RELEASE's, RELEASEDIR's and FLUSH's requests: fh.
FH_IN = struct.Struct("<Q")

# INIT's request, struct fuse_init_in: major, minor, max_readahead, flags.
INIT_IN = struct.Struct("<IIII")

# INIT's reply, struct fuse_init_out: major, minor, max_readahead, flags, max_background,
# congestion_threshold, max_write, time_gran; then zeros, to INIT_OUT_SIZE.
INIT_OUT = struct.Struct("<IIIIHHII")

# The size of INIT's reply after its header.
INIT_OUT_SIZE = 64

# STATFS's reply, struct fuse_kstatfs: blocks, bfree, bavail, files, ffree, bsize, namelen,
# frsize, padding, then spare bytes.
STATFS_OUT = struct.Struct("<QQQQQIIII24x")

# One entry of READDIR's reply, struct fuse_dirent: ino, off, namelen, type; then the name,
# padded to 8 bytes.
DIRENT = struct.Struct("<QQII")

# OPEN's reply flag for direct I/O: every read and write comes here, none cached.
FOPEN_DIRECT_IO = 1

# The size of a read of /dev/fuse, room for any request.
BUFFER = 1 << 20

# The types of a folder's entries, as READDIR gives them: a folder, a file, a link.
DT_DIR, DT_REG, DT_LNK = 4, 8, 10


class Refused(Exception):
    """A request answered with an error.

    Attributes:
        code: the error, an errno value.
    """

    def __init__(self, code):
        """Makes the exception for an error.

        It is needed so that a request's handler can stop at any depth with the error its reply
        gives. It is used by every handler that refuses a request.

        Args:
            code: the error, an errno value.
        """
        super().__init__(code)
        self.code = code


# ---- a PCI device's configuration space, as the hardware keeps it

# The capability IDs of PCI Express and of L1 PM Substates, an extended one.
CAP_EXP, EXT_CAP_L1PM = 0x10, 0x001e

# The Device/Port Types of a root port and a switch's downstream port, which can retrain a link.
ROOT_PORT, DOWNSTREAM = 4, 6

# The link's registers in the PCI Express capability: Link Capabilities, Link Control, Link
# Status, Link Control 2.
LINK_CAPABILITIES, LINK_CONTROL, LINK_STATUS, LINK_CONTROL_2 = 0x0c, 0x10, 0x12, 0x30

# The speed field of all but Link Control: the highest, current or target speed, as a generation.
SPEED = 0xf

# The registers in L1 PM Substates: its Capabilities, which software can't write, and Control 1.
L1PM_CAPABILITIES, L1PM_CONTROL_1 = 0x04, 0x08

# Link Control: Retrain Link.
RETRAIN_LINK = 0x0020

# Link Status: Link Training, and Data Link Layer Link Active.
LINK_TRAINING, DLL_LINK_ACTIVE = 0x0800, 0x2000

# Link Control 2: Hardware Autonomous Speed Disable.
AUTONOMOUS_SPEED_DISABLE = 0x0020


def capabilities(data):
    """Finds the PCI Express and the L1 PM Substates capabilities, as libpci finds them.

    It follows the capability list, then the extended one, stopping at a loop or the end of the
    data. It is needed to know where a device's link registers are, and what a write to them
    may change. It is used once for each device, as the simulator starts.

    Args:
        data: the device's configuration space, as its config file holds it.

    Returns:
        A tuple (exp, l1pm): the offset of each capability, or None if it isn't there.
    """
    exp = l1pm = None
    if int.from_bytes(data[0x06:0x08], "little") & 0x10:
        seen, at = set(), data[0x34] & ~3
        while at and at not in seen and at + 1 < len(data):
            seen.add(at)
            if data[at] == 0xff:
                break
            if data[at] == CAP_EXP and exp is None:
                exp = at
            at = data[at + 1] & ~3
    if exp is not None:
        seen, at = set(), 0x100
        while at and at not in seen and at + 4 <= len(data):
            header = int.from_bytes(data[at:at + 4], "little")
            if header in (0, 0xffffffff):
                break
            seen.add(at)
            if header & 0xffff == EXT_CAP_L1PM and l1pm is None:
                l1pm = at
            at = header >> 20 & ~3
    return exp, l1pm


class Device:
    """One PCI device: its registers, what software may change in them, and its power/control.

    Attributes:
        address: its PCI address.
        folder: its folder, from the served root.
        initial: its configuration space as it starts out, which a box that comes back has
            again.
        config: its configuration space now.
        initial_control: its power/control as it starts out, or None if it has none.
        control: its power/control now, with its line break, or None.
        exp: the offset of its PCI Express capability, or None.
        l1pm: the offset of its L1 PM Substates capability, or None.
        type: its Device/Port Type, or None without the PCI Express capability.
        dead: whether it no longer answers: every read gives all ones.
        training_until: when its link stops training, by time.monotonic(): Link Training reads
            as set until then.
        writable: for each byte of its configuration space, the bits software may change.
        clears: for each byte, the bits software clears by writing a 1 (RW1C).
    """

    def __init__(self, address, folder, data, control):
        """Makes the device from its config file and its power/control.

        It is needed so that each device keeps its registers as the hardware would. It runs
        once for each device, as the simulator starts.

        Args:
            address: its PCI address.
            folder: its folder, from the served root.
            data: its config file's bytes.
            control: its power/control file's bytes, or None if it has none.
        """
        self.address, self.folder = address, folder
        self.initial, self.config = bytes(data), bytearray(data)
        self.initial_control, self.control = control, control
        self.exp, self.l1pm = capabilities(data)
        self.type = (self.get(self.exp + 2, 2) >> 4 & 0xf) if self.exp is not None else None
        self.dead = False
        self.training_until = 0.0
        self.writable, self.clears = bytearray(len(data)), bytearray(len(data))
        # Command
        self.allow(0x04, 2, 0x07ff)
        if self.exp is not None:
            # Device Control
            self.allow(self.exp + 0x08, 2, 0xffff)
            # Link Control's low 12 bits but Retrain Link, which reads as 0
            self.allow(self.exp + LINK_CONTROL, 2, 0x0fdf)
            self.allow(self.exp + LINK_STATUS, 2, 0xc000, rw1c=True)
            # Device Control 2
            self.allow(self.exp + 0x28, 2, 0xffff)
            self.allow(self.exp + LINK_CONTROL_2, 2, 0xffff)
        if self.l1pm is not None:
            self.allow(self.l1pm + L1PM_CONTROL_1, 4, 0xffffffff)
            # L1 PM Substates Control 2
            self.allow(self.l1pm + 0x0c, 4, 0x000000ff)

    def allow(self, offset, width, bits, rw1c=False):
        """Lets software change some bits of a register, or clear them by writing a 1.

        A register past the end of the configuration space is left out. It is needed because a
        register keeps only the bits software may change. It is used as the device is made.

        Args:
            offset: the register's offset.
            width: its width in bytes.
            bits: the bits.
            rw1c: whether software clears them by writing a 1, rather than writes them.
        """
        if offset + width <= len(self.config):
            (self.clears if rw1c else self.writable)[offset:offset + width] = bits.to_bytes(width, "little")

    def get(self, offset, width):
        """Reads a register as the device holds it, whether or not it answers.

        It is needed by the simulator's own look at the device. It is used throughout.

        Args:
            offset: the register's offset.
            width: its width in bytes.

        Returns:
            Its value.
        """
        return int.from_bytes(self.config[offset:offset + width], "little")

    def put(self, offset, width, value):
        """Sets a register, whatever software may change in it.

        It is needed for what the hardware itself changes, such as the link's speed. It is used
        by the simulator's events.

        Args:
            offset: the register's offset.
            width: its width in bytes.
            value: its new value.
        """
        self.config[offset:offset + width] = value.to_bytes(width, "little")

    def name(self, offset, width):
        """Names a register in setpci's notation, such as CAP_EXP+30.w.

        A register in neither capability, and neither VENDOR_ID nor COMMAND, is named by its
        offset. It is needed so that the timeline shows each write as setpci names its register,
        and a wider write as another register (H2). It is used for each write of a config file.

        Args:
            offset: the register's offset.
            width: its width in bytes.

        Returns:
            Its name.
        """
        suffix = {1: "b", 2: "w", 4: "l"}.get(width, f"{width}")
        if self.exp is not None and self.exp <= offset < self.exp + 0x40:
            return f"CAP_EXP+{offset - self.exp:02x}.{suffix}"
        if self.l1pm is not None and self.l1pm <= offset < self.l1pm + 0x10:
            return f"ECAP_L1PM+{offset - self.l1pm:02x}.{suffix}"
        return {(0, 2): "VENDOR_ID.w", (4, 2): "COMMAND.w"}.get((offset, width), f"@{offset:03x}.{suffix}")

    def offset_of(self, register):
        """Finds a register given in setpci's notation, such as CAP_EXP+30.w.

        It is needed for the scenario's driver writes, which name their registers so. It is
        used as the driver loads.

        Args:
            register: the register's name, in CAP_EXP or ECAP_L1PM.

        Returns:
            A tuple (offset, width).
        """
        base, _, rest = register.partition("+")
        width = {"b": 1, "w": 2, "l": 4}[rest[-1]]
        start = self.exp if base == "CAP_EXP" else self.l1pm
        return start + int(rest[:-2], 16), width

    def read(self, offset, size):
        """Reads the configuration space as software sees it now.

        A device that doesn't answer reads as all ones, and a link that trains has Link
        Training set. It is needed for every read through the config file. It is used for each
        read, and before and after each write.

        Args:
            offset: where the read starts.
            size: how many bytes it reads.

        Returns:
            The bytes.
        """
        data = bytearray(b"\xff" * len(self.config) if self.dead else self.config)
        if not self.dead and self.exp is not None and time.monotonic() < self.training_until:
            status = self.exp + LINK_STATUS
            data[status:status + 2] = (self.get(status, 2) | LINK_TRAINING).to_bytes(2, "little")
        return bytes(data[offset:offset + size])

    def write(self, offset, data):
        """Writes the configuration space as the hardware takes it.

        Each byte keeps the bits software may not change, and the RW1C bits written as 1 are
        cleared. It is needed for every write through the config file, and for the driver's. It
        is used for each.

        Args:
            offset: where the write starts.
            data: the bytes written.

        Returns:
            Whether it asked a root or downstream port to retrain its link.
        """
        for i, byte in enumerate(data):
            at = offset + i
            mask, clears = self.writable[at], self.clears[at]
            self.config[at] = (self.config[at] & ~mask | byte & mask) & ~(byte & clears) & 0xff
        control = None if self.exp is None else self.exp + LINK_CONTROL
        return (control is not None and offset <= control < offset + len(data) and data[control - offset] & RETRAIN_LINK != 0 and self.type in (ROOT_PORT, DOWNSTREAM))


# ---- the simulator

def libc_call(name, *args):
    """Calls a function of the C library that returns 0 on success.

    It is needed for mount() and umount2(), which Python's os module doesn't have. It is used
    as the simulator starts and ends.

    Args:
        name: the function's name.
        *args: its arguments.

    Raises:
        OSError: the call failed, with its errno.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    if getattr(libc, name)(*args) != 0:
        raise OSError(ctypes.get_errno(), f"{name} failed")


class Simulator:
    """The FUSE server that serves the devices, and the hardware behind them.

    It answers the kernel's requests for MOUNT, keeps each device's registers and
    power/control, does what the hardware does when they are written or the driver loads, and
    sends each event to the timeline.

    Attributes:
        root: the fake system's root.
        work: run.sh's scratch folder.
        served: the fake system's folder that MOUNT serves.
        scenario: the scenario, from ROOT/hardware.json.
        devices: each device, by its folder from the served root: a port, then all that is below
            it, then the next port.
        by_address: each device, by its PCI address.
        inodes: the inode number of each path, from the served root, before the box comes back;
            the same for the same tree run after run, as the lock record keeps one.
        box: the folder of the box's upstream port, or None without a box.
        epoch: how many times the box has come back.
        nodes: the path of each node the kernel knows, by its node number.
        handles: each open file or folder, by its handle number.
        next_handle: the next handle's number.
        refused: the addresses of the devices whose writes the kernel refuses.
        events: what the scenario says to do when something happens, not yet done.
        driver_loaded: whether the NVIDIA driver has loaded.
        log: the socket the timeline's markers go out on.
        stopping: whether the kernel has asked to end, with DESTROY.
    """

    def __init__(self, root, work):
        """Reads the scenario and every device of the fake system.

        It is needed before the simulator can serve. It runs once, as the script starts.

        Args:
            root: the fake system's root.
            work: run.sh's scratch folder.
        """
        self.root, self.work = root, work
        self.served = os.path.join(root, "sys", "devices", "pci0000:00")
        with open(os.path.join(root, "hardware.json"), encoding="utf-8") as f:
            self.scenario = json.load(f)
        self.devices = {}
        for folder, folders, files in os.walk(self.served):
            folders.sort()
            name = os.path.basename(folder)
            if ADDRESS.fullmatch(name) and "config" in files:
                relative = os.path.relpath(folder, self.served)
                with open(os.path.join(folder, "config"), "rb") as f:
                    data = f.read()
                control = None
                control_path = os.path.join(folder, "power", "control")
                if os.path.isfile(control_path) and not os.path.islink(control_path):
                    with open(control_path, "rb") as f:
                        control = f.read()
                self.devices[relative] = Device(name, relative, data, control)
        self.by_address = {device.address: device for device in self.devices.values()}
        self.inodes = {"": 1}
        for folder, folders, files in os.walk(self.served):
            folders.sort()
            for name in sorted(folders + files):
                path = os.path.relpath(os.path.join(folder, name), self.served)
                self.inodes[path] = FIRST_NODE + len(self.inodes) - 1
        box = self.scenario.get("box")
        self.box = next((d.folder for d in self.devices.values() if d.address == box), None)
        self.epoch = 0
        self.nodes = {1: "", CONTROL_NODE: CONTROL}
        self.handles, self.next_handle = {}, 1
        self.refused = set(self.scenario.get("refuse", ()))
        self.events = [dict(event) for event in self.scenario.get("events", ())]
        self.driver_loaded = False
        self.log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.stopping = False

    # -- the timeline

    def mark(self, **event):
        """Sends an event to the timeline, with the time it happened.

        A marker is a datagram to /dev/log of \\x01 and the event as JSON. It is needed so that
        the test sees what the program wrote and what the hardware did among its messages, in
        order. It is used for each write, call, hardware event, hazard and trouble.

        Args:
            **event: the event's members.
        """
        event["t"] = round(time.monotonic(), 6)
        self.log.sendto(("\x01" + json.dumps(event)).encode("ascii"), "/dev/log")

    # -- nodes and paths

    def inode(self, path):
        """Gives a path's inode number, new for a box that came back.

        A path not seen yet gets the next number. It is needed because egpuctl tells a box that
        came back by the new inode number of the GPU's folder (H1). It is used for each look-up,
        each folder's entry and the report at the end.

        Args:
            path: the path, from the served root.

        Returns:
            Its inode number.
        """
        if path not in self.inodes:
            self.inodes[path] = FIRST_NODE + len(self.inodes) - 1
        number = self.inodes[path]
        if self.box is not None and (path == self.box or path.startswith(self.box + "/")):
            number += self.epoch * REPLUGGED
        return number

    def underlying(self, path):
        """Gives where a served path is in the fake system.

        It is needed to serve every file the simulator doesn't play itself. It is used for each
        such file.

        Args:
            path: the path, from the served root.

        Returns:
            The fake system's path.
        """
        return os.path.join(self.served, path) if path else self.served

    def kind(self, path):
        """Tells what a served path is.

        It is needed because a device's config file and power/control are the simulator's own,
        the hub talks to it, and anything else is served as the fake system has it. It is used
        for each open and each look at a file's attributes.

        Args:
            path: the path, from the served root.

        Returns:
            A tuple: ("config", device), ("control", device), ("hub", None) for the hub, or
            ("file", None) for anything else.
        """
        if path == CONTROL:
            return "hub", None
        folder, name = os.path.split(path)
        if name == "config" and folder in self.devices:
            return "config", self.devices[folder]
        device_folder, power = os.path.split(folder)
        device = self.devices.get(device_folder)
        if (power, name) == ("power", "control") and device is not None and device.control is not None:
            return "control", device
        return "file", None

    def attributes(self, node, path):
        """Gives a served path's attributes, as FUSE's struct fuse_attr.

        A config file's and a power/control's size is what the device holds now. It is needed
        for each look-up and each GETATTR. It is used by request() and entry().

        Args:
            node: the path's node number.
            path: the path, from the served root.

        Returns:
            The attributes, packed.

        Raises:
            Refused: the path isn't there.
        """
        what, device = self.kind(path)
        if what == "hub":
            return ATTR.pack(node, 0, 0, 0, 0, 0, 0, 0, 0, stat.S_IFREG | 0o600, 1, 0, 0, 0, 4096, 0)
        try:
            st = os.lstat(self.underlying(path))
        except FileNotFoundError:
            raise Refused(errno.ENOENT) from None
        size = {"config": lambda: len(device.config), "control": lambda: len(device.control)}.get(what, lambda: st.st_size)()
        return ATTR.pack(node, size, 0, int(st.st_atime), int(st.st_mtime), int(st.st_ctime), 0, 0, 0, st.st_mode, st.st_nlink, 0, 0, 0, 4096, 0)

    def entry(self, path):
        """Gives LOOKUP's reply for a path, and remembers its node.

        It is needed so that the kernel can open the path, and look at it, by its node. It is
        used for each look-up.

        Args:
            path: the path, from the served root.

        Returns:
            The reply, packed: the entry and the attributes.
        """
        node = CONTROL_NODE if path == CONTROL else self.inode(path)
        self.nodes[node] = path
        # Nothing is cached, so each look-up asks again and a replugged box shows at once.
        return ENTRY_OUT.pack(node, 0, 0, 0, 0, 0) + self.attributes(node, path)

    # -- FUSE requests

    def request(self, opcode, node, body):
        """Answers one of the kernel's requests.

        It is needed for every request the kernel sends while the file system is mounted. It is
        used by serve() for each request that expects a reply.

        Args:
            opcode: the request's opcode.
            node: the node it is about.
            body: the request after its header.

        Returns:
            The reply after its header.

        Raises:
            Refused: the request fails, with this error.
        """
        path = self.nodes.get(node)
        if path is None and opcode not in (INIT, DESTROY, READ, WRITE, FLUSH, RELEASE, READDIR, RELEASEDIR):
            raise Refused(errno.ENOENT)
        if opcode == INIT:
            _, _, readahead, _ = INIT_IN.unpack_from(body)
            reply = INIT_OUT.pack(FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION, readahead, 0, 0, 0, 4096, 1)
            return reply + bytes(INIT_OUT_SIZE - len(reply))
        if opcode == LOOKUP:
            name = body.split(b"\0", 1)[0].decode("utf-8", "surrogateescape")
            child = CONTROL if path == "" and name == CONTROL else os.path.join(path, name)
            if child != CONTROL and not os.path.lexists(self.underlying(child)):
                raise Refused(errno.ENOENT)
            return self.entry(child)
        if opcode in (GETATTR, SETATTR):
            # A truncation, as open(O_TRUNC) asks for, changes nothing: sysfs ignores it too.
            return ATTR_OUT.pack(0, 0, 0) + self.attributes(node, path)
        if opcode == READLINK:
            try:
                return os.fsencode(os.readlink(self.underlying(path)))
            except OSError as e:
                raise Refused(e.errno) from None
        if opcode == OPEN:
            flags, _ = OPEN_IN.unpack_from(body)
            what, device = self.kind(path)
            handle = {"what": what, "device": device, "path": path, "data": bytearray()}
            if what == "file":
                try:
                    handle["fd"] = os.open(self.underlying(path), flags & os.O_ACCMODE)
                except OSError as e:
                    raise Refused(e.errno) from None
            return OPEN_OUT.pack(self.add_handle(handle), FOPEN_DIRECT_IO, 0)
        if opcode == READ:
            fh, offset, size, *_ = READ_IN.unpack_from(body)
            return self.read(self.handles[fh], offset, size)
        if opcode == WRITE:
            fh, offset, size, *_ = WRITE_IN.unpack_from(body)
            data = body[WRITE_IN.size:WRITE_IN.size + size]
            return WRITE_OUT.pack(self.write(self.handles[fh], offset, data), 0)
        if opcode == FLUSH:
            self.flush(self.handles.get(FH_IN.unpack_from(body)[0]))
            return b""
        if opcode in (RELEASE, RELEASEDIR):
            handle = self.handles.pop(FH_IN.unpack_from(body)[0], None)
            self.flush(handle)
            if handle is not None and "fd" in handle:
                os.close(handle["fd"])
            return b""
        if opcode == OPENDIR:
            names = [CONTROL] if path == "" else []
            try:
                names += sorted(os.listdir(self.underlying(path)))
            except OSError as e:
                raise Refused(e.errno) from None
            return OPEN_OUT.pack(self.add_handle({"what": "dir", "path": path, "names": names}), 0, 0)
        if opcode == READDIR:
            fh, offset, size, *_ = READ_IN.unpack_from(body)
            return self.listing(self.handles[fh], offset, size)
        if opcode == STATFS:
            return STATFS_OUT.pack(0, 0, 0, 0, 0, 4096, 255, 4096, 0)
        if opcode == DESTROY:
            self.stopping = True
            return b""
        raise Refused(errno.ENOSYS)

    def add_handle(self, handle):
        """Keeps an open file or folder under a new handle number.

        It is needed so that the kernel's later requests for it find it. It is used for each
        OPEN and OPENDIR.

        Args:
            handle: what the simulator keeps of it, a dict.

        Returns:
            Its handle number.
        """
        number, self.next_handle = self.next_handle, self.next_handle + 1
        self.handles[number] = handle
        return number

    def listing(self, handle, offset, size):
        """Gives READDIR's reply: a folder's entries, from an offset on, as many as fit.

        An entry gone since the folder was opened is left out. It is needed so that a program
        can list a served folder. It is used for each READDIR.

        Args:
            handle: the open folder.
            offset: the index of the first entry to give.
            size: the most bytes the reply may have.

        Returns:
            The entries, packed.
        """
        reply = b""
        for index in range(offset, len(handle["names"])):
            name = handle["names"][index]
            path = CONTROL if name == CONTROL else os.path.join(handle["path"], name)
            try:
                mode = 0 if name == CONTROL else os.lstat(self.underlying(path)).st_mode
            except FileNotFoundError:
                continue
            kind = DT_DIR if stat.S_ISDIR(mode) else DT_LNK if stat.S_ISLNK(mode) else DT_REG
            encoded = os.fsencode(name)
            entry = DIRENT.pack(CONTROL_NODE if name == CONTROL else self.inode(path), index + 1, len(encoded), kind) + encoded
            entry += bytes(-len(entry) % 8)
            if len(reply) + len(entry) > size:
                break
            reply += entry
        return reply

    def read(self, handle, offset, size):
        """Gives READ's reply: what a read of an open file gives now.

        It is needed for every read of a served file. It is used for each READ.

        Args:
            handle: the open file.
            offset: where the read starts.
            size: how many bytes it reads.

        Returns:
            The bytes read.
        """
        what, device = handle["what"], handle["device"]
        if what == "config":
            return device.read(offset, size)
        if what == "control":
            return device.control[offset:offset + size]
        if what == "hub":
            return b""
        return os.pread(handle["fd"], size, offset)

    def write(self, handle, offset, data):
        """Takes a write of an open file, as the hardware or the kernel would.

        A write to the hub is kept until the file is closed; a power/control takes "on" or
        "auto"; a config file's write goes to its device (write_config()); anything else goes
        to the fake system's file. It is needed for every write of a served file. It is used for
        each WRITE.

        Args:
            handle: the open file.
            offset: where the write starts.
            data: the bytes written.

        Returns:
            How many bytes were written.

        Raises:
            Refused: the write fails, with this error.
        """
        what, device = handle["what"], handle["device"]
        if what == "hub":
            handle["data"] += data
            return len(data)
        if what == "control":
            value = data.removesuffix(b"\n")
            if value not in (b"on", b"auto"):
                raise Refused(errno.EINVAL)
            old, device.control = device.control, value + b"\n"
            self.keep(device)
            self.mark(power=device.address, old=old.decode("ascii", "replace").rstrip("\n"), new=value.decode("ascii"))
            return len(data)
        if what == "config":
            return self.write_config(device, offset, data)
        try:
            return os.pwrite(handle["fd"], data, offset)
        except OSError as e:
            raise Refused(e.errno) from None

    def write_config(self, device, offset, data):
        """Writes a device's registers, and does what the hardware does then.

        The write goes to the timeline with the value before, the value written and what reads
        back; a device whose writes the kernel refuses gives an I/O error. A write of Retrain Link
        retrains the link, and the scenario's events on writes follow. It is needed for every write
        of a register egpuctl makes. It is used for each write of a config file.

        Args:
            device: the device.
            offset: where the write starts.
            data: the bytes written; those past the end are dropped.

        Returns:
            How many bytes were written.

        Raises:
            Refused: the kernel refuses the device's writes.
        """
        data = data[:max(0, len(device.config) - offset)]
        width = len(data)
        register = device.name(offset, width)
        old = int.from_bytes(device.read(offset, width), "little")
        wrote = int.from_bytes(data, "little")
        if device.address in self.refused:
            self.mark(write=device.address, reg=register, old=old, wrote=wrote, width=width, refused=True)
            raise Refused(errno.EIO)
        retrain = False if device.dead else device.write(offset, data)
        now = int.from_bytes(device.read(offset, width), "little")
        self.keep(device)
        self.mark(write=device.address, reg=register, old=old, wrote=wrote, now=now, width=width)
        if retrain:
            self.retrain(device)
        self.happened("write", device.address, register)
        return width

    # -- what the hardware does

    def keep(self, device):
        """Writes what a device holds now to the fake system's files.

        Its config file and its power/control. It is needed so that the test can compare every
        file of the fake system after the run. It is used after each change to a device.

        Args:
            device: the device.
        """
        folder = self.underlying(device.folder)
        with open(os.path.join(folder, "config"), "r+b") as f:
            f.write(device.config)
            f.truncate()
        if device.control is not None:
            with open(os.path.join(folder, "power", "control"), "wb") as f:
                f.write(device.control)

    def below(self, port):
        """Lists the devices on the link below a port: those in its folder.

        It is needed for what a retrain or a lost link does to them. It is used by the link's
        events.

        Args:
            port: the port.

        Returns:
            A list of the devices.
        """
        return [d for d in self.devices.values() if os.path.dirname(d.folder) == port.folder]

    def set_speed(self, port, speed):
        """Shows a speed as the current speed at both ends of the link below a port.

        It is needed for a retrain, and for one the driver makes. It is used by both.

        Args:
            port: the port.
            speed: the speed, as a generation.
        """
        for device in [port, *self.below(port)]:
            if device.exp is not None and not device.dead:
                status = device.exp + LINK_STATUS
                device.put(status, 2, device.get(status, 2) & ~SPEED | speed)
                self.keep(device)

    def link_down(self, port):
        """Takes the link below a port down for good: the devices below no longer answer.

        It is needed for scenarios where the GPU is lost. It is used by a retrain that dies,
        the driver's load and the scenario's "die".

        Args:
            port: the port.
        """
        if port.exp is not None:
            status = port.exp + LINK_STATUS
            port.put(status, 2, port.get(status, 2) & ~DLL_LINK_ACTIVE)
            self.keep(port)
        for device in self.below(port):
            device.dead = True
            device.config[:] = b"\xff" * len(device.config)
            self.keep(device)

    def retrain(self, port):
        """Retrains the link below a port, as the scenario's "retrain" says.

        "trains" (the default): both ends show the lowest of the port's target speed, each end's
        highest speed and the scenario's "train_at"; "dies": the link goes down; "stuck": it
        trains for good; any other, such as "ignores": it stays at the speed it had, as if the
        hardware ignored the lock. A link that trains or stays shows its speed at once, while Link
        Training reads as set for "training_ms". It is needed because the lock takes effect only
        through the retrain. It is used for each write of Retrain Link on a root or downstream
        port.

        Args:
            port: the port.
        """
        mode = self.scenario.get("retrain", "trains")
        below = [d for d in self.below(port) if d.exp is not None and not d.dead]
        if mode == "dies":
            self.link_down(port)
            self.mark(hw=f"{port.address} retrains its link, which goes down: the devices below no longer answer")
            return
        if mode == "stuck":
            port.training_until = float("inf")
            self.mark(hw=f"{port.address} retrains its link, which keeps training")
            return
        port.training_until = time.monotonic() + self.scenario.get("training_ms", 5) / 1000
        speed = port.get(port.exp + LINK_STATUS, 2) & SPEED
        if mode == "trains" and below:
            # Its first function: they share the link
            device = below[0]
            speed = min(port.get(port.exp + LINK_CONTROL_2, 2) & SPEED, port.get(port.exp + LINK_CAPABILITIES, 4) & SPEED, device.get(device.exp + LINK_CAPABILITIES, 4) & SPEED, self.scenario.get("train_at") or SPEED)
        self.set_speed(port, speed)
        how = "trains at" if mode == "trains" else "stays at"
        self.mark(hw=f"{port.address} retrains its link, which {how} Gen{speed}")

    def replug(self):
        """The box drops off the bus and comes back: new folders, its registers as they start.

        It is needed for H1, the box coming back during a run. It is used by the scenario's
        "replug".
        """
        self.epoch += 1
        for device in self.devices.values():
            if device.folder == self.box or device.folder.startswith(self.box + "/"):
                device.config[:] = device.initial
                device.control, device.dead, device.training_until = (device.initial_control, False, 0.0)
                self.keep(device)
        self.mark(hw="the box drops off the bus and comes back: new devices, their registers as they start out")

    def unlocked(self):
        """Lists the devices of the eGPU's link that allow autonomous speed changes.

        The scenario's port and GPU, unless gone, dead or without the PCI Express capability. It
        is needed to see a hazard: the driver loaded while either allows them. It is used as
        the driver loads and as the simulator ends.

        Returns:
            A list of their addresses.
        """
        found = []
        for address in (self.scenario.get("port"), self.scenario.get("gpu")):
            device = self.by_address.get(address)
            if device is None or device.dead or device.exp is None:
                continue
            if not device.get(device.exp + LINK_CONTROL_2, 2) & AUTONOMOUS_SPEED_DISABLE:
                found.append(address)
        return found

    def load_driver(self, module):
        """Does what the NVIDIA driver does as it loads, as the scenario's "driver" says.

        First a hazard for each device of the link that isn't locked; then whichever of these the
        scenario has: the driver's register writes, a retrain at its speed, the link going down;
        then the scenario's events on the load. Other modules do nothing. It is needed for the
        checks after the load, and to catch a load on an unlocked link. It is used when the fake
        modprobe loads a module.

        Args:
            module: the module loaded.
        """
        if module != "nvidia":
            return
        self.driver_loaded = True
        for address in self.unlocked():
            self.mark(hazard=f"the NVIDIA driver loads while {address} allows autonomous speed changes: the computer would reset once rendering starts")
        driver = self.scenario.get("driver", {})
        for address, register, value in driver.get("writes", ()):
            device = self.by_address[address]
            offset, width = device.offset_of(register)
            old = device.get(offset, width)
            device.write(offset, value.to_bytes(width, "little"))
            self.keep(device)
            self.mark(hw=f"the driver writes {address} {register}: {old:0{2 * width}x} -> {device.get(offset, width):0{2 * width}x}")
        port = self.by_address.get(self.scenario.get("port"))
        if driver.get("speed"):
            self.set_speed(port, driver["speed"])
            self.mark(hw=f"the driver retrains the link at Gen{driver['speed']}")
        if driver.get("down"):
            self.link_down(port)
            self.mark(hw="the link goes down as the driver loads: the GPU no longer answers")
        self.happened("driver", module)

    def happened(self, kind, *what):
        """Does what the scenario says to do when something happens.

        Each event has "on", what it waits for, such as {"write": [ADDRESS, REGISTER]} or
        {"call": [NAME, ARG...]}, matched from the start; "count", how many times, 1 by
        default; and "do": "replug", "die", "refuse" its "device", or "signal" the program with
        its "signal", as Ctrl+C sends it. Each is done once. It is needed for the scenarios
        where something happens during the run, such as the box coming back. It is used after
        each call, each driver load and each write of a register that isn't refused.

        Args:
            kind: what happened: "write", "call" or "driver".
            *what: its details: the device and register, the program and its arguments, or the
                module.
        """
        for event in list(self.events):
            when = event["on"]
            if kind not in when or list(when[kind]) != list(what)[:len(when[kind])]:
                continue
            event["seen"] = event.get("seen", 0) + 1
            if event["seen"] < event.get("count", 1):
                continue
            self.events.remove(event)
            action = event["do"]
            if action == "replug":
                self.replug()
            elif action == "die":
                self.link_down(self.by_address[self.scenario["port"]])
                self.mark(hw="the link goes down: the GPU no longer answers")
            elif action == "refuse":
                self.refused.add(event["device"])
                self.mark(hw=f"the kernel refuses {event['device']}'s writes from now on")
            elif action == "signal":
                with open(os.path.join(self.root, "program.pid"), encoding="ascii") as f:
                    group = int(f.read())
                self.mark(hw=f"SIG{event['signal']} to the program, as Ctrl+C sends it")
                os.kill(-group, getattr(signal, "SIG" + event["signal"]))

    def flush(self, handle):
        """Takes what a fake wrote to the hub, once it closes it.

        A call goes to the timeline and to the scenario's events, a driver load to
        load_driver(); anything else is trouble, which fails the test. It is needed because a
        fake tells the simulator through the hub. It is used for each FLUSH and RELEASE.

        Args:
            handle: the open file, or None if it is gone.
        """
        if handle is None or handle["what"] != "hub" or not handle["data"]:
            return
        kind, *fields = handle["data"].decode("utf-8", "surrogateescape").split("\0")
        handle["data"] = bytearray()
        if kind == "call":
            self.mark(call=fields[0], args=fields[1:])
            self.happened("call", *fields)
        elif kind == "driver":
            self.load_driver(fields[0])
        else:
            self.mark(trouble=" ".join(fields) if kind == "trouble" else f"the hub got {kind}")

    # -- running

    def serve(self):
        """Mounts the file system and serves it until SIGTERM, then reports and unmounts it.

        At the end it marks a hazard for each device not locked if the driver loaded, and
        writes ROOT/hardware.out.json: each device's inode number at the start and now. It is
        needed for the whole of the test's command. It runs once, as the script starts.
        """
        os.makedirs(MOUNT, exist_ok=True)
        fuse = os.open("/dev/fuse", os.O_RDWR)
        # allow_other: a program run as another user, in a namespace inside the test's, too
        options = f"fd={fuse},rootmode=40755,user_id=0,group_id=0,default_permissions,allow_other"
        libc_call("mount", b"egpuctl-hardware", MOUNT.encode(), b"fuse", MS_NOSUID | MS_NODEV, options.encode())
        wake_read, wake_write = os.pipe()
        os.set_blocking(wake_write, False)
        signal.set_wakeup_fd(wake_write)
        signal.signal(signal.SIGTERM, lambda *_: None)
        with open(os.path.join(self.work, "hardware.ready"), "w", encoding="ascii"):
            pass
        while not self.stopping:
            ready, _, _ = select.select([fuse, wake_read], [], [])
            if wake_read in ready:
                break
            try:
                data = os.read(fuse, BUFFER)
            except OSError as e:
                # An interrupted request, gone
                if e.errno in (errno.ENOENT, errno.EINTR):
                    continue
                # Unmounted
                if e.errno == errno.ENODEV:
                    break
                raise
            length, opcode, unique, node, *_ = IN_HEADER.unpack_from(data)
            if opcode in NO_REPLY:
                continue
            try:
                reply, error = self.request(opcode, node, data[IN_HEADER.size:length]), 0
            except Refused as refused:
                reply, error = b"", -refused.code
            try:
                os.write(fuse, OUT_HEADER.pack(OUT_HEADER.size + len(reply), error, unique) + reply)
            except OSError as e:
                # Its requester has gone
                if e.errno != errno.ENOENT:
                    raise
        if self.driver_loaded:
            for address in self.unlocked():
                self.mark(hazard=f"the run ends with the NVIDIA driver loaded while {address} allows autonomous speed changes")
        report = {
            "started": {d.address: self.inodes[d.folder] for d in self.devices.values()},
            "inodes": {d.address: self.inode(d.folder) for d in self.devices.values()},
        }
        with open(os.path.join(self.root, "hardware.out.json"), "w", encoding="ascii") as f:
            json.dump(report, f)
        try:
            libc_call("umount2", MOUNT.encode(), MNT_DETACH)
        except OSError:
            # Unmounted already; the namespace ends soon anyway
            pass


def main():
    """Starts the simulator, its errors in ROOT/hardware.err.

    stdin and stdout are /dev/null, so it holds none of the test's. It is needed as the
    script's way in. It runs once, as the script starts.
    """
    root, work = sys.argv[1], sys.argv[2]
    with open(os.path.join(root, "hardware.err"), "a", encoding="utf-8") as errors:
        os.dup2(errors.fileno(), 2)
    devnull = os.open(os.devnull, os.O_RDWR)
    os.dup2(devnull, 0)
    os.dup2(devnull, 1)
    Simulator(root, work).serve()


main()
