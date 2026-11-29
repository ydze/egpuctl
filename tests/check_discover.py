"""check_discover.py EGPU_DRIVER: finding the eGPU (egpu.c) on fake systems, as v4's
discover() does.

Builds fake systems: this laptop with and without the box, other devices in the way, several
GPUs, other ways to connect a GPU, and odd sysfs entries. On each, egpu_driver prints what it
found (the GPU, the port above it, its functions and the PCI path), or stops with v4's
message, which is checked on the terminal, as JSON and in the journal, with the journal's sync.
An ADDRESS stands for --gpu's.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check, finish, result  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AMD, AUDIO, BRIDGE, DISPLAY, GPU, GPU_AUDIO, INTEL, NVIDIA,  # noqa: E402
                     PORT, ROOT_PORT, SWITCH, USB, VGA)

driver = sys.argv[1]
LAPTOP = [GPU, PORT, SWITCH, ROOT_PORT]   # this laptop's PCI path, from the GPU up
THREE_D, SERIAL = 0x030200, 0x0c8000      # PCI classes: a 3D controller, a serial bus (UCSI)

NO_GPU = ("no-gpu",
          "No NVIDIA GPU on the PCI bus. Is the box on, plugged in and authorized? (boltctl list)")


def several(*gpus, more=False):
    listed = " ".join(gpus) + (" ..." if more else "")
    return ("several-gpus",
            f"Several NVIDIA GPUs found ({listed}). Choose one: sudo egpuctl ... --gpu <address>")


def not_found(address):
    return ("gpu-not-found", f"GPU address '{address}' not found")


def found(gpu, port, functions, path):
    """What egpu_driver prints when it finds the GPU"""
    return (f"gpu {gpu}\nport {port}\nfunctions {' '.join(functions)}\n"
            f"path {' '.join(path)}\n").encode()


EGPU = found(GPU, PORT, [GPU, GPU_AUDIO], LAPTOP)   # this laptop's eGPU


def scenario(name, build, address=None, out=None, fails=None):
    """Runs egpu_driver on a fake system that BUILD makes, with ADDRESS for --gpu. Expects OUT,
    as found() makes it, or FAILS: (result code, v4's message)."""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        args = [address] if address else []
        if fails is None:
            check(name, [driver, "text"] + args, 0, out, root=system.root, calls=[])
            return
        code, message = fails
        journal = [f"egpuctl user.err FAIL: {message}"]
        check(name, [driver, "text"] + args, 1, err=f"\n[X] {message}\n".encode(),
              journal=journal, root=system.root, calls=SYNC)
        check(f"{name}, as JSON", [driver, "json"] + args, 1, result(False, code, message),
              journal=journal, root=system.root, calls=SYNC)


def bus_link(system, address):
    """The entry for ADDRESS in /sys/bus/pci/devices"""
    return os.path.join(system.sys, "bus", "pci", "devices", address)


print("== this laptop")
scenario("the box connected", fakesys.laptop, out=EGPU)
scenario("the driver loaded too", lambda s: fakesys.laptop(s, driver=True), out=EGPU)
scenario("--gpu the eGPU", fakesys.laptop, GPU, out=EGPU)
scenario("no box", lambda s: fakesys.laptop(s, box=False), fails=NO_GPU)
scenario("no box, --gpu", lambda s: fakesys.laptop(s, box=False), GPU, fails=not_found(GPU))
scenario("an empty system", lambda s: None, fails=NO_GPU)


def crowded(system, box=True):
    """This laptop with devices that are almost an NVIDIA GPU, and broken entries"""
    fakesys.laptop(system, box=box)
    system.add_device("0000:00:02.0", None, NVIDIA, 0x1aeb, DISPLAY)   # class 0x0380
    system.add_device("0000:00:03.0", None, NVIDIA, 0x1ad6, USB)
    system.add_device("0000:00:04.0", None, AMD, 0x7480, VGA)          # not NVIDIA
    system.add_device("0000:00:05.0", None, NVIDIA, 0x2d04, VGA)
    fakesys.write(os.path.join(bus_link(system, "0000:00:05.0"), "vendor"), "0x10DE\n")
    system.add_device("0000:00:06.0", None, NVIDIA, 0x2d04, VGA)
    os.remove(os.path.join(bus_link(system, "0000:00:06.0"), "class"))
    os.symlink("../../../devices/pci0000:00/0000:00:07.0", bus_link(system, "0000:00:07.0"))
    # A domain above ffff doesn't fit v4's address pattern. v4 counted the GPU anyway, then
    # stopped at it as "not found"; egpuctl doesn't count it.
    system.add_device("10000:01:00.0", None, NVIDIA, 0x2d04, VGA)


print("== other devices: only NVIDIA VGA and 3D controllers count")
scenario("the box among them", crowded, out=EGPU)
scenario("no box among them", lambda s: crowded(s, box=False), fails=NO_GPU)


def two_gpus(system):
    """This laptop with a second GPU, a 3D controller, below another port of the box's switch"""
    fakesys.laptop(system)
    system.add_device("0000:04:00.0", "0000:02:01.0", NVIDIA, 0x2d04, THREE_D)


def seventeen_gpus(system):
    for bus in reversed(range(0x10, 0x21)):
        system.add_device(f"0000:{bus:02x}:00.0", None, NVIDIA, 0x2d04, VGA)


print("== several NVIDIA GPUs: --gpu picks one")
scenario("two GPUs", two_gpus, fails=several(GPU, "0000:04:00.0"))
scenario("two GPUs, --gpu the eGPU", two_gpus, GPU, out=EGPU)
scenario("two GPUs, --gpu the other", two_gpus, "0000:04:00.0",
         out=found("0000:04:00.0", "0000:02:01.0", ["0000:04:00.0"],
                   ["0000:04:00.0", "0000:02:01.0", SWITCH, ROOT_PORT]))
scenario("two GPUs, --gpu neither", two_gpus, "0000:05:00.0", fails=not_found("0000:05:00.0"))
scenario("17 GPUs: the first 16 by address are listed", seventeen_gpus,
         fails=several(*[f"0000:{bus:02x}:00.0" for bus in range(0x10, 0x20)], more=True))

print("== --gpu takes any device on the bus, as v4's EGPU_GPU did")
scenario("--gpu the GPU's audio function", fakesys.laptop, GPU_AUDIO,
         out=found(GPU_AUDIO, PORT, [GPU, GPU_AUDIO], [GPU_AUDIO, PORT, SWITCH, ROOT_PORT]))


def turing(system):
    """A GPU with four functions, as NVIDIA's Turing cards have: VGA, audio, USB, USB-C"""
    fakesys.laptop(system)
    system.add_device("0000:03:00.2", PORT, NVIDIA, 0x1ad8, USB)
    system.add_device("0000:03:00.3", PORT, NVIDIA, 0x1ad9, SERIAL)


def audio_link_dangles(system):
    fakesys.laptop(system)
    os.remove(bus_link(system, GPU_AUDIO))
    os.symlink("../../../devices/pci0000:00/nowhere", bus_link(system, GPU_AUDIO))


print("== the GPU's functions")
scenario("four functions", turing,
         out=found(GPU, PORT, [GPU, GPU_AUDIO, "0000:03:00.2", "0000:03:00.3"], LAPTOP))
scenario("the audio function's link leads nowhere", audio_link_dangles,
         out=found(GPU, PORT, [GPU], LAPTOP))


def daisy_chain(system):
    """The box behind another USB4 device: two switches between the root port and the GPU"""
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport")
    parent = ROOT_PORT
    for bus in range(1, 5):
        system.add_device(f"0000:{bus:02x}:00.0", parent, INTEL, 0x5786, BRIDGE,
                          driver="pcieport")
        parent = f"0000:{bus:02x}:00.0"
    system.add_device("0000:05:00.0", parent, NVIDIA, 0x2d04, VGA)
    system.add_device("0000:05:00.1", parent, NVIDIA, 0x22eb, AUDIO)


def below_root_port(system):
    """A GPU right below a root port, with no switch in between"""
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport")
    system.add_device("0000:01:00.0", ROOT_PORT, NVIDIA, 0x2d04, VGA)


def on_host_bridge(system):
    """A GPU right on the host bridge, with no PCI device above it"""
    system.add_device("0000:00:02.0", None, NVIDIA, 0x2d04, VGA)


print("== other ways to connect a GPU")
scenario("the box behind another USB4 device", daisy_chain,
         out=found("0000:05:00.0", "0000:04:00.0", ["0000:05:00.0", "0000:05:00.1"],
                   ["0000:05:00.0", "0000:04:00.0", "0000:03:00.0", "0000:02:00.0",
                    "0000:01:00.0", ROOT_PORT]))
scenario("a GPU right below the root port", below_root_port,
         out=found("0000:01:00.0", ROOT_PORT, ["0000:01:00.0"], ["0000:01:00.0", ROOT_PORT]))
scenario("a GPU on the host bridge", on_host_bridge,
         fails=("no-port-above-gpu", "Could not find the PCIe port above 0000:00:02.0"))


def gpu_link_dangles(system):
    fakesys.laptop(system, box=False)
    os.symlink("../../../devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/" + GPU,
               bus_link(system, GPU))


def gpu_link_misleads(system):
    """The GPU's entry leads to its audio function's folder, which the kernel never does"""
    fakesys.laptop(system)
    target = os.readlink(bus_link(system, GPU_AUDIO))
    os.remove(bus_link(system, GPU))
    os.symlink(target, bus_link(system, GPU))


print("== odd entries for the GPU in /sys/bus/pci/devices")
scenario("its link leads nowhere", gpu_link_dangles, fails=NO_GPU)
scenario("its link leads nowhere, --gpu", gpu_link_dangles, GPU, fails=not_found(GPU))
scenario("its link leads to another device, --gpu", gpu_link_misleads, GPU,
         fails=("no-gpu-path", f"Cannot resolve the sysfs path of {GPU}"))

finish()
