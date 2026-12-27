"""Checks sysfs.c reading the reference's fake system through the real paths, as egpuctl does.

It builds the reference in a few states, runs sysfs_driver on it, and checks every kind of
value egpuctl reads with sysfs.c: PCI ids and classes, through the links in /sys/bus/pci/devices
and once through the device's own folder in /sys/devices, the power state and runtime power
management, driver links, loaded modules, thunderbolt's clx, kernel lockdown and the kernel
command line. It also checks the fake modprobe's --show-depends against what the user's
computer's modprobe printed. It is needed because the other checks run egpuctl on the fake
system, and they are worth only as much as the fake is like the user's computer. It also shows
that the tests see the fake alone: the driver isn't loaded there, even while it is on the user's
computer. It runs as CTest's test fakesys, in every build.

Usage: check_fakesys.py SYSFS_DRIVER

SYSFS_DRIVER is the test program built from tests/unit/sysfs_driver.c. It prints one line per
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
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import GPU, GPU_AUDIO, PORT, ROOT_PORT

# The test program sysfs_driver, as CTest gives it.
driver = sys.argv[1]

# The folder of the PCI devices' links, which egpuctl reads them through.
devices = "/sys/bus/pci/devices"


def scenario(name, build, queries):
    """Builds a fake system, runs sysfs_driver on it with the queries, and checks what it prints.

    sysfs_driver must exit with 0, print nothing on stderr, log nothing and run no program. It is
    needed so that each state of the fake system is checked in one run. It is used once for each
    state.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        queries: tuples (query, path, the line sysfs_driver must print).
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        command = [driver]
        for query, path, _ in queries:
            command += [query, path]
        rc, out, err, journal, calls = run(command, system.root)
    lines = out.decode("ascii", "replace").splitlines()
    wrong = [f"{q} {p}: got {g!r}, want {w!r}" for (q, p, w), g in zip(queries, lines + [None] * len(queries)) if g != w]
    if rc != 0 or err or journal or calls or wrong:
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}"] + wrong))
    else:
        ok(f"{name}: {len(queries)} values as expected")


print("== the reference, the box connected and settled, the driver not loaded")
# What sysfs.c reads on the reference, the box connected and settled, the driver not loaded:
# (query, path, the line sysfs_driver prints).
READY_TO_LOCK = [
    ("hex16", f"{devices}/{GPU}/vendor", "ok 0x10de"),
    ("hex16", f"{devices}/{GPU}/device", "ok 0x2d04"),
    ("hex24", f"{devices}/{GPU}/class", "ok 0x030000"),
    ("hex24", f"{devices}/{GPU_AUDIO}/class", "ok 0x040300"),
    ("hex16", f"{devices}/0000:63:00.0/vendor", "ok 0x1002"),
    ("hex24", f"{devices}/0000:63:00.0/class", "ok 0x038000"),
    ("hex24", f"{devices}/{PORT}/class", "ok 0x060400"),
    ("hex16", f"{devices}/0000:04:00.0/vendor", "missing"),
    ("read", f"{devices}/{GPU}/power_state", "ok D0"),
    ("read", f"{devices}/{GPU}/power/control", "ok auto"),
    ("kind", f"{devices}/{GPU}", "link"),
    ("kind-follow", f"{devices}/{GPU}", "directory"),
    ("kind", f"{devices}/{GPU}/driver", "absent"),
    ("kind", f"{devices}/{GPU_AUDIO}/driver", "link"),
    ("link-name", f"{devices}/{GPU_AUDIO}/driver", "ok snd_hda_intel"),
    ("link-name", f"{devices}/{PORT}/driver", "ok pcieport"),
    ("hex16", f"/sys/devices/pci0000:00/{ROOT_PORT}/0000:01:00.0/{PORT}/{GPU}/vendor", "ok 0x10de"),
    ("kind", "/sys/module/nvidia", "absent"),
    ("kind", "/sys/module/thunderbolt", "directory"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "ok N"),
    ("lockdown", "/sys/kernel/security/lockdown", "ok allows"),
    ("read", "/sys/kernel/security/lockdown", "ok [none] integrity confidentiality"),
    ("read", "/proc/cmdline", "ok " + fakesys.CMDLINE),
    # The real /sys has it; the fake doesn't.
    ("kind", "/sys/class", "absent"),
]
scenario("ready to lock", lambda s: fakesys.reference(s), READY_TO_LOCK)

print("== the driver loaded and bound to the GPU")
# What it reads with the driver loaded and bound to the GPU.
LOCKED = [
    ("kind", "/sys/module/nvidia", "directory"),
    ("kind", "/sys/module/nvidia_uvm", "directory"),
    ("kind", f"{devices}/{GPU}/driver", "link"),
    ("link-name", f"{devices}/{GPU}/driver", "ok nvidia"),
]
scenario("the driver loaded", lambda s: fakesys.reference(s, driver=True), LOCKED)

print("== no box")
# What it reads without the box.
NO_BOX = [
    ("kind", f"{devices}/{GPU}", "absent"),
    ("hex16", f"{devices}/{GPU}/vendor", "missing"),
    ("hex16", f"{devices}/0000:63:00.0/vendor", "ok 0x1002"),
    ("kind-follow", f"{devices}/{ROOT_PORT}", "directory"),
]
scenario("no box", lambda s: fakesys.reference(s, box=False), NO_BOX)


def locked_down(system):
    """Builds the reference with lockdown on, USB4 low-power states on and no boot blacklist.

    It is needed for the values of a computer that isn't ready to lock: under lockdown, and not yet
    prepared. It is used for one scenario.

    Args:
        system: the FakeSystem to build on.
    """
    fakesys.reference(system, clx=True)
    system.set_lockdown("integrity")
    system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")


print("== lockdown on, USB4 low-power states on, no boot blacklist")
# What it reads with lockdown on, USB4 low-power states on and no boot blacklist.
NOT_PREPARED = [
    ("lockdown", "/sys/kernel/security/lockdown", "ok blocks"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "ok Y"),
    ("read", "/proc/cmdline", "ok BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet"),
]
scenario("not prepared", locked_down, NOT_PREPARED)

print("== an empty fake system")
# What it reads on an empty fake system.
EMPTY = [
    ("kind", "/sys/bus/pci/devices", "directory"),
    ("kind", f"{devices}/{GPU}", "absent"),
    ("kind", "/sys/module/thunderbolt", "absent"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "missing"),
    ("read", "/sys/.egpuctl-fake", "ok "),
]
scenario("empty", lambda s: None, EMPTY)

# The fake modprobe's --show-depends (kmod.py) is checked against what the user's computer's
# modprobe printed on Nov 28, 2026, with the block file and the NVIDIA driver 620, without the
# softdep file and with it. kmod's print_action() leaves a space at the end of each insmod and
# install line, after the options (module_options_concat()), and none at the end of a builtin line.
# The lines below were pasted from a terminal, which had lost some of those spaces, so the lines
# are compared without them, and show_depends() checks the fake's spaces by themselves.

# The start of an insmod line, with the modules folder of the kernel the user's computer ran.
LIB = "insmod /lib/modules/7.4.0-rc2-3-MANJARO"

# The crypto modules nvidia.ko's own softdep names, with those they depend on, as modprobe lists
# them.
CRYPTO = [
    "builtin ecdh_generic",
    "builtin ecdsa_generic",
    "builtin hmac",
    "builtin x509_key_parser",
    "builtin drbg",
    "builtin jitterentropy_rng",
    f"{LIB}/kernel/lib/crypto/gf128mul.ko.zst",
    f"{LIB}/kernel/arch/x86/crypto/aesni-intel.ko.zst",
    f"{LIB}/kernel/drivers/crypto/padlock-aes.ko.zst",
    f"{LIB}/kernel/crypto/gcm.ko.zst",
    "builtin ctr",
]

# modprobe's line for nvidia when it would load it.
NVIDIA_LOADED = f"{LIB}/extramodules/nvidia.ko.zst NVreg_TemporaryFilePath=/var/tmp"

# modprobe's line for nvidia when the block file's install line stops it.
NVIDIA_BLOCKED = "install /bin/false NVreg_TemporaryFilePath=/var/tmp"

# The modules nvidia_drm depends on besides the driver's own, as modprobe lists them.
DRM_HELPERS = [
    f"{LIB}/kernel/drivers/platform/wmi/wmi.ko.zst",
    f"{LIB}/kernel/drivers/acpi/video.ko.zst",
    f"{LIB}/kernel/drivers/media/cec/core/cec.ko.zst",
    f"{LIB}/kernel/drivers/gpu/drm/display/drm_display_helper.ko.zst",
    f"{LIB}/kernel/drivers/gpu/drm/ttm/ttm.ko.zst",
    f"{LIB}/kernel/drivers/gpu/drm/drm_ttm_helper.ko.zst",
]


def show_depends(name, build, module, want):
    """Runs the fake modprobe --show-depends on a fake system, and checks what it prints.

    Each line must end as kmod's does, with a space after an insmod or install line and none
    after a builtin line, and be what the user's computer's modprobe printed. It is needed because
    the block's check reads this output, and the fake must give it as the user's computer's modprobe
    does. It is used for nvidia and nvidia_drm without and with the softdep file, and for
    nvidia_uvm with it.

    Args:
        name: the check, as one line.
        build: a function that builds the fake system on the FakeSystem it is given.
        module: the module to show the dependencies of.
        want: the lines modprobe must print, without the space at their end.
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        rc, out, err, journal, calls = run(["/usr/bin/modprobe", "--show-depends", module], system.root)
    lines = out.decode("ascii", "replace").split("\n")
    problems = []
    if rc != 0 or err or journal or calls != [("modprobe", ["--show-depends", module])]:
        problems.append(f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")
    if lines[-1] != "" or any(line.endswith(" ") == line.startswith("builtin ") for line in lines[:-1]):
        problems.append(f"not every line ends as kmod's: {out!r:.300}")
    got = [line.rstrip(" ") for line in lines[:-1]]
    if got != want:
        problems += [f"got  {line}" for line in got] + [f"want {line}" for line in want]
    if problems:
        fail(name, "\n".join(problems))
    else:
        ok(f"{name}: {len(want)} line(s), as modprobe printed them on the user's computer")


def driver_620(system):
    """Builds a fake system with the NVIDIA driver 620's softdeps, and no softdep file.

    Those softdeps make modprobe skip nvidia's install line, and load nvidia. It is needed for
    modprobe's output before the softdep file. It is used for two checks.

    Args:
        system: the FakeSystem to build on.
    """
    system.set_driver_620()


def fixed(system):
    """Builds a fake system with the driver 620's softdeps and egpuctl's softdep file over them.

    It is needed for modprobe's output once system --prepare has written the softdep file. It is
    used for three checks.

    Args:
        system: the FakeSystem to build on.
    """
    system.set_driver_620()
    system.set_softdep_file(fakesys.SOFTDEP)


print("== the fake modprobe --show-depends, compared with what modprobe printed on the user's computer on Nov 28, 2026")
show_depends("nvidia, the driver 620: its own softdep comes first, and loads it", driver_620, "nvidia", CRYPTO + [NVIDIA_LOADED])
show_depends("nvidia_drm, the driver 620: nvidia loads as its dependency", driver_620, "nvidia_drm", DRM_HELPERS + CRYPTO + [NVIDIA_LOADED, "install /bin/false", "install /bin/false"])
show_depends("nvidia, with the softdep file: blocked", fixed, "nvidia", [NVIDIA_BLOCKED])
show_depends("nvidia_drm, with the softdep file: blocked", fixed, "nvidia_drm", DRM_HELPERS + [NVIDIA_BLOCKED, "install /bin/false", "install /bin/false"])
show_depends("nvidia_uvm, with the softdep file: blocked", fixed, "nvidia_uvm", [NVIDIA_BLOCKED, "install /bin/false"])

finish()
