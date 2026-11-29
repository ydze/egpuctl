"""check_registers.py PCIE_DRIVER: PCI registers through pcie.c and libpci, on fake systems.

Each fake device has a config file, its configuration space (fakesys.py). pcie_driver reads
every register egpuctl uses from it, through libpci and the real /sys paths, and puts them
into v4's words; this checks both, line by line. On this laptop the words must give exactly
the lines v4 logged on the user's machine. Then every word v4 has, and configuration spaces
that are short, missing, all ones, or have capabilities that loop or point where no capability
can be. libpci must print nothing, log nothing, run no program and keep no file open.

Then writes, as setpci's masked writes: each config file afterwards is compared byte for byte
with what the writes must leave in it. Only the bits in a write's mask change, at its
register's width (H2); a register that can't be read isn't written (H3); a register egpuctl
never writes is refused; and a config file on a read-only mount can be read, but not written,
which shows that a read never opens it for writing.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import fail, finish, ok, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import (AER_AT, BRIDGE, CAP_EXP, CAPABILITY_LIST, EXP_AT, EXT_CAP_L1PM,  # noqa: E402
                     GPU, GPU_AUDIO, INTEL, NVIDIA, PM_AT, PORT, ROOT_PORT, SWITCH,
                     TYPE_DOWNSTREAM, TYPE_ENDPOINT, TYPE_LEGACY_ENDPOINT, TYPE_ROOT_PORT,
                     TYPE_UPSTREAM, VGA, Pcie)

driver = sys.argv[1]

REGISTERS = ("VENDOR_ID.w", "CAP_EXP+02.w", "CAP_EXP+0c.l", "CAP_EXP+10.w", "CAP_EXP+12.w",
             "CAP_EXP+30.w", "ECAP_L1PM+08.l")
WORDS = ("type", "max", "current", "link", "lnkctl2", "aspm", "l1ss")

# v4's words for a device whose registers can't be read ("type" is pcie_driver's own)
NO_WORDS = dict(type="unreadable", max="unknown (0)", current="unknown (0)", link="unreadable",
                lnkctl2="LnkCtl2 unreadable", aspm="ASPM ?", l1ss="no L1 substates")
UNREADABLE = {name: "unreadable" for name in REGISTERS}


def values(vendor, pcie):
    """What egpuctl must read in a fake device: its Vendor ID and the registers PCIE puts in its
    configuration space. One left out is absent."""
    found = {"VENDOR_ID.w": vendor}
    for name, (_, _, _, value) in pcie.registers().items():
        if name in REGISTERS:
            found[name] = value
    return found


def shown(name, value):
    """A register as pcie_driver prints it: its value as setpci does, or why there is none"""
    if isinstance(value, str):
        return value
    return f"{value:0{8 if name.endswith('.l') else 4}x}"


def read_only(*addresses):
    """Runs pcie_driver with the config files of ADDRESSES on read-only mounts, inside the
    test's namespace"""
    configs = " ".join(f"/sys/bus/pci/devices/{address}/config" for address in addresses)
    return ("/usr/bin/bash", "-c",
            f'for f in {configs}; do mount --bind -o ro "$f" "$f" || exit 125; done; exec "$@"',
            "read-only")


def scenario(name, build, devices, prefix=()):
    """Builds a fake system with BUILD, and has pcie_driver read DEVICES: (address, register
    values, v4's words). Expects exactly their lines and "files +0", with nothing on stderr and
    nothing in the journal. Returns the words pcie_driver printed, by (address, word)."""
    want = []
    for address, regs, words in devices:
        want += [f"{address} {r} {shown(r, regs.get(r, 'absent'))}" for r in REGISTERS]
        want += [f"{address} {w} {words[w]}" for w in WORDS]
    want.append("files +0")
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        rc, out, err, journal, calls = run([*prefix, driver]
                                           + [address for address, _, _ in devices],
                                           system.root)
    lines = out.decode("ascii", "replace").splitlines()
    wrong = [f"got {g!r}, want {w!r}" for g, w in zip(lines + [None] * len(want), want)
             if g != w]
    if len(lines) > len(want):
        wrong.append(f"and {len(lines) - len(want)} more line(s): {lines[len(want)]!r} ...")
    if rc != 0 or err or journal or calls or wrong:
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, "
                              f"calls {calls}"] + wrong[:8]))
    else:
        ok(f"{name}: {len(devices)} device(s), {len(want)} lines as expected")
    printed = {}
    for line in lines:
        parts = line.split(" ", 2)
        if len(parts) == 3:
            printed[(parts[0], parts[1])] = parts[2]
    return printed


# ---- this laptop

# The words v4 logged on the user's machine for this laptop's eGPU path (fakesys.laptop)
PORT_WORDS = dict(type="switch downstream port", max="16GT/s (Gen4)", current="16GT/s (Gen4)",
                  link="16GT/s (Gen4) x4",
                  lnkctl2="target 16GT/s (Gen4), autonomous speed changes on",
                  aspm="ASPM off", l1ss="no L1 substates")
GPU_WORDS = dict(type="endpoint", max="32GT/s (Gen5)", current="16GT/s (Gen4)",
                 link="16GT/s (Gen4) x4",
                 lnkctl2="target 32GT/s (Gen5), autonomous speed changes on",
                 aspm="ASPM off", l1ss="no L1 substates")
# The link to the box, a USB4 tunnel: assumed, apart from ASPM and L1 substates
TUNNEL_WORDS = dict(max="2.5GT/s (Gen1)", current="2.5GT/s (Gen1)", link="2.5GT/s (Gen1) x1",
                    lnkctl2="target 2.5GT/s (Gen1), autonomous speed changes on",
                    aspm="ASPM off", l1ss="no L1 substates")
LOCKED = "target 16GT/s (Gen4), autonomous speed changes OFF"

# What v4 logged (journalctl -t egpu-linklock on the user's machine, Nov 22), before the lock
# and after it
V4_BEFORE = [
    "GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))",
    "0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes on; ASPM off; no L1 substates",
    "0000:03:00.0: target 32GT/s (Gen5), autonomous speed changes on; ASPM off; no L1 substates",
    "link 0000:02:00.0 -> 0000:03:00.0: port ASPM off, device ASPM off, no L1 substates",
    "link 0000:00:01.1 -> 0000:01:00.0: port ASPM off, device ASPM off, no L1 substates",
]
V4_AFTER = [
    "GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))",
    "0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
    "0000:03:00.0: target 16GT/s (Gen4), autonomous speed changes OFF; ASPM off; no L1 substates",
]


def v4_lines(name, words, want):
    """Puts pcie_driver's words into the lines of v4's show_state() and report_link(), and
    compares them with what v4 logged"""
    def w(address, what):
        return words.get((address, what), "(none)")
    got = [
        f"GPU link now: {w(GPU, 'link')}   (GPU max {w(GPU, 'max')}, port max {w(PORT, 'max')})",
        *(f"{d}: {w(d, 'lnkctl2')}; {w(d, 'aspm')}; {w(d, 'l1ss')}" for d in (PORT, GPU)),
        *(f"link {p} -> {c}: port {w(p, 'aspm')}, device {w(c, 'aspm')}, {w(c, 'l1ss')}"
          for p, c in ((PORT, GPU), (ROOT_PORT, SWITCH))),
    ][:len(want)]
    if got == want:
        ok(f"{name}: in v4's lines, exactly what v4 logged on the user's machine")
    else:
        fail(f"{name}: v4's lines", "\n".join(f"got  {g}\nwant {w_}"
                                               for g, w_ in zip(got, want) if g != w_))


print("== this laptop: the eGPU path, as v4 logged it on the user's machine")
INSIDE = dict(max_speed=4, max_width=16, speed=4, width=16, target=4)
words = scenario("ready to lock", fakesys.laptop, [
    (ROOT_PORT, values(0x1022, Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=True,
                                    **fakesys.TUNNEL)), dict(TUNNEL_WORDS, type="root port")),
    (SWITCH, values(INTEL, Pcie(TYPE_UPSTREAM, **fakesys.TUNNEL)),
     dict(TUNNEL_WORDS, type="switch upstream port")),
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4,
                              target=4, dll_reporting=True, dll_active=True)), PORT_WORDS),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
    (GPU_AUDIO, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
    ("0000:02:01.0", values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=1,
                                        width=0, target=4, dll_reporting=True)),
     dict(PORT_WORDS, current="2.5GT/s (Gen1)", link="2.5GT/s (Gen1) x0")),
    ("0000:63:00.0", values(0x1002, Pcie(TYPE_ENDPOINT, **INSIDE)),
     dict(PORT_WORDS, type="endpoint", link="16GT/s (Gen4) x16")),
])
v4_lines("ready to lock", words, V4_BEFORE)

words = scenario("locked, the driver loaded", lambda s: fakesys.laptop(s, driver=True,
                                                                       locked=True), [
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4,
                              target=4, autonomous=False, dll_reporting=True, dll_active=True)),
     dict(PORT_WORDS, lnkctl2=LOCKED)),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=4, autonomous=False, **fakesys.GPU_LINK)),
     dict(GPU_WORDS, lnkctl2=LOCKED)),
    (GPU_AUDIO, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
])
v4_lines("locked", words, V4_AFTER)

scenario("no box", lambda s: fakesys.laptop(s, box=False), [
    (ROOT_PORT, values(0x1022, Pcie(TYPE_ROOT_PORT, dll_reporting=True, **fakesys.TUNNEL)),
     dict(TUNNEL_WORDS, type="root port")),
    (GPU, UNREADABLE, NO_WORDS),
    (PORT, UNREADABLE, NO_WORDS),
])


# ---- every word v4 has

ALL_ON = Pcie(TYPE_ENDPOINT, max_speed=5, max_width=16, speed=3, width=16, target=3,
              autonomous=False, aspm=3, l1ss=0xf)
SOME_ON = Pcie(TYPE_LEGACY_ENDPOINT, max_speed=2, max_width=2, speed=2, width=2, target=2,
               aspm=1, l1ss=0x5)
# L1 substates supported but off: v4 read the Capabilities register (0x1f) and would have
# said "L1 substates ON (0xf)"; Control 1 says they are off.
ODD = Pcie(9, max_speed=6, max_width=32, speed=0, width=0, target=15, aspm=2, l1ss=0,
           l1ss_supported=0x1f)


def every_word(system):
    system.add_device("0000:10:00.0", None, NVIDIA, 0x2d04, VGA, pcie=ALL_ON)
    system.add_device("0000:11:00.0", None, INTEL, 0x1234, BRIDGE, pcie=SOME_ON)
    system.add_device("0000:12:00.0", None, INTEL, 0x5678, BRIDGE, pcie=ODD)


print("== every word v4 has")
scenario("ASPM, L1 substates, speeds and types", every_word, [
    ("0000:10:00.0", values(NVIDIA, ALL_ON),
     dict(type="endpoint", max="32GT/s (Gen5)", current="8GT/s (Gen3)", link="8GT/s (Gen3) x16",
          lnkctl2="target 8GT/s (Gen3), autonomous speed changes OFF", aspm="ASPM L0s+L1",
          l1ss="L1 substates ON (0xf)")),
    ("0000:11:00.0", values(INTEL, SOME_ON),
     dict(type="legacy endpoint", max="5GT/s (Gen2)", current="5GT/s (Gen2)",
          link="5GT/s (Gen2) x2", lnkctl2="target 5GT/s (Gen2), autonomous speed changes on",
          aspm="ASPM L0s", l1ss="L1 substates ON (0x5)")),
    ("0000:12:00.0", values(INTEL, ODD),
     dict(type="port type 9", max="unknown (6)", current="unknown (0)", link="unknown (0) x0",
          lnkctl2="target unknown (15), autonomous speed changes on", aspm="ASPM L1",
          l1ss="L1 substates off")),
])


# ---- configuration spaces without the registers

PLAIN = Pcie(TYPE_ENDPOINT, max_speed=4, max_width=4, speed=4, width=4, target=4, l1ss=0xf)
PLAIN_WORDS = dict(type="endpoint", max="16GT/s (Gen4)", current="16GT/s (Gen4)",
                   link="16GT/s (Gen4) x4",
                   lnkctl2="target 16GT/s (Gen4), autonomous speed changes on", aspm="ASPM off",
                   l1ss="L1 substates ON (0xf)")


def add_plain(system, address, **layout):
    """A PCI Express endpoint with PLAIN's registers; LAYOUT moves its capabilities"""
    config = fakesys.config_space(NVIDIA, 0x2d04, VGA, PLAIN, **layout)
    system.add_device(address, None, NVIDIA, 0x2d04, VGA, config=config)
    return config


def without(system):
    system.add_device("0000:20:00.0", None, INTEL, 0x1234, 0x0c0330)   # no capabilities at all
    data = add_plain(system, "0000:21:00.0").data
    system.set_config("0000:21:00.0", bytes(data[:256]))   # no extended configuration space
    add_plain(system, "0000:22:00.0")
    system.set_config("0000:22:00.0", bytes(data[:64]))    # the header alone
    add_plain(system, "0000:23:00.0")
    system.set_config("0000:23:00.0", None)                # no config file
    add_plain(system, "0000:24:00.0")
    system.set_config("0000:24:00.0", b"\xff" * 4096)      # a device that stopped answering
    add_plain(system, "0000:25:00.0")
    system.patch_config("0000:25:00.0", EXP_AT + 0x30, 2, 0xffff)
    add_plain(system, "0000:26:00.0")
    system.patch_config("0000:26:00.0", fakesys.L1PM_AT + 0x08, 4, 0xffffffff)


print("== configuration spaces without the registers")
scenario("short, missing or all ones", without, [
    ("0000:20:00.0", {"VENDOR_ID.w": INTEL}, NO_WORDS),
    # Without the extended configuration space there are no extended capabilities.
    ("0000:21:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "absent"},
     dict(PLAIN_WORDS, l1ss="no L1 substates")),
    # What a user without root reads: the header alone, so no capabilities
    ("0000:22:00.0", {"VENDOR_ID.w": NVIDIA}, NO_WORDS),
    ("0000:23:00.0", UNREADABLE, NO_WORDS),
    ("0000:24:00.0", UNREADABLE, NO_WORDS),
    # One register reads all ones, H3: no value
    ("0000:25:00.0", {**values(NVIDIA, PLAIN), "CAP_EXP+30.w": "unreadable"},
     dict(PLAIN_WORDS, lnkctl2="LnkCtl2 unreadable")),
    ("0000:26:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"},
     dict(PLAIN_WORDS, l1ss="no L1 substates")),
    ("0000:2f:00.0", UNREADABLE, NO_WORDS),                # nothing at that address
])


# ---- capability lists that loop, or point where no capability can be

def broken(system):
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
    # A PCI Express capability in the header, over the BARs
    add_plain(system, "0000:34:00.0")
    system.patch_config("0000:34:00.0", CAPABILITY_LIST, 1, 0x10)
    system.patch_config("0000:34:00.0", 0x10, 2, CAP_EXP)
    # One so late that Link Control 2, at 0x100, would lie past the first 256 bytes
    add_plain(system, "0000:35:00.0", exp_at=0xd0)
    # L1 PM Substates in the first 256 bytes, where no extended capability can be
    add_plain(system, "0000:36:00.0", l1pm_at=0xc0)
    # L1 PM Substates so late that Control 1 would lie past the end
    add_plain(system, "0000:37:00.0")
    system.patch_config("0000:37:00.0", AER_AT, 4, 0xff8 << 20 | 2 << 16 | 0x0001)
    system.patch_config("0000:37:00.0", 0xff8, 4, 1 << 16 | EXT_CAP_L1PM)
    # Two PCI Express capabilities: the first one counts, as in setpci
    add_plain(system, "0000:38:00.0")
    system.patch_config("0000:38:00.0", EXP_AT + 1, 1, 0xb0)
    system.patch_config("0000:38:00.0", 0xb0, 2, CAP_EXP)
    system.patch_config("0000:38:00.0", 0xb0 + 0x30, 2, 0x0021)


NO_EXP = {"VENDOR_ID.w": NVIDIA}
print("== capability lists that loop, or point where no capability can be")
scenario("broken lists", broken, [
    ("0000:30:00.0", NO_EXP, NO_WORDS),
    ("0000:31:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
    ("0000:32:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "absent"},
     dict(PLAIN_WORDS, l1ss="no L1 substates")),
    ("0000:33:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
    # Only its PCI Express capability is malformed; L1 PM Substates is where it belongs.
    ("0000:34:00.0", {**UNREADABLE, "VENDOR_ID.w": NVIDIA, "ECAP_L1PM+08.l": 0xf},
     dict(NO_WORDS, l1ss="L1 substates ON (0xf)")),
    ("0000:35:00.0", {**values(NVIDIA, PLAIN), "CAP_EXP+30.w": "unreadable"},
     dict(PLAIN_WORDS, lnkctl2="LnkCtl2 unreadable")),
    ("0000:36:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"},
     dict(PLAIN_WORDS, l1ss="no L1 substates")),
    ("0000:37:00.0", {**values(NVIDIA, PLAIN), "ECAP_L1PM+08.l": "unreadable"},
     dict(PLAIN_WORDS, l1ss="no L1 substates")),
    ("0000:38:00.0", values(NVIDIA, PLAIN), PLAIN_WORDS),
])


# ---- writes

def write_scenario(name, build, writes, prefix=()):
    """Builds a fake system with BUILD, and has pcie_driver make WRITES: (address, register,
    value, mask, what pcie_driver must say of it). Expects those lines, with the value a write
    "written" left, and "files +0"; nothing on stderr, in the journal or run, and every config
    file as the writes must leave it: a register "written" changed in its mask's bits, as
    setpci's write VALUE:MASK changes it, and nothing else anywhere."""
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
        fail(name, "\n".join([f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}",
                              f"got  {lines}", f"want {want}",
                              f"config files not as expected: {changed}"]))
    else:
        ok(f"{name}: {len(writes)} write(s) as expected, every config file byte for byte")


print("== writes: only the bits in the mask change, at the register's width (H2)")
L1SS_ON = Pcie(TYPE_ENDPOINT, max_speed=4, max_width=4, speed=4, width=4, target=4, aspm=3,
               l1ss=0x4000000f)


def with_l1ss(system):
    fakesys.laptop(system)
    system.add_device("0000:40:00.0", None, NVIDIA, 0x2d04, VGA, pcie=L1SS_ON)


write_scenario("v4's writes on this laptop and on a device with L1 PM Substates", with_l1ss, [
    (PORT, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),    # the lock: 0004 -> 0024
    (GPU, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),     # 0005 -> 0024
    (PORT, "CAP_EXP+10.w", 0x0020, 0x0020, "written"),    # the retrain: 0040 -> 0060
    ("0000:40:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "written"),           # ASPM off
    ("0000:40:00.0", "ECAP_L1PM+08.l", 0x00000000, 0x0000000f, "written"),  # L1 substates off
    # Bits outside the mask stay as they are, whatever the value has there
    (GPU_AUDIO, "CAP_EXP+10.w", 0xffff, 0x0003, "written"),
    (GPU_AUDIO, "CAP_EXP+30.w", 0xffd0, 0x002f, "written"),
])

print("== writes that aren't made: a register that can't be read (H3), or that egpuctl never "
      "writes")
write_scenario("not written", lambda s: (fakesys.laptop(s), without(s)), [
    ("0000:24:00.0", "CAP_EXP+30.w", 0x0024, 0x002f, "unreadable"),   # all ones
    ("0000:25:00.0", "CAP_EXP+30.w", 0x0024, 0x002f, "unreadable"),   # that register all ones
    ("0000:23:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "unreadable"),   # no config file
    ("0000:2f:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "unreadable"),   # nothing at that address
    ("0000:20:00.0", "CAP_EXP+10.w", 0x0000, 0x0003, "absent"),       # no PCI Express capability
    (PORT, "ECAP_L1PM+08.l", 0x00000000, 0x0000000f, "absent"),       # no L1 PM Substates
    # Registers v4 never writes, so egpuctl can't: Link Status has bits a write clears
    (PORT, "CAP_EXP+12.w", 0xffff, 0xffff, "failed"),
    (PORT, "VENDOR_ID.w", 0x0000, 0xffff, "failed"),
    (PORT, "CAP_EXP+02.w", 0x0000, 0x00f0, "failed"),
    (PORT, "CAP_EXP+0c.l", 0x00000000, 0x0000000f, "failed"),
])

print("== a config file on a read-only mount: read as before, but not written")
scenario("this laptop's GPU and port, read-only", fakesys.laptop, [
    (PORT, values(INTEL, Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4, width=4,
                              target=4, dll_reporting=True, dll_active=True)), PORT_WORDS),
    (GPU, values(NVIDIA, Pcie(TYPE_ENDPOINT, target=5, **fakesys.GPU_LINK)), GPU_WORDS),
], prefix=read_only(PORT, GPU))
write_scenario("the lock on a read-only GPU", fakesys.laptop, [
    (PORT, "CAP_EXP+30.w", 0x0024, 0x002f, "written"),
    (GPU, "CAP_EXP+30.w", 0x0024, 0x002f, "failed"),
], prefix=read_only(GPU))

finish()
