"""The fake system the tests run on: the parts of /sys and /proc that egpuctl and v4 read,
laid out like the real kernel's. run.sh mounts it over the real paths.

    system = FakeSystem(folder)       # a system with no PCI devices
    laptop(system, driver=False)      # this laptop with the eGPU connected

The harness grows this with each development step: PCI config space in step 7, programs in
step 8, the files prepare and undo change in step 10.
"""
import os

MARKER = ".egpuctl-fake"   # run.sh checks for it after mounting /sys
CMDLINE = ("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 root=UUID=00000000-0000-0000-0000-000000000000 rw"
           " modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"
           " quiet splash")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(text)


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
                   control="auto"):
        """A PCI device below PARENT (a PCI address, or None for a root port on host bridge
        pci0000:00): its folder under /sys/devices, the link in /sys/bus/pci/devices, its
        attributes, and the driver link if DRIVER is set."""
        below = self.devices[parent] if parent else os.path.join("devices", "pci0000:00")
        folder = os.path.join(below, address)
        self.devices[address] = folder
        path = os.path.join(self.sys, folder)
        write(os.path.join(path, "vendor"), f"0x{vendor:04x}\n")
        write(os.path.join(path, "device"), f"0x{device:04x}\n")
        write(os.path.join(path, "class"), f"0x{class_:06x}\n")
        write(os.path.join(path, "power_state"), f"{power_state}\n")
        write(os.path.join(path, "power", "control"), f"{control}\n")
        links = os.path.join(self.sys, "bus", "pci", "devices")
        os.symlink(os.path.relpath(path, links), os.path.join(links, address))
        if driver:
            self.bind(address, driver)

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


def laptop(system, box=True, driver=False, clx=False):
    """This laptop. BOX: the eGPU box is connected. DRIVER: the NVIDIA driver is loaded and
    bound to the GPU. CLX: thunderbolt's clx parameter (USB4 low-power states)."""
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport")
    system.add_device("0000:00:08.1", None, AMD, 0x14eb, BRIDGE, driver="pcieport")
    system.add_device("0000:63:00.0", "0000:00:08.1", 0x1002, 0x150e, DISPLAY, driver="amdgpu")
    system.add_device("0000:63:00.4", "0000:00:08.1", AMD, 0x15b9, USB, driver="xhci_hcd")
    system.load_module("thunderbolt", clx=clx)
    if box:
        system.add_device(SWITCH, ROOT_PORT, INTEL, 0x5786, BRIDGE, driver="pcieport")
        for port in (PORT, "0000:02:01.0", "0000:02:02.0", "0000:02:03.0"):
            system.add_device(port, SWITCH, INTEL, 0x5786, BRIDGE, driver="pcieport")
        system.add_device(GPU, PORT, NVIDIA, 0x2d04, VGA)
        system.add_device(GPU_AUDIO, PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel")
    if driver:
        for module in ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"):
            system.load_module(module)
        if box:
            system.bind(GPU, "nvidia")
    return system
