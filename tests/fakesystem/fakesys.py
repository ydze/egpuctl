"""The fake system the tests run on: the parts of /sys and /proc that egpuctl and v4 read,
laid out like the real kernel's. run.sh mounts it over the real paths.

    system = FakeSystem(folder)       # a system with no PCI devices
    laptop(system, driver=False)      # this laptop with the eGPU connected

Each PCI device has a config file, its configuration space, which egpuctl reads through libpci
(since step 7). The harness grows this with each development step: programs in step 8, the
files prepare and undo change in step 10.
"""
import dataclasses
import os

MARKER = ".egpuctl-fake"   # run.sh checks for it after mounting /sys
CMDLINE = ("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 root=UUID=00000000-0000-0000-0000-000000000000 rw"
           " modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"
           " quiet splash")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(text)


def write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# ---- PCI configuration space, as the kernel gives it to root in
# /sys/bus/pci/devices/ADDRESS/config: 4096 bytes for a PCI Express device, 256 for any other.
# The offsets are written here from the PCI and PCI Express specifications, apart from
# egpuctl's own, so the tests compare two readings of them.

CONFIG_SIZE, COMPATIBLE_SIZE = 0x1000, 0x100
VENDOR_ID, DEVICE_ID, COMMAND, STATUS, CLASS_REVISION, HEADER_TYPE, CAPABILITY_LIST = (
    0x00, 0x02, 0x04, 0x06, 0x08, 0x0e, 0x34)
STATUS_CAP_LIST = 0x0010                       # Status: Capabilities List
CAP_PM, CAP_MSI, CAP_EXP = 0x01, 0x05, 0x10    # capability IDs
EXT_CAP_AER, EXT_CAP_L1PM = 0x0001, 0x001e     # extended capability IDs
# Device/Port Type values
TYPE_ENDPOINT, TYPE_LEGACY_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, TYPE_DOWNSTREAM = 0, 1, 4, 5, 6
# Where a fake device has its capabilities, each pointing to the next: power management, MSI
# and PCI Express, then the extended ones, AER and L1 PM Substates
PM_AT, MSI_AT, EXP_AT, AER_AT, L1PM_AT = 0x40, 0x50, 0x70, 0x100, 0x148


@dataclasses.dataclass
class Pcie:
    """A PCI Express device's link, as its registers hold it. Speeds are generations, 1
    (2.5 GT/s) to 5 (32 GT/s)."""
    type: int                    # PCI Express Capabilities: Device/Port Type
    max_speed: int               # Link Capabilities: Max Link Speed
    max_width: int               #   and Maximum Link Width
    speed: int                   # Link Status: Current Link Speed
    width: int                   #   and Negotiated Link Width
    target: int                  # Link Control 2: Target Link Speed
    autonomous: bool = True      #   False: Hardware Autonomous Speed Disable is set
    aspm: int = 0                # Link Control: ASPM Control, 0 (off) to 3 (L0s and L1)
    dll_reporting: bool = False  # Link Capabilities: Data Link Layer Link Active Reporting
    dll_active: bool = False     # Link Status: Data Link Layer Link Active
    training: bool = False       # Link Status: Link Training
    l1ss: int | None = None      # L1 PM Substates Control 1, or None without that capability
    l1ss_supported: int = 0x1f   # L1 PM Substates Capabilities, which v4 read instead

    def registers(self):
        """The registers egpuctl reads in this device's capabilities, by setpci's names, with
        the capability each lies in, its offset, width and value. A few bits egpuctl ignores
        are set, as real devices have them."""
        regs = {
            "CAP_EXP+02.w": (CAP_EXP, 0x02, 2, 0x0002 | self.type << 4),    # version 2
            "CAP_EXP+0c.l": (CAP_EXP, 0x0c, 4, self.max_speed | self.max_width << 4
                             | 0x0c00                                    # ASPM L0s and L1
                             | (0x00100000 if self.dll_reporting else 0)),
            "CAP_EXP+10.w": (CAP_EXP, 0x10, 2, 0x0040 | self.aspm),         # common clock
            "CAP_EXP+12.w": (CAP_EXP, 0x12, 2, self.speed | self.width << 4
                             | 0x1000                                    # slot clock
                             | (0x0800 if self.training else 0)
                             | (0x2000 if self.dll_active else 0)),
            "CAP_EXP+30.w": (CAP_EXP, 0x30, 2, self.target | (0 if self.autonomous else 0x0020)),
        }
        if self.l1ss is not None:
            regs["ECAP_L1PM+04.l"] = (EXT_CAP_L1PM, 0x04, 4, self.l1ss_supported)
            regs["ECAP_L1PM+08.l"] = (EXT_CAP_L1PM, 0x08, 4, self.l1ss)
        return regs


class Config:
    """A configuration space, as bytes"""

    def __init__(self, size):
        self.data = bytearray(size)

    def put(self, offset, width, value):
        if offset + width > len(self.data):   # a bytearray would grow, and hide the mistake
            raise ValueError(f"{width} bytes at 0x{offset:x} are past the end")
        self.data[offset:offset + width] = value.to_bytes(width, "little")

    def get(self, offset, width):
        return int.from_bytes(self.data[offset:offset + width], "little")


def config_space(vendor, device, class_, pcie=None, exp_at=EXP_AT, l1pm_at=L1PM_AT):
    """The configuration space of a device: the header alone, or for a PCI Express device
    (PCIE) the capabilities too, the PCI Express one at EXP_AT and L1 PM Substates at L1PM_AT"""
    config = Config(CONFIG_SIZE if pcie else COMPATIBLE_SIZE)
    config.put(VENDOR_ID, 2, vendor)
    config.put(DEVICE_ID, 2, device)
    config.put(COMMAND, 2, 0x0006)                           # memory space, bus master
    config.put(CLASS_REVISION, 4, class_ << 8 | 0xa1)        # revision a1
    config.put(HEADER_TYPE, 1, 1 if class_ >> 8 == 0x0604 else 0)   # a bridge, or not
    if pcie is None:
        return config
    config.put(STATUS, 2, STATUS_CAP_LIST)
    config.put(CAPABILITY_LIST, 1, PM_AT)
    config.put(PM_AT, 4, 0x0003 << 16 | MSI_AT << 8 | CAP_PM)     # PM version 3
    config.put(MSI_AT, 2, exp_at << 8 | CAP_MSI)
    config.put(exp_at, 2, CAP_EXP)                                # the last one
    regs = pcie.registers()
    config.put(AER_AT, 4, (l1pm_at if pcie.l1ss is not None else 0) << 20 | 2 << 16
               | EXT_CAP_AER)                                     # AER version 2
    if pcie.l1ss is not None:
        config.put(l1pm_at, 4, 1 << 16 | EXT_CAP_L1PM)            # the last one, version 1
    for capability, offset, width, value in regs.values():
        config.put((exp_at if capability == CAP_EXP else l1pm_at) + offset, width, value)
    return config


class FakeSystem:
    def __init__(self, folder):
        self.root = folder
        self.sys = os.path.join(folder, "sys")
        self.devices = {}   # PCI address -> its folder, relative to sys
        write(os.path.join(self.sys, MARKER), "")
        os.makedirs(os.path.join(self.sys, "bus", "pci", "devices"))
        self.set_cmdline(CMDLINE)
        self.set_lockdown("none")

    def set_cmdline(self, text):
        write(os.path.join(self.root, "proc", "cmdline"), text + "\n")

    def set_lockdown(self, mode):
        """mode: none, integrity or confidentiality, written as the kernel does"""
        levels = " ".join(f"[{m}]" if m == mode else m
                          for m in ("none", "integrity", "confidentiality"))
        write(os.path.join(self.sys, "kernel", "security", "lockdown"), levels + "\n")

    def load_module(self, name, **parameters):
        """A loaded module: /sys/module/NAME, with its parameters (True/False as Y/N)"""
        folder = os.path.join(self.sys, "module", name)
        os.makedirs(folder, exist_ok=True)
        for parameter, value in parameters.items():
            if isinstance(value, bool):
                value = "Y" if value else "N"
            write(os.path.join(folder, "parameters", parameter), f"{value}\n")

    def add_device(self, address, parent, vendor, device, class_, driver=None, power_state="D0",
                   control="auto", pcie=None, config=None):
        """A PCI device below PARENT (a PCI address, or None for a root port on host bridge
        pci0000:00): its folder under /sys/devices, the link in /sys/bus/pci/devices, its
        attributes, its config file, and the driver link if DRIVER is set. The config file
        holds CONFIG, a Config, or else what config_space() makes of the IDs and PCIE."""
        below = self.devices[parent] if parent else os.path.join("devices", "pci0000:00")
        folder = os.path.join(below, address)
        self.devices[address] = folder
        path = os.path.join(self.sys, folder)
        write(os.path.join(path, "vendor"), f"0x{vendor:04x}\n")
        write(os.path.join(path, "device"), f"0x{device:04x}\n")
        write(os.path.join(path, "class"), f"0x{class_:06x}\n")
        write(os.path.join(path, "power_state"), f"{power_state}\n")
        write(os.path.join(path, "power", "control"), f"{control}\n")
        if config is None:
            config = config_space(vendor, device, class_, pcie)
        write_bytes(os.path.join(path, "config"), config.data)
        links = os.path.join(self.sys, "bus", "pci", "devices")
        os.symlink(os.path.relpath(path, links), os.path.join(links, address))
        if driver:
            self.bind(address, driver)

    def config_path(self, address):
        return os.path.join(self.sys, self.devices[address], "config")

    def patch_config(self, address, offset, width, value):
        """Changes WIDTH bytes at OFFSET in the config file of ADDRESS"""
        with open(self.config_path(address), "r+b") as f:
            f.seek(offset)
            f.write(value.to_bytes(width, "little"))

    def set_config(self, address, data):
        """Replaces the config file of ADDRESS with DATA, or removes it if DATA is None"""
        if data is None:
            os.remove(self.config_path(address))
        else:
            write_bytes(self.config_path(address), data)

    def bind(self, address, driver):
        """Binds the device to DRIVER: the link /sys/bus/pci/devices/ADDRESS/driver"""
        drivers = os.path.join(self.sys, "bus", "pci", "drivers", driver)
        os.makedirs(drivers, exist_ok=True)
        path = os.path.join(self.sys, self.devices[address])
        os.symlink(os.path.relpath(drivers, path), os.path.join(path, "driver"))


# PCI classes
BRIDGE, VGA, DISPLAY, AUDIO, USB = 0x060400, 0x030000, 0x038000, 0x040300, 0x0c0330
AMD, INTEL, NVIDIA = 0x1022, 0x8086, 0x10de

# This laptop's eGPU path (sysfs on the user's machine, 2026-11-22): root port 00:01.1, the
# box's switch with its upstream port 01:00.0 and downstream port 02:00.0, the GPU 03:00.0 and
# its audio function 03:00.1.
GPU, GPU_AUDIO, PORT, SWITCH, ROOT_PORT = ("0000:03:00.0", "0000:03:00.1", "0000:02:00.0",
                                           "0000:01:00.0", "0000:00:01.1")


# Its links, as v4 logged them on the user's machine (journalctl -t egpu-linklock, Nov 22):
#   GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))
#   0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes on; ASPM off; no L1 substates
#   0000:03:00.0: target 32GT/s (Gen5), autonomous speed changes on; ASPM off; no L1 substates
#   link 0000:00:01.1 -> 0000:01:00.0: port ASPM off, device ASPM off, no L1 substates
# and after the lock, "target 16GT/s (Gen4), autonomous speed changes OFF" on both. So ASPM is
# off, and no device on the path has L1 PM Substates. Assumed: the widths the devices could
# do, and the link from the root port to the box, a PCIe tunnel through USB4.
TUNNEL = dict(max_speed=1, max_width=1, speed=1, width=1, target=1)
GPU_LINK = dict(max_speed=5, max_width=8, speed=4, width=4)


def laptop(system, box=True, driver=False, clx=False, locked=False):
    """This laptop. BOX: the eGPU box is connected. DRIVER: the NVIDIA driver is loaded and
    bound to the GPU. CLX: thunderbolt's clx parameter (USB4 low-power states). LOCKED: the
    GPU link is locked at Gen4, as v4 leaves it."""
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport",
                      pcie=Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=box, **TUNNEL))
    inside = dict(max_speed=4, max_width=16, speed=4, width=16, target=4)
    system.add_device("0000:00:08.1", None, AMD, 0x14eb, BRIDGE, driver="pcieport",
                      pcie=Pcie(TYPE_ROOT_PORT, **inside))
    system.add_device("0000:63:00.0", "0000:00:08.1", 0x1002, 0x150e, DISPLAY, driver="amdgpu",
                      pcie=Pcie(TYPE_ENDPOINT, **inside))
    system.add_device("0000:63:00.4", "0000:00:08.1", AMD, 0x15b9, USB, driver="xhci_hcd",
                      pcie=Pcie(TYPE_ENDPOINT, **inside))
    system.load_module("thunderbolt", clx=clx)
    if box:
        system.add_device(SWITCH, ROOT_PORT, INTEL, 0x5786, BRIDGE, driver="pcieport",
                          pcie=Pcie(TYPE_UPSTREAM, **TUNNEL))
        for port in (PORT, "0000:02:01.0", "0000:02:02.0", "0000:02:03.0"):
            up = port == PORT   # the other three have nothing below them
            system.add_device(port, SWITCH, INTEL, 0x5786, BRIDGE, driver="pcieport",
                              pcie=Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4,
                                        speed=4 if up else 1, width=4 if up else 0, target=4,
                                        autonomous=not (locked and up), dll_reporting=True,
                                        dll_active=up))
        system.add_device(GPU, PORT, NVIDIA, 0x2d04, VGA,
                          pcie=Pcie(TYPE_ENDPOINT, target=4 if locked else 5,
                                    autonomous=not locked, **GPU_LINK))
        system.add_device(GPU_AUDIO, PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel",
                          pcie=Pcie(TYPE_ENDPOINT, target=5, **GPU_LINK))
    if driver:
        for module in ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"):
            system.load_module(module)
        if box:
            system.bind(GPU, "nvidia")
    return system
