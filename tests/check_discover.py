"""Checks finding the eGPU (egpu.c) on fake systems: the GPU, its port, its functions, its path.

It builds fake systems: the reference with and without the box, other devices in the way, several
GPUs, other ways to connect a GPU, and odd sysfs entries. On each, egpu_driver prints what it found
(the GPU, the port above it, its functions and the PCI path), or stops with egpu_fail()'s message,
which is checked on the terminal, as JSON and in the journal, with the journal's sync. It is needed
because link, clock and status all find the eGPU this way, and if egpuctl took another device for
it, it would lock that device's link; egpu.h says what counts as the eGPU, and egpu_fail() gives
the messages. It runs as CTest's test discover, in every build.

Usage: check_discover.py EGPU_DRIVER

EGPU_DRIVER is the test program built from tests/unit/egpu_driver.c; an argument after its mode
stands for --gpu's ADDRESS. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check, finish, result
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import AMD, AUDIO, BRIDGE, DISPLAY, GPU, GPU_AUDIO, INTEL, NVIDIA, PORT, ROOT_PORT, SWITCH, USB, VGA

# The test program egpu_driver, as CTest gives it.
driver = sys.argv[1]

# The reference's PCI path, from the GPU up.
REFERENCE = [GPU, PORT, SWITCH, ROOT_PORT]

# PCI classes: a 3D controller, and a serial bus (UCSI).
THREE_D, SERIAL = 0x030200, 0x0c8000

# The failure when no NVIDIA GPU is on the bus: (result code, message).
NO_GPU = ("no-gpu", texts.EGPU_NO_GPU)


def several(*gpus, more=False):
    """Gives the failure when several NVIDIA GPUs are on the bus, and --gpu isn't given.

    It is needed because the failure lists the GPUs found, which each check gives. It is used for
    the checks with several GPUs.

    Args:
        *gpus: the GPUs' addresses, as the failure lists them.
        more: whether the failure says there are more than it lists.

    Returns:
        A tuple (result code, message).
    """
    return ("several-gpus", texts.EGPU_SEVERAL_GPUS.format(gpus=" ".join(gpus), more=texts.EGPU_MORE_GPUS if more else ""))


def not_found(address):
    """Gives the failure when --gpu names an address that isn't on the bus.

    It is needed because the failure names the address. It is used for every check of a --gpu
    that isn't there.

    Args:
        address: the address --gpu named.

    Returns:
        A tuple (result code, message).
    """
    return ("gpu-not-found", texts.EGPU_NOT_FOUND.format(address=address))


def found(gpu, port, functions, path):
    """Gives what egpu_driver prints when it finds the GPU.

    It is needed so that each check says what must be found as values, not as egpu_driver's
    lines. It is used for every check where the GPU is found.

    Args:
        gpu: the GPU's address.
        port: the address of the port above it.
        functions: the addresses of the GPU's functions.
        path: the PCI path, from the GPU up to the root port.

    Returns:
        The lines, as bytes.
    """
    return (
        f"gpu {gpu}\n"
        f"port {port}\n"
        f"functions {' '.join(functions)}\n"
        f"path {' '.join(path)}\n"
    ).encode()


# What egpu_driver prints for the reference's eGPU.
EGPU = found(GPU, PORT, [GPU, GPU_AUDIO], REFERENCE)


def scenario(name, build, address=None, out=None, fails=None):
    """Runs egpu_driver on a fake system, and checks what it prints, or how it fails.

    A run that finds the GPU must print what it found, and call no program; one that fails must
    print egpu_fail()'s message on the terminal, then as JSON, and leave it in the journal, with
    the journal's sync. It is needed so that all the cases that find the GPU are checked alike, and
    all that fail. It is used for every case.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        address: the address for --gpu, or None for none.
        out: what egpu_driver must print when it finds the GPU, as found() gives it.
        fails: the failure it must stop with, a tuple (result code, message), or None.
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        args = [address] if address else []
        if fails is None:
            check(name, [driver, "text"] + args, 0, out, root=system.root, calls=[])
            return
        code, message = fails
        journal = [f"egpuctl user.err FAIL: {message}"]
        check(name, [driver, "text"] + args, 1, err=f"\n[X] {message}\n".encode(), journal=journal, root=system.root, calls=SYNC)
        check(f"{name}, as JSON", [driver, "json"] + args, 1, result(False, code, message), journal=journal, root=system.root, calls=SYNC)


def bus_link(system, address):
    """Gives the path of a device's entry in /sys/bus/pci/devices on a fake system.

    It is needed to change or remove an entry, as the odd cases do. It is used by the builders
    below.

    Args:
        system: the FakeSystem.
        address: the device's address.

    Returns:
        The path, in the fake system's folder.
    """
    return os.path.join(system.sys, "bus", "pci", "devices", address)


print("== the reference")
scenario("the box connected", fakesys.reference, out=EGPU)
scenario("the driver loaded too", lambda s: fakesys.reference(s, driver=True), out=EGPU)
scenario("--gpu the eGPU", fakesys.reference, GPU, out=EGPU)
scenario("no box", lambda s: fakesys.reference(s, box=False), fails=NO_GPU)
scenario("no box, --gpu", lambda s: fakesys.reference(s, box=False), GPU, fails=not_found(GPU))
scenario("an empty system", lambda s: None, fails=NO_GPU)


def crowded(system, box=True):
    """Builds the reference with devices that are almost an NVIDIA GPU, and broken entries.

    They are an NVIDIA display controller, an NVIDIA USB controller, an AMD VGA controller, an
    NVIDIA VGA controller with its vendor ID in capitals, one without a class, an entry whose link
    leads nowhere, and one with a domain above ffff. It is needed to show that only NVIDIA's VGA
    and 3D controllers, the two classes egpuctl takes for a GPU, count, and that a broken entry
    doesn't stop the search. It is used with and without the box.

    Args:
        system: the FakeSystem to build on.
        box: whether the box is connected.
    """
    fakesys.reference(system, box=box)
    # Class 0x0380.
    system.add_device("0000:00:02.0", None, NVIDIA, 0x1aeb, DISPLAY)
    system.add_device("0000:00:03.0", None, NVIDIA, 0x1ad6, USB)
    # Not NVIDIA.
    system.add_device("0000:00:04.0", None, AMD, 0x7480, VGA)
    system.add_device("0000:00:05.0", None, NVIDIA, 0x2d04, VGA)
    fakesys.write(os.path.join(bus_link(system, "0000:00:05.0"), "vendor"), "0x10DE\n")
    system.add_device("0000:00:06.0", None, NVIDIA, 0x2d04, VGA)
    os.remove(os.path.join(bus_link(system, "0000:00:06.0"), "class"))
    os.symlink("../../../devices/pci0000:00/0000:00:07.0", bus_link(system, "0000:00:07.0"))
    # A domain above ffff isn't a PCI address as args_is_pci_address() reads one, so the search
    # passes over it, as over any name that isn't an address.
    system.add_device("10000:01:00.0", None, NVIDIA, 0x2d04, VGA)


print("== other devices: only NVIDIA VGA and 3D controllers count")
scenario("the box among them", crowded, out=EGPU)
scenario("no box among them", lambda s: crowded(s, box=False), fails=NO_GPU)


def two_gpus(system):
    """Builds the reference with a second GPU, a 3D controller, below another port of the switch.

    It is needed for the failure with several GPUs, and for --gpu picking either. It is used for
    four cases.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.add_device("0000:04:00.0", "0000:02:01.0", NVIDIA, 0x2d04, THREE_D)


def seventeen_gpus(system):
    """Builds a system of 17 NVIDIA GPUs, on the host bridge, added from the highest address down.

    It is needed to show that the failure lists the first 16 by address, then "...", whatever
    order sysfs gives them in. It is used for one case.

    Args:
        system: the FakeSystem to build on.
    """
    for bus in reversed(range(0x10, 0x21)):
        system.add_device(f"0000:{bus:02x}:00.0", None, NVIDIA, 0x2d04, VGA)


print("== several NVIDIA GPUs: --gpu picks one")
scenario("two GPUs", two_gpus, fails=several(GPU, "0000:04:00.0"))
scenario("two GPUs, --gpu the eGPU", two_gpus, GPU, out=EGPU)
scenario("two GPUs, --gpu the other", two_gpus, "0000:04:00.0", out=found("0000:04:00.0", "0000:02:01.0", ["0000:04:00.0"], ["0000:04:00.0", "0000:02:01.0", SWITCH, ROOT_PORT]))
scenario("two GPUs, --gpu neither", two_gpus, "0000:05:00.0", fails=not_found("0000:05:00.0"))
scenario("17 GPUs: the first 16 by address are listed", seventeen_gpus, fails=several(*[f"0000:{bus:02x}:00.0" for bus in range(0x10, 0x20)], more=True))

print("== --gpu takes any device on the bus, so the user can name a GPU the search wouldn't count")
scenario("--gpu the GPU's audio function", fakesys.reference, GPU_AUDIO, out=found(GPU_AUDIO, PORT, [GPU, GPU_AUDIO], [GPU_AUDIO, PORT, SWITCH, ROOT_PORT]))


def turing(system):
    """Builds the reference with a GPU of four functions, as NVIDIA's Turing cards have.

    They are VGA, audio, USB and USB-C (UCSI). It is needed to show that every function of the
    GPU is found, whatever its class. It is used for one case.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    system.add_device("0000:03:00.2", PORT, NVIDIA, 0x1ad8, USB)
    system.add_device("0000:03:00.3", PORT, NVIDIA, 0x1ad9, SERIAL)


def audio_link_dangles(system):
    """Builds the reference with the audio function's entry a link that leads nowhere.

    It is needed to show that a function whose entry can't be followed is left out, and the GPU
    still found. It is used for one case.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    os.remove(bus_link(system, GPU_AUDIO))
    os.symlink("../../../devices/pci0000:00/nowhere", bus_link(system, GPU_AUDIO))


print("== the GPU's functions")
scenario("four functions", turing, out=found(GPU, PORT, [GPU, GPU_AUDIO, "0000:03:00.2", "0000:03:00.3"], REFERENCE))
scenario("the audio function's link leads nowhere", audio_link_dangles, out=found(GPU, PORT, [GPU], REFERENCE))


def daisy_chain(system):
    """Builds the box behind another USB4 device: two switches between the root port and the GPU.

    It is needed to show that the port found is the one right above the GPU, and the path goes
    all the way up. It is used for one case.

    Args:
        system: the FakeSystem to build on.
    """
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport")
    parent = ROOT_PORT
    for bus in range(1, 5):
        system.add_device(f"0000:{bus:02x}:00.0", parent, INTEL, 0x5786, BRIDGE, driver="pcieport")
        parent = f"0000:{bus:02x}:00.0"
    system.add_device("0000:05:00.0", parent, NVIDIA, 0x2d04, VGA)
    system.add_device("0000:05:00.1", parent, NVIDIA, 0x22eb, AUDIO)


def below_root_port(system):
    """Builds a GPU right below a root port, with no switch in between.

    It is needed to show that the root port is then the port found, which the lock's checks
    refuse later without --force. It is used for one case.

    Args:
        system: the FakeSystem to build on.
    """
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport")
    system.add_device("0000:01:00.0", ROOT_PORT, NVIDIA, 0x2d04, VGA)


def on_host_bridge(system):
    """Builds a GPU right on the host bridge, with no PCI device above it.

    It is needed for the failure when there is no port above the GPU to lock. It is used for one
    case.

    Args:
        system: the FakeSystem to build on.
    """
    system.add_device("0000:00:02.0", None, NVIDIA, 0x2d04, VGA)


print("== other ways to connect a GPU")
scenario("the box behind another USB4 device", daisy_chain, out=found("0000:05:00.0", "0000:04:00.0", ["0000:05:00.0", "0000:05:00.1"], ["0000:05:00.0", "0000:04:00.0", "0000:03:00.0", "0000:02:00.0", "0000:01:00.0", ROOT_PORT]))
scenario("a GPU right below the root port", below_root_port, out=found("0000:01:00.0", ROOT_PORT, ["0000:01:00.0"], ["0000:01:00.0", ROOT_PORT]))
scenario("a GPU on the host bridge", on_host_bridge, fails=("no-port-above-gpu", texts.EGPU_NO_PORT.format(gpu="0000:00:02.0")))


def gpu_link_dangles(system):
    """Builds the reference without the box, but with the GPU entry left, a link to nowhere.

    It is needed to show that a GPU whose entry can't be followed isn't counted, as when the box
    has just gone. It is used with and without --gpu.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system, box=False)
    os.symlink("../../../devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/" + GPU, bus_link(system, GPU))


def gpu_link_misleads(system):
    """Builds the reference with the GPU's entry leading to its audio function's folder.

    The kernel never does that. It is needed to show that a path that doesn't end in the GPU's
    own address stops egpuctl, rather than have it lock another device's link. It is used for
    one case.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system)
    target = os.readlink(bus_link(system, GPU_AUDIO))
    os.remove(bus_link(system, GPU))
    os.symlink(target, bus_link(system, GPU))


print("== odd entries for the GPU in /sys/bus/pci/devices")
scenario("its link leads nowhere", gpu_link_dangles, fails=NO_GPU)
scenario("its link leads nowhere, --gpu", gpu_link_dangles, GPU, fails=not_found(GPU))
scenario("its link leads to another device, --gpu", gpu_link_misleads, GPU, fails=("no-gpu-path", texts.EGPU_NO_PATH.format(gpu=GPU)))

finish()
