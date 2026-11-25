"""hardware.py ROOT WORK: the eGPU's hardware, simulated for the comparison harness
(check_harness.py).

run.sh starts it inside the test's namespace, once the fakes are mounted, when the fake system
has ROOT/hardware.json, the scenario (fakesys.py, FakeSystem.simulate()). It serves the fake
/sys/devices/pci0000:00 through FUSE, mounted over that real path, so whatever reads or writes a
device's registers or its power/control there talks to it: v4's fake setpci and egpuctl through
libpci alike. Every other file there is served as the fake system has it.

As the hardware would:
  - A register keeps only the bits software may change. Retrain Link reads as 0; Link Status
    and the L1 PM Substates Capabilities register can't be written; power/control takes "on"
    or "auto".
  - Retrain Link on a root or downstream port retrains its link: both ends then show the lowest
    of the port's target speed and the two highest speeds, or as the scenario says, the speed
    it had (the hardware ignores the lock), or a link that keeps training, or one that goes
    down for good, the GPU no longer answering.
  - The kernel can refuse a device's writes: an I/O error.
  - A box that drops off the bus and comes back has new sysfs folders, so new inode numbers,
    and its devices' registers and power/control as they start out.
  - When the NVIDIA driver loads (the fake modprobe says so), the driver may change registers.
    If the link isn't locked then, Link Control 2 of the port or the GPU allowing autonomous
    speed changes, the laptop would reset once rendering starts: a hazard. The same at the end,
    if the driver loaded.
Each write, each program a fake stands in for (program.sh says so) and each hardware event goes
to /dev/log as a marker between the program's own messages: a datagram of \\x01 and a JSON
object. So the test sees one timeline of what the program said, ran and wrote, in order.

The fakes talk to it through /sys/devices/pci0000:00/.egpuctl-hardware: what one open of it
writes, fields with a NUL byte between them, counts when it is closed.
  call NAME ARG...       a fake program starts
  setpci SLOT OPERATION  v4's fake setpci is about to write
  driver MODULE          the fake modprobe loads MODULE
  trouble TEXT           a fake was asked for more than it can do: the test fails on it

On SIGTERM it checks the lock once more, writes ROOT/hardware.out.json, the inode numbers the
device folders have, and ends. Its own errors go to ROOT/hardware.err.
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

ADDRESS = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
MOUNT = "/sys/devices/pci0000:00"
CONTROL = ".egpuctl-hardware"
CONTROL_NODE = 2          # FUSE's root is node 1
FIRST_NODE = 3
REPLUGGED = 1 << 20       # added to the inode numbers in a box for each time it comes back
MS_NOSUID, MS_NODEV, MNT_DETACH = 0x2, 0x4, 0x2

# ---- the kernel's FUSE protocol (linux/fuse.h), version 7.31

FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION = 7, 31
LOOKUP, FORGET, GETATTR, SETATTR, READLINK = 1, 2, 3, 4, 5
OPEN, READ, WRITE, STATFS, RELEASE = 14, 15, 16, 17, 18
FLUSH, INIT, OPENDIR, READDIR, RELEASEDIR = 25, 26, 27, 28, 29
INTERRUPT, DESTROY, BATCH_FORGET = 36, 38, 42
NO_REPLY = {FORGET, INTERRUPT, BATCH_FORGET}
IN_HEADER = struct.Struct("<IIQQIIII")      # len, opcode, unique, nodeid, uid, gid, pid, padding
OUT_HEADER = struct.Struct("<IiQ")          # len, error, unique
# ino, size, blocks, atime, mtime, ctime, their nanoseconds, mode, nlink, uid, gid, rdev, blksize,
# flags
ATTR = struct.Struct("<QQQQQQIIIIIIIIII")
ENTRY_OUT = struct.Struct("<QQQQII")        # nodeid, generation, entry_valid, attr_valid, ns; attr
ATTR_OUT = struct.Struct("<QII")            # attr_valid, ns, dummy; then the attributes
OPEN_IN = struct.Struct("<II")              # flags, open_flags
OPEN_OUT = struct.Struct("<QIi")            # fh, open_flags, padding
READ_IN = struct.Struct("<QQIIQII")         # fh, offset, size, read_flags, lock_owner, flags, pad
WRITE_IN = struct.Struct("<QQIIQII")        # the same, then the data
WRITE_OUT = struct.Struct("<II")            # size, padding
FH_IN = struct.Struct("<Q")                 # the start of release_in and flush_in: fh
SETATTR_IN = struct.Struct("<IIQQ")         # valid, padding, fh, size, and more
INIT_IN = struct.Struct("<IIII")            # major, minor, max_readahead, flags
INIT_OUT = struct.Struct("<IIIIHHII")       # then zeros, to 64 bytes
INIT_OUT_SIZE = 64
STATFS_OUT = struct.Struct("<QQQQQIIII24x")
DIRENT = struct.Struct("<QQII")             # ino, off, namelen, type; then the name, to 8 bytes
FOPEN_DIRECT_IO = 1                         # every read and write comes here, none cached
FATTR_SIZE = 1 << 3
BUFFER = 1 << 20
DT_DIR, DT_REG, DT_LNK = 4, 8, 10


class Refused(Exception):
    """A request answered with an error"""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Stop(Exception):
    pass


# ---- a PCI device's configuration space, as the hardware keeps it

CAP_EXP, EXT_CAP_L1PM = 0x10, 0x001e
ROOT_PORT, DOWNSTREAM = 4, 6
# In the PCI Express capability
LINK_CAPABILITIES, LINK_CONTROL, LINK_STATUS, LINK_CONTROL_2 = 0x0c, 0x10, 0x12, 0x30
SPEED = 0xf   # the speed field of each: max, target or current speed, as a generation
L1PM_CAPABILITIES, L1PM_CONTROL_1 = 0x04, 0x08                 # in L1 PM Substates
RETRAIN_LINK = 0x0020
LINK_TRAINING, DLL_LINK_ACTIVE = 0x0800, 0x2000
AUTONOMOUS_SPEED_DISABLE = 0x0020


def capabilities(data):
    """Where the PCI Express and the L1 PM Substates capabilities are, or None, found as libpci
    finds them"""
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
    """One PCI device: its registers, what software may change in them, and its power/control"""

    def __init__(self, address, folder, data, control):
        self.address, self.folder = address, folder
        self.initial, self.config = bytes(data), bytearray(data)
        self.initial_control, self.control = control, control
        self.exp, self.l1pm = capabilities(data)
        self.type = (self.get(self.exp + 2, 2) >> 4 & 0xf) if self.exp is not None else None
        self.dead = False                 # it doesn't answer: every read gives all ones
        self.training_until = 0.0         # Link Training reads as set until then
        # Bits software may change, and bits it clears by writing a 1 (RW1C)
        self.writable, self.clears = bytearray(len(data)), bytearray(len(data))
        self.allow(0x04, 2, 0x07ff)                                # Command
        if self.exp is not None:
            self.allow(self.exp + 0x08, 2, 0xffff)                 # Device Control
            self.allow(self.exp + LINK_CONTROL, 2, 0x0fdf)         # all but Retrain Link
            self.allow(self.exp + LINK_STATUS, 2, 0xc000, rw1c=True)
            self.allow(self.exp + 0x28, 2, 0xffff)                 # Device Control 2
            self.allow(self.exp + LINK_CONTROL_2, 2, 0xffff)
        if self.l1pm is not None:
            self.allow(self.l1pm + L1PM_CONTROL_1, 4, 0xffffffff)
            self.allow(self.l1pm + 0x0c, 4, 0x000000ff)            # L1 PM Substates Control 2

    def allow(self, offset, width, bits, rw1c=False):
        if offset + width <= len(self.config):
            (self.clears if rw1c else self.writable)[offset:offset + width] = \
                bits.to_bytes(width, "little")

    def get(self, offset, width):
        return int.from_bytes(self.config[offset:offset + width], "little")

    def put(self, offset, width, value):
        self.config[offset:offset + width] = value.to_bytes(width, "little")

    def name(self, offset, width):
        """The register at OFFSET, WIDTH bytes wide, in setpci's notation"""
        suffix = {1: "b", 2: "w", 4: "l"}.get(width, f"{width}")
        if self.exp is not None and self.exp <= offset < self.exp + 0x40:
            return f"CAP_EXP+{offset - self.exp:02x}.{suffix}"
        if self.l1pm is not None and self.l1pm <= offset < self.l1pm + 0x10:
            return f"ECAP_L1PM+{offset - self.l1pm:02x}.{suffix}"
        return {(0, 2): "VENDOR_ID.w", (4, 2): "COMMAND.w"}.get((offset, width),
                                                                  f"@{offset:03x}.{suffix}")

    def offset_of(self, register):
        """Where REGISTER, in setpci's notation such as CAP_EXP+30.w, is, and its width"""
        base, _, rest = register.partition("+")
        width = {"b": 1, "w": 2, "l": 4}[rest[-1]]
        start = self.exp if base == "CAP_EXP" else self.l1pm
        return start + int(rest[:-2], 16), width

    def read(self, offset, size):
        """What a read of SIZE bytes at OFFSET gives now"""
        data = bytearray(b"\xff" * len(self.config) if self.dead else self.config)
        if not self.dead and self.exp is not None and time.monotonic() < self.training_until:
            status = self.exp + LINK_STATUS
            data[status:status + 2] = (self.get(status, 2) | LINK_TRAINING).to_bytes(2, "little")
        return bytes(data[offset:offset + size])

    def write(self, offset, data):
        """A write of DATA at OFFSET, with what software may change in the bytes it covers. Gives
        whether it asked for Retrain Link."""
        for i, byte in enumerate(data):
            at = offset + i
            mask, clears = self.writable[at], self.clears[at]
            self.config[at] = (self.config[at] & ~mask | byte & mask) & ~(byte & clears) & 0xff
        control = None if self.exp is None else self.exp + LINK_CONTROL
        return (control is not None and offset <= control < offset + len(data)
                and data[control - offset] & RETRAIN_LINK != 0 and self.type in (ROOT_PORT,
                                                                                 DOWNSTREAM))


# ---- the simulator

def libc_call(name, *args):
    libc = ctypes.CDLL(None, use_errno=True)
    if getattr(libc, name)(*args) != 0:
        raise OSError(ctypes.get_errno(), f"{name} failed")


class Simulator:
    def __init__(self, root, work):
        self.root, self.work = root, work
        self.served = os.path.join(root, "sys", "devices", "pci0000:00")
        with open(os.path.join(root, "hardware.json"), encoding="utf-8") as f:
            self.scenario = json.load(f)
        self.devices = {}              # folder, from the served root -> Device, in address order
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
        # Inode numbers: the same for the same tree, run after run, as the record keeps one
        self.inodes = {"": 1}
        for folder, folders, files in os.walk(self.served):
            folders.sort()
            for name in sorted(folders + files):
                path = os.path.relpath(os.path.join(folder, name), self.served)
                self.inodes[path] = FIRST_NODE + len(self.inodes) - 1
        box = self.scenario.get("box")
        self.box = next((d.folder for d in self.devices.values() if d.address == box), None)
        self.epoch = 0                 # times the box came back
        self.nodes = {1: "", CONTROL_NODE: CONTROL}
        self.handles, self.next_handle = {}, 1
        self.refused = set(self.scenario.get("refuse", ()))
        self.events = [dict(event) for event in self.scenario.get("events", ())]
        self.driver_loaded = False
        self.log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.stopping = False

    # -- the timeline

    def mark(self, **event):
        event["t"] = round(time.monotonic(), 6)
        self.log.sendto(("\x01" + json.dumps(event)).encode("ascii"), "/dev/log")

    # -- nodes and paths

    def inode(self, path):
        if path not in self.inodes:
            self.inodes[path] = FIRST_NODE + len(self.inodes) - 1
        number = self.inodes[path]
        if self.box is not None and (path == self.box or path.startswith(self.box + "/")):
            number += self.epoch * REPLUGGED
        return number

    def underlying(self, path):
        return os.path.join(self.served, path) if path else self.served

    def kind(self, path):
        """What PATH is: ("config", device), ("control", device), ("hub", None) for the file
        the fakes write to, or ("file", None) for anything served as the fake system has it"""
        if path == CONTROL:
            return "hub", None
        folder, name = os.path.split(path)
        if name == "config" and folder in self.devices:
            return "config", self.devices[folder]
        device_folder, power = os.path.split(folder)
        device = self.devices.get(device_folder)
        if (power, name) == ("power", "control") and device is not None \
                and device.control is not None:
            return "control", device
        return "file", None

    def attributes(self, node, path):
        what, device = self.kind(path)
        if what == "hub":
            return ATTR.pack(node, 0, 0, 0, 0, 0, 0, 0, 0, stat.S_IFREG | 0o600, 1, 0, 0, 0, 4096,
                             0)
        try:
            st = os.lstat(self.underlying(path))
        except FileNotFoundError:
            raise Refused(errno.ENOENT) from None
        size = {"config": lambda: len(device.config),
                "control": lambda: len(device.control)}.get(what, lambda: st.st_size)()
        return ATTR.pack(node, size, 0, int(st.st_atime), int(st.st_mtime), int(st.st_ctime),
                         0, 0, 0, st.st_mode, st.st_nlink, 0, 0, 0, 4096, 0)

    def entry(self, path):
        node = CONTROL_NODE if path == CONTROL else self.inode(path)
        self.nodes[node] = path
        # Nothing is cached, so each look-up asks again and a replugged box shows at once.
        return ENTRY_OUT.pack(node, 0, 0, 0, 0, 0) + self.attributes(node, path)

    # -- FUSE requests

    def request(self, opcode, node, body):
        path = self.nodes.get(node)
        if path is None and opcode not in (INIT, DESTROY, READ, WRITE, FLUSH, RELEASE,
                                           READDIR, RELEASEDIR):
            raise Refused(errno.ENOENT)
        if opcode == INIT:
            _, _, readahead, _ = INIT_IN.unpack_from(body)
            reply = INIT_OUT.pack(FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION, readahead, 0,
                                  0, 0, 4096, 1)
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
            return OPEN_OUT.pack(self.add_handle({"what": "dir", "path": path, "names": names}),
                                 0, 0)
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
        number, self.next_handle = self.next_handle, self.next_handle + 1
        self.handles[number] = handle
        return number

    def listing(self, handle, offset, size):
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
            entry = DIRENT.pack(CONTROL_NODE if name == CONTROL else self.inode(path), index + 1,
                                len(encoded), kind) + encoded
            entry += bytes(-len(entry) % 8)
            if len(reply) + len(entry) > size:
                break
            reply += entry
        return reply

    def read(self, handle, offset, size):
        what, device = handle["what"], handle["device"]
        if what == "config":
            return device.read(offset, size)
        if what == "control":
            return device.control[offset:offset + size]
        if what == "hub":
            return b""
        return os.pread(handle["fd"], size, offset)

    def write(self, handle, offset, data):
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
            self.mark(power=device.address, old=old.decode("ascii", "replace").rstrip("\n"),
                      new=value.decode("ascii"))
            return len(data)
        if what == "config":
            return self.write_config(device, offset, data)
        try:
            return os.pwrite(handle["fd"], data, offset)
        except OSError as e:
            raise Refused(e.errno) from None

    def write_config(self, device, offset, data):
        data = data[:max(0, len(device.config) - offset)]
        width = len(data)
        register = device.name(offset, width)
        old = int.from_bytes(device.read(offset, width), "little")
        wrote = int.from_bytes(data, "little")
        if device.address in self.refused:
            self.mark(write=device.address, reg=register, old=old, wrote=wrote, width=width,
                      refused=True)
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
        """The fake system's files hold what the device holds now"""
        folder = self.underlying(device.folder)
        with open(os.path.join(folder, "config"), "r+b") as f:
            f.write(device.config)
            f.truncate()
        if device.control is not None:
            with open(os.path.join(folder, "power", "control"), "wb") as f:
                f.write(device.control)

    def below(self, port):
        """The devices on the link below PORT: its folder's devices"""
        return [d for d in self.devices.values() if os.path.dirname(d.folder) == port.folder]

    def set_speed(self, port, speed):
        """Both ends of the link below PORT show SPEED as its current speed"""
        for device in [port, *self.below(port)]:
            if device.exp is not None and not device.dead:
                status = device.exp + LINK_STATUS
                device.put(status, 2, device.get(status, 2) & ~SPEED | speed)
                self.keep(device)

    def link_down(self, port):
        """The link below PORT goes down for good: the devices below no longer answer"""
        if port.exp is not None:
            status = port.exp + LINK_STATUS
            port.put(status, 2, port.get(status, 2) & ~DLL_LINK_ACTIVE)
            self.keep(port)
        for device in self.below(port):
            device.dead = True
            device.config[:] = b"\xff" * len(device.config)
            self.keep(device)

    def retrain(self, port):
        mode = self.scenario.get("retrain", "trains")
        below = [d for d in self.below(port) if d.exp is not None and not d.dead]
        if mode == "dies":
            self.link_down(port)
            self.mark(hw=f"{port.address} retrains its link, which goes down: the devices "
                         "below no longer answer")
            return
        if mode == "stuck":
            port.training_until = float("inf")
            self.mark(hw=f"{port.address} retrains its link, which keeps training")
            return
        port.training_until = time.monotonic() + self.scenario.get("training_ms", 5) / 1000
        speed = port.get(port.exp + LINK_STATUS, 2) & SPEED
        if mode == "trains" and below:
            device = below[0]   # its first function: they share the link
            speed = min(port.get(port.exp + LINK_CONTROL_2, 2) & SPEED,
                        port.get(port.exp + LINK_CAPABILITIES, 4) & SPEED,
                        device.get(device.exp + LINK_CAPABILITIES, 4) & SPEED,
                        self.scenario.get("train_at") or SPEED)
        self.set_speed(port, speed)
        how = "trains at" if mode == "trains" else "stays at"
        self.mark(hw=f"{port.address} retrains its link, which {how} Gen{speed}")

    def replug(self):
        """The box drops off the bus and comes back: new folders, its registers as they start"""
        self.epoch += 1
        for device in self.devices.values():
            if device.folder == self.box or device.folder.startswith(self.box + "/"):
                device.config[:] = device.initial
                device.control, device.dead, device.training_until = (device.initial_control,
                                                                       False, 0.0)
                self.keep(device)
        self.mark(hw="the box drops off the bus and comes back: new devices, their registers as "
                     "they start out")

    def unlocked(self):
        """The devices of the eGPU's link whose Link Control 2 allows autonomous speed changes"""
        found = []
        for address in (self.scenario.get("port"), self.scenario.get("gpu")):
            device = self.by_address.get(address)
            if device is None or device.dead or device.exp is None:
                continue
            if not device.get(device.exp + LINK_CONTROL_2, 2) & AUTONOMOUS_SPEED_DISABLE:
                found.append(address)
        return found

    def load_driver(self, module):
        if module != "nvidia":
            return
        self.driver_loaded = True
        for address in self.unlocked():
            self.mark(hazard=f"the NVIDIA driver loads while {address} allows autonomous speed "
                             "changes: the laptop would reset once rendering starts")
        driver = self.scenario.get("driver", {})
        for address, register, value in driver.get("writes", ()):
            device = self.by_address[address]
            offset, width = device.offset_of(register)
            old = device.get(offset, width)
            device.write(offset, value.to_bytes(width, "little"))
            self.keep(device)
            self.mark(hw=f"the driver writes {address} {register}: {old:0{2 * width}x} -> "
                         f"{device.get(offset, width):0{2 * width}x}")
        port = self.by_address.get(self.scenario.get("port"))
        if driver.get("speed"):
            self.set_speed(port, driver["speed"])
            self.mark(hw=f"the driver retrains the link at Gen{driver['speed']}")
        if driver.get("down"):
            self.link_down(port)
            self.mark(hw="the link goes down as the driver loads: the GPU no longer answers")
        self.happened("driver", module)

    def happened(self, kind, *what):
        """Does what the scenario says to do when KIND (write, call, driver) happens"""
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
        """What a fake wrote to the hub, once it closes it"""
        if handle is None or handle["what"] != "hub" or not handle["data"]:
            return
        kind, *fields = handle["data"].decode("utf-8", "surrogateescape").split("\0")
        handle["data"] = bytearray()
        if kind == "call":
            self.mark(call=fields[0], args=fields[1:])
            self.happened("call", *fields)
        elif kind == "setpci":
            self.mark(setpci=fields[0], op=fields[1])
        elif kind == "driver":
            self.load_driver(fields[0])
        else:
            self.mark(trouble=" ".join(fields) if kind == "trouble" else f"the hub got {kind}")

    # -- running

    def serve(self):
        os.makedirs(MOUNT, exist_ok=True)
        fuse = os.open("/dev/fuse", os.O_RDWR)
        # allow_other: a program run as another user, in a namespace inside the test's, too
        options = (f"fd={fuse},rootmode=40755,user_id=0,group_id=0,default_permissions,"
                   "allow_other")
        libc_call("mount", b"egpuctl-hardware", MOUNT.encode(), b"fuse", MS_NOSUID | MS_NODEV,
                  options.encode())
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
                if e.errno in (errno.ENOENT, errno.EINTR):   # an interrupted request, gone
                    continue
                if e.errno == errno.ENODEV:                  # unmounted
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
                os.write(fuse, OUT_HEADER.pack(OUT_HEADER.size + len(reply), error, unique)
                         + reply)
            except OSError as e:
                if e.errno != errno.ENOENT:                  # its requester has gone
                    raise
        if self.driver_loaded:
            for address in self.unlocked():
                self.mark(hazard=f"the run ends with the NVIDIA driver loaded while {address} "
                                 "allows autonomous speed changes")
        report = {"started": {d.address: self.inodes[d.folder] for d in self.devices.values()},
                  "inodes": {d.address: self.inode(d.folder) for d in self.devices.values()}}
        with open(os.path.join(self.root, "hardware.out.json"), "w", encoding="ascii") as f:
            json.dump(report, f)
        try:
            libc_call("umount2", MOUNT.encode(), MNT_DETACH)
        except OSError:
            pass   # unmounted already; the namespace ends soon anyway


def main():
    root, work = sys.argv[1], sys.argv[2]
    with open(os.path.join(root, "hardware.err"), "a", encoding="utf-8") as errors:
        os.dup2(errors.fileno(), 2)
    devnull = os.open(os.devnull, os.O_RDWR)
    os.dup2(devnull, 0)
    os.dup2(devnull, 1)
    Simulator(root, work).serve()


main()
