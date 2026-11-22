"""check_fakesys.py SYSFS_DRIVER: sysfs.c reading this laptop's fake system through the real
paths, as egpuctl will.

Builds the fake laptop in a few states, runs sysfs_driver on it, and checks every kind of
value v4 reads: PCI ids and classes (also through the /sys/bus/pci/devices links), the power
state and runtime power management, driver links, loaded modules, thunderbolt's clx, kernel
lockdown and the kernel command line. It also checks that the tests see only the fake: on the
user's machine the NVIDIA driver may well be loaded.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import fail, finish, ok, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import GPU, GPU_AUDIO, PORT, ROOT_PORT  # noqa: E402

driver = sys.argv[1]
devices = "/sys/bus/pci/devices"


def scenario(name, build, queries):
    """Builds a fake system with BUILD, then runs every (query, path, expected line)."""
    with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        command = [driver]
        for query, path, _ in queries:
            command += [query, path]
        rc, out, err, journal, calls = run(command, system.root)
    lines = out.decode("ascii", "replace").splitlines()
    wrong = [f"{q} {p}: got {g!r}, want {w!r}"
             for (q, p, w), g in zip(queries, lines + [None] * len(queries)) if g != w]
    if rc != 0 or err or journal or calls or wrong:
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, "
                              f"calls {calls}"] + wrong))
    else:
        ok(f"{name}: {len(queries)} values as expected")


print("== this laptop, the box connected and settled, the driver not loaded")
scenario("ready to lock", lambda s: fakesys.laptop(s), [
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
    ("hex16", f"/sys/devices/pci0000:00/{ROOT_PORT}/0000:01:00.0/{PORT}/{GPU}/vendor",
     "ok 0x10de"),
    ("kind", "/sys/module/nvidia", "absent"),
    ("kind", "/sys/module/thunderbolt", "directory"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "ok N"),
    ("lockdown", "/sys/kernel/security/lockdown", "ok allows"),
    ("read", "/sys/kernel/security/lockdown", "ok [none] integrity confidentiality"),
    ("read", "/proc/cmdline", "ok " + fakesys.CMDLINE),
    ("kind", "/sys/class", "absent"),   # the real /sys has it; the fake doesn't
])

print("== the driver loaded and bound to the GPU")
scenario("locked", lambda s: fakesys.laptop(s, driver=True), [
    ("kind", "/sys/module/nvidia", "directory"),
    ("kind", "/sys/module/nvidia_uvm", "directory"),
    ("kind", f"{devices}/{GPU}/driver", "link"),
    ("link-name", f"{devices}/{GPU}/driver", "ok nvidia"),
])

print("== no box")
scenario("no box", lambda s: fakesys.laptop(s, box=False), [
    ("kind", f"{devices}/{GPU}", "absent"),
    ("hex16", f"{devices}/{GPU}/vendor", "missing"),
    ("hex16", f"{devices}/0000:63:00.0/vendor", "ok 0x1002"),
    ("kind-follow", f"{devices}/{ROOT_PORT}", "directory"),
])


def locked_down(system):
    fakesys.laptop(system, clx=True)
    system.set_lockdown("integrity")
    system.set_cmdline("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet")


print("== lockdown on, USB4 low-power states on, no boot blacklist")
scenario("not prepared", locked_down, [
    ("lockdown", "/sys/kernel/security/lockdown", "ok blocks"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "ok Y"),
    ("read", "/proc/cmdline", "ok BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet"),
])

print("== an empty fake system")
scenario("empty", lambda s: None, [
    ("kind", "/sys/bus/pci/devices", "directory"),
    ("kind", f"{devices}/{GPU}", "absent"),
    ("kind", "/sys/module/thunderbolt", "absent"),
    ("yes-no", "/sys/module/thunderbolt/parameters/clx", "missing"),
    ("read", "/sys/.egpuctl-fake", "ok "),
])

finish()
