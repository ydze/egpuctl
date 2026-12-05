"""The fake system the tests run on: the parts of /sys, /proc, /run, /etc, /usr/local and /boot
that egpuctl and v4 read or change, laid out like the real ones, and a fake for every program
egpuctl runs. run.sh mounts them over the real paths.

    system = FakeSystem(folder)       # a system with no PCI devices, prepared as v4 left it
    laptop(system, driver=False)      # this laptop with the eGPU connected

Each PCI device has a config file, its configuration space, which egpuctl reads through libpci
(since step 7). Each program in /usr/bin that egpuctl runs has a fake (since step 8), which
records its calls (calls()) and does what its test says (add_program()). Since step 9 there is
a fake /run, for the lock record, and /etc/modprobe.d, with v4's block file (and since step 17,
where a test puts them, the softdep file and the driver 620's softdeps, which the fake modprobe's
--show-depends reads, kmod.py). Since step 10 there
are the other folders prepare and restore change: /etc/default with the GRUB file, /boot with the
GRUB menu, which the fake update-grub and grub-mkconfig rebuild, the folders of v4's boot
service, and /usr/local/sbin; snapshot() tells what is in them. Since step 11 there is a fake
/dev/kmsg, the kernel log (set_kernel_log()), and set_pcie() changes a device's link registers.
Since step 12, register_at() finds a register in a config file, so a test can tell what a write
must leave there, and set_power_state() sets what a device says its power state is. Since step
13, hold_run_lock() takes egpuctl's run lock, as another egpuctl would hold it. Since step 14,
add_v4_programs() fakes the programs only v4 runs (setpci, logger, dmesg), and simulate() has
hardware.py play the hardware's part in a run.
"""
import dataclasses
import fcntl
import json
import os
import shlex
import shutil
import stat

import kmod   # the fake modprobe's --show-depends, next to this file

MARKER = ".egpuctl-fake"   # run.sh checks for it after mounting /sys
HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM_SH = os.path.join(HERE, "program.sh")   # what every fake program does
STUCK_PY = os.path.join(HERE, "stuck.py")       # a program stuck in the kernel

# The programs egpuctl runs (program.c), each faked at its path in /usr/bin
PROGRAMS = ("journalctl", "sync", "modprobe", "udevadm", "nvidia-smi", "systemctl",
            "update-grub", "grub-mkconfig")
# The programs only v4 runs, faked by v4tools.py
V4_PROGRAMS = ("setpci", "logger", "dmesg")
# Every program v4 runs, bash's builtins aside: its PATH in the comparison harness has a link to
# each that is installed (add_v4_path())
V4_USES = ("bash", "env", "basename", "dirname", "readlink", "cat", "grep", "sed", "awk", "head",
           "tr", "sleep", "mkdir", "cp", "rm", "mktemp", "install", "mv") + PROGRAMS + V4_PROGRAMS
# v4's PARAMS: what prepare puts on the kernel's command line
PARAMS = "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"
CMDLINE = ("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 root=UUID=00000000-0000-0000-0000-000000000000 rw "
           f"{PARAMS} quiet splash")

# The folders prepare and restore change, from the fake system's root; run.sh mounts each over the
# real one, and snapshot() tells what is in them.
CHANGED = ("etc/default", "etc/modprobe.d", "etc/systemd/system", "etc/udev/rules.d",
           "usr/local/sbin", "boot")

# v4's block file, as its install and prepare wrote it: MODCONF_TEXT and a line break
BLOCK_FILE = "egpu-linklock.conf"
V4_BLOCK = (
    '# Written by egpu-linklock ("install" or "prepare"); removed by "egpu-linklock uninstall".\n'
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
    '# it through nvidia-modprobe), so the eGPU stays untouched until "egpu-linklock run"\n'
    '# loads the driver on purpose with "modprobe --ignore-install".\n'
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n")

# What makes those install lines apply when a module has a softdep (since step 17): the file the
# user put in /etc/modprobe.d by hand on Nov 28, 2026, which prepare writes too
SOFTDEP_FILE = "egpuctl-softdep.conf"
SOFTDEP = (
    '# Written by "egpuctl prepare"; removed by "egpuctl undo".\n'
    "# modprobe skips a module's \"install\" line (egpu-linklock.conf) when the module has a "
    "softdep,\n"
    "# and it uses only the first softdep line it finds for a module, reading its files sorted by\n"
    "# name. nvidia.ko 620 brings its own softdep (modules.softdep), and\n"
    "# nvidia-utils.conf adds another. These empty ones come first, as this file's name sorts\n"
    '# before both, so the install lines apply again. "egpuctl run" loads the modules with\n'
    '# "modprobe --ignore-install", which skips their softdeps either way.\n'
    "softdep nvidia pre:\n"
    "softdep nvidia_modeset pre:\n"
    "softdep nvidia_drm pre:\n"
    "softdep nvidia_uvm pre:\n")

# The NVIDIA driver 620 on the laptop (Nov 28, 2026), each with a softdep for nvidia that makes
# modprobe skip its install line: nvidia-utils' /usr/lib/modprobe.d/nvidia-utils.conf, and
# nvidia.ko's own softdep, as depmod put it in modules.softdep. The fake modprobe's
# --show-depends reads both (kmod.py); egpuctl reads neither.
NVIDIA_UTILS_CONF = (
    "# Blacklist nouveau and nova\n"
    "blacklist nouveau\n"
    "blacklist nova_core\n"
    "blacklist nova_drm\n"
    "\n"
    "# Make sure that all modules are loaded after the main one.\n"
    "softdep nvidia post: nvidia-uvm nvidia-drm\n"
    "\n"
    "# The destination should not be using tmpfs, so we prefer\n"
    "# /var/tmp instead of /tmp\n"
    "options nvidia NVreg_TemporaryFilePath=/var/tmp\n")
MODULE_SOFTDEP = ("softdep nvidia pre: ecdh_generic ecdsa_generic hmac x509_key_parser drbg "
                  "jitterentropy_rng ghash_ce aesni_intel aes gcm ctr ghash\n")

# Where /dev/log leads on this machine, into /run: run.sh mounts the test's journal socket
# there, over an empty file in the fake /run.
JOURNAL_SOCKET = os.path.join("systemd", "journal", "dev-log")

# ---- the kernel log, /dev/kmsg: one line per record, "PRIORITY,SEQUENCE,MICROSECONDS,FLAGS;"
# and the message, then the record's dictionary, lines that start with a space. The real one
# gives one record per read(); the fake is a regular file, which a read() may split anywhere.

# The NVIDIA driver's first message, which v4's grep looked for, and when it loads in laptop()
NVRM = ("NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04  Release Build  "
        "(builduser@manjaro)  Sat Oct 24 10:00:00 UTC 2026")
DRIVER_LOADED_AT = 9.512345   # seconds after boot


def kernel_log(*records):
    """A kernel log of RECORDS, as /dev/kmsg gives it: (seconds after boot, message) pairs,
    or with a third member, the record's dictionary lines"""
    lines = []
    for seq, (seconds, message, *dictionary) in enumerate(records):
        lines.append(f"6,{seq},{round(seconds * 1e6)},-;{message}\n")
        lines += [f" {line}\n" for line in (dictionary[0] if dictionary else ())]
    return "".join(lines)


# The start of this laptop's kernel log, as every fake system has it
BOOT_LOG = (
    (0.0, "Linux version 7.2.9-1-MANJARO (builduser@manjaro) (gcc (GCC) 16.2.1) #1 SMP "
          "PREEMPT_DYNAMIC"),
    (0.0, f"Command line: {CMDLINE}"),
    (0.412345, "pci 0000:00:01.1: [1022:150a] type 01 class 0x060400 PCIe Root Port",
     ("SUBSYSTEM=pci", "DEVICE=+pci:0000:00:01.1")),
    (2.345678, "thunderbolt 0-2: new device found, vendor=0x47 device=0x6"),
)


def grub_file(params=True):
    """/etc/default/grub as Manjaro writes it, in part, with v4's parameters where v4's prepare
    put them if PARAMS: at the start of GRUB_CMDLINE_LINUX_DEFAULT, in line 6, which this laptop
    has in single quotes"""
    cmdline = (PARAMS + " " if params else "") + "quiet splash udev.log_priority=3"
    return ("# GRUB boot loader configuration\n"
            "\n"
            "GRUB_DEFAULT=saved\n"
            "GRUB_TIMEOUT=5\n"
            'GRUB_DISTRIBUTOR="Manjaro"\n'
            f"GRUB_CMDLINE_LINUX_DEFAULT='{cmdline}'\n"
            'GRUB_CMDLINE_LINUX=""\n'
            "\n"
            "# Preload both GPT and MBR modules so that they are not missed\n"
            'GRUB_PRELOAD_MODULES="part_gpt part_msdos"\n'
            "\n"
            "# Uncomment to enable booting from LUKS encrypted devices\n"
            "#GRUB_ENABLE_CRYPTODISK=y\n"
            "\n"
            "GRUB_TIMEOUT_STYLE=hidden\n"
            "GRUB_TERMINAL_INPUT=console\n"
            "GRUB_GFXMODE=auto\n"
            "GRUB_GFXPAYLOAD_LINUX=keep\n"
            "GRUB_DISABLE_RECOVERY=true\n"
            'GRUB_THEME="/usr/share/grub/themes/manjaro/theme.txt"\n'
            "GRUB_DISABLE_OS_PROBER=false\n")


# The fake GRUB menu: what the fake update-grub and grub-mkconfig build from /etc/default/grub,
# its GRUB_CMDLINE_LINUX lines after this header, as egpuctl looks only for the parameters
MENU_HEADER = "# A fake GRUB menu, built from /etc/default/grub\n"
# What both print on stderr while they build it, as the real ones do
UPDATE_LINES = ("Generating grub configuration file ...",
                "Found linux image: /boot/vmlinuz-7.2-x86_64",
                "Found initrd image: /boot/amd-ucode.img /boot/initramfs-7.2-x86_64.img",
                "done")
# The fakes' script: grub-mkconfig writes where -o says, update-grub to /boot/grub/grub.cfg
GRUB_REBUILD = (
    "menu=/boot/grub/grub.cfg\n"
    '[[ $fake_name == grub-mkconfig && $1 == -o ]] && menu=$2\n'
    f"echo {shlex.quote(UPDATE_LINES[0])} >&2\n"
    f"{{ printf '%s' {shlex.quote(MENU_HEADER)}\n"
    "  grep -a '^GRUB_CMDLINE_LINUX' /etc/default/grub; } > \"$menu.new\"\n"
    'chmod 600 "$menu.new"\n'
    'mv -f "$menu.new" "$menu"\n'
    + "".join(f"echo {shlex.quote(line)} >&2\n" for line in UPDATE_LINES[1:]))


def lines(data):
    """The lines of DATA, bytes, as sed and awk read them: a last line may have no line break"""
    found = data.split(b"\n")
    if found[-1] == b"":
        found.pop()
    return found


def menu(grub):
    """The menu the fake update-grub builds from GRUB, the bytes or text of /etc/default/grub"""
    data = grub.encode() if isinstance(grub, str) else grub
    return MENU_HEADER.encode() + b"".join(
        line + b"\n" for line in lines(data) if line.startswith(b"GRUB_CMDLINE_LINUX"))


# egpu-linklock v4's boot service, as its install left it with GEN 4: the udev rule and the unit
V4_RULE = (
    '# Written by "egpu-linklock install"; removed by "egpu-linklock uninstall".\n'
    "# When an NVIDIA GPU appears on the PCI bus (the eGPU, at boot or when plugged in), start\n"
    "# egpu-linklock.service, which locks its PCIe link speed and then loads the NVIDIA driver.\n"
    'ACTION=="add", SUBSYSTEM=="pci", ATTR{vendor}=="0x10de", ATTR{class}=="0x03*", '
    'TAG+="systemd", ENV{SYSTEMD_WANTS}+="egpu-linklock.service"\n')
V4_UNIT = (
    '# Written by "egpu-linklock install"; removed by "egpu-linklock uninstall".\n'
    "# Started by /etc/udev/rules.d/99-egpu-linklock.rules when the eGPU appears (at boot or "
    "when plugged in).\n"
    "[Unit]\n"
    "Description=Lock the eGPU PCIe link speed, then load the NVIDIA driver\n"
    "ConditionPathExists=/etc/modprobe.d/egpu-linklock.conf\n"
    "Before=plymouth-quit.service display-manager.service\n"
    "\n"
    "[Service]\n"
    "Type=oneshot\n"
    "RemainAfterExit=yes\n"
    "ExecStart=/usr/local/sbin/egpu-linklock run 4 none\n"
    "SyslogIdentifier=egpu-linklock\n"
    "TimeoutStartSec=60\n")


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


def register_at(data, name):
    """Where the register NAME, in setpci's notation such as "CAP_EXP+30.w", lies in DATA, a
    configuration space, and its width: (offset, width), or None if its capability isn't there.
    It follows the capability lists as the PCI and PCI Express specifications lay them out."""
    capability, rest = name.split("+")
    offset, width = int(rest[:-2], 16), {"w": 2, "l": 4}[rest[-1]]
    seen = set()
    if capability == "CAP_EXP":
        at = data[CAPABILITY_LIST] & ~3
        while at and at not in seen and at + 2 <= len(data):
            seen.add(at)
            if data[at] == CAP_EXP:
                return at + offset, width
            at = data[at + 1] & ~3
        return None
    at = COMPATIBLE_SIZE
    while at and at not in seen and at + 4 <= len(data):
        seen.add(at)
        header = int.from_bytes(data[at:at + 4], "little")
        if header & 0xffff == EXT_CAP_L1PM:
            return at + offset, width
        at = header >> 20 & ~3
    return None


@dataclasses.dataclass
class Call:
    """One call of a fake program, as program.sh recorded it"""
    name: str        # the fake's name, such as "modprobe"
    path: str        # the path it was started as
    args: list       # its arguments, after its name
    env: list        # its environment: "NAME=value" strings, in order
    cwd: str
    fds: dict        # its open files, number -> what it is; not bash's own script (255)
    blocked: int     # its blocked and ignored signals, as bit masks (bit 0 is signal 1)
    ignored: int
    pid: int
    group: int       # its process group
    session: int


def _text(call, what):
    """One file of a recorded call, or "" if it wasn't written"""
    try:
        with open(os.path.join(call, what), "rb") as f:
            return f.read().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return ""


def calls(root):
    """The calls the fake programs recorded in the fake system at ROOT, in order"""
    folder = os.path.join(root, "calls")
    found = []
    for n in sorted(int(name) for name in os.listdir(folder)):
        call = os.path.join(folder, str(n))
        signals = dict(line.split() for line in _text(call, "signals").splitlines())
        stat = _text(call, "stat")
        ids = stat.rsplit(")", 1)[-1].split()   # after the name: state, parent, group, session
        fds = {}
        for line in _text(call, "fds").splitlines():
            number, _, target = line.partition(" ")
            if target and number != "255":       # no target: it closed before find read it
                fds[int(number)] = target
        found.append(Call(
            name=_text(call, "name"),
            path=_text(call, "path"),
            args=_text(call, "args").split("\0")[:-1],
            env=_text(call, "environ").split("\0")[:-1],
            cwd=_text(call, "cwd").rstrip("\n"),
            fds=fds,
            blocked=int(signals.get("SigBlk:", "0"), 16),
            ignored=int(signals.get("SigIgn:", "0"), 16),
            pid=int(stat.split(" ", 1)[0] or 0),
            group=int(ids[2]) if len(ids) > 3 else 0,
            session=int(ids[3]) if len(ids) > 3 else 0))
    return found


def forget_calls(root):
    """Forgets the calls recorded in the fake system at ROOT, so the next run's are its own"""
    folder = os.path.join(root, "calls")
    shutil.rmtree(folder)
    os.mkdir(folder)


# What the laptop's nvidia-smi printed for --query-supported-clocks=memory,graphics --format=csv
# on Dec 3, once the link was locked: a header, then 1651 pairs of clocks, the lowest last
SUPPORTED_CLOCKS = os.path.join(HERE, "supported-clocks.csv")


def supported_clocks():
    """The laptop's list as clock asks for it, --format=csv,noheader,nounits: SUPPORTED_CLOCKS
    without its header and its units, each line "MEMORY, GRAPHICS" and a line break"""
    with open(SUPPORTED_CLOCKS, encoding="ascii") as f:
        lines = f.read().splitlines()[1:]
    return "".join(line.replace(" MHz", "") + "\n" for line in lines)


def clock_record(**changes):
    """A clock record's line, as egpuctl writes it (record.h): clock --lock low on this laptop's
    eGPU, with CHANGES. A member set to None is left out."""
    members = dict(v=1, version="1.0.0-dev", time=1795433115, uptime=1618, gpu="0000:03:00.0",
                   inode=0, clocks="low", memory=405, graphics=180, ok=True, code="done",
                   text="Clocks locked low: memory 405 MHz, graphics 180 MHz")
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None},
                      separators=(",", ":")) + "\n"


def record(**changes):
    """A lock record's line, as egpuctl writes it (record.h): a run that locked this laptop's
    eGPU at Gen4, with CHANGES. A member set to None is left out."""
    members = dict(v=1, version="1.0.0-dev", time=1795432251, uptime=754, gpu="0000:03:00.0",
                   inode=0, port="0000:02:00.0", gen=4, clocks="none", ok=True, code="done",
                   text="Setup finished: Gen4 lock, clocks=none", port_lnkctl2=0x24,
                   gpu_lnkctl2=0x24)
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None},
                      separators=(",", ":")) + "\n"


UNLOCKED_TEXT = ("Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and "
                 "0000:03:00.0")


def unlock_record(**changes):
    """An unlock's record, as egpuctl writes it (record.h, since step 20): link --unlock that
    unlocked this laptop's eGPU, with CHANGES. A member set to None is left out."""
    members = dict(v=1, version="1.0.0-dev", time=1795433400, uptime=1903, gpu="0000:03:00.0",
                   inode=0, port="0000:02:00.0", action="unlock", ok=True, code="done",
                   text=UNLOCKED_TEXT, port_lnkctl2=0x4, gpu_lnkctl2=0x5)
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None},
                      separators=(",", ":")) + "\n"


class FakeSystem:
    def __init__(self, folder):
        self.root = os.path.abspath(folder)
        self.sys = os.path.join(self.root, "sys")
        self.run = os.path.join(self.root, "run")
        self.modprobe_d = os.path.join(self.root, "etc", "modprobe.d")
        self.devices = {}   # PCI address -> its folder, relative to sys
        self.pcie = {}      # PCI address -> its Pcie, if add_device() made its config from one
        self.ids = {}       # PCI address -> its vendor, device and class
        write(os.path.join(self.sys, MARKER), "")
        os.makedirs(os.path.join(self.sys, "bus", "pci", "devices"))
        self.set_cmdline(CMDLINE)
        self.set_lockdown("none")
        self.set_kernel_log(kernel_log(*BOOT_LOG))
        write(os.path.join(self.run, JOURNAL_SOCKET), "")
        for changed in CHANGED:
            os.makedirs(os.path.join(self.root, changed), exist_ok=True)
        self.set_block_file(V4_BLOCK)
        self.set_file("/etc/default/grub", grub_file())
        self.set_file("/boot/grub/grub.cfg", menu(grub_file()), 0o600)
        os.makedirs(os.path.join(self.root, "calls"))
        for name in PROGRAMS:
            self.add_program(name)
        self.set_services()
        self.add_program("update-grub", GRUB_REBUILD)
        self.add_program("grub-mkconfig", GRUB_REBUILD)

    def path(self, path):
        """Where PATH, a real path such as /etc/default/grub, is in the fake system"""
        return os.path.join(self.root, path.lstrip("/"))

    def set_file(self, path, data, mode=0o644):
        """The file at PATH, a real path, with DATA (text or bytes) and permissions MODE; or
        with DATA None, nothing there. Whatever was there goes first: a file, a link, a folder."""
        where = self.path(path)
        if os.path.lexists(where):
            if os.path.isdir(where) and not os.path.islink(where):
                shutil.rmtree(where)
            else:
                os.remove(where)
        if data is not None:
            write_bytes(where, data.encode() if isinstance(data, str) else data)
            os.chmod(where, mode)

    def set_link(self, path, target):
        """A link at PATH, a real path, to TARGET, in place of whatever was there"""
        self.set_file(path, None)
        os.symlink(target, self.path(path))

    def set_folder(self, path):
        """A folder at PATH, a real path, in place of whatever was there, with a file in it"""
        self.set_file(path, None)
        write(os.path.join(self.path(path), "inside"), "")

    def rebuild_menu(self):
        """/boot/grub/grub.cfg as the fake update-grub builds it from /etc/default/grub now"""
        with open(self.path("/etc/default/grub"), "rb") as f:
            self.set_file("/boot/grub/grub.cfg", menu(f.read()), 0o600)

    def set_boot_service(self):
        """egpu-linklock v4's boot service, as its install left it"""
        self.set_file("/etc/udev/rules.d/99-egpu-linklock.rules", V4_RULE)
        self.set_file("/etc/systemd/system/egpu-linklock.service", V4_UNIT)

    def snapshot(self):
        """Everything in the folders prepare and restore change, by path from the fake system's
        root: ("file", permissions, bytes), ("link", target), ("folder", permissions) or
        ("other", permissions)"""
        found = {}
        for changed in CHANGED:
            for folder, folders, files in os.walk(os.path.join(self.root, changed)):
                for name in folders + files:
                    path = os.path.join(folder, name)
                    st = os.lstat(path)
                    mode = stat.S_IMODE(st.st_mode)
                    if stat.S_ISLNK(st.st_mode):
                        state = ("link", os.readlink(path))
                    elif stat.S_ISDIR(st.st_mode):
                        state = ("folder", mode)
                    elif stat.S_ISREG(st.st_mode):
                        with open(path, "rb") as f:
                            state = ("file", mode, f.read())
                    else:
                        state = ("other", mode)
                    found[os.path.relpath(path, self.root)] = state
        return found

    def add_program(self, name, script=None, installed=True):
        """The fake program NAME, ROOT/usr/bin/NAME, which run.sh mounts over /usr/bin/NAME. It
        records each call (calls()), then runs SCRIPT, bash code, and exits with 0 unless SCRIPT
        exits otherwise. A fake that isn't INSTALLED can't be executed, as if the real program
        were missing, and records nothing."""
        path = os.path.join(self.root, "usr", "bin", name)
        write(path, "#!/usr/bin/bash\n"
                    f"# A fake {name} (fakesys.py): run.sh mounts it over /usr/bin/{name}.\n"
                    f"fake_root={shlex.quote(self.root)} fake_name={shlex.quote(name)}\n"
                    f"source {shlex.quote(PROGRAM_SH)}\n")
        os.chmod(path, 0o755 if installed else 0o644)
        script_path = os.path.join(self.root, "programs", f"{name}.sh")
        if script is not None:
            write(script_path, script)
        elif os.path.exists(script_path):
            os.remove(script_path)

    def add_v4_programs(self):
        """Fakes of the programs v4 runs and egpuctl doesn't, setpci, logger and dmesg
        (v4tools.py), each a Python script mounted over the real one. They record no calls. And
        ROOT/tmp, for v4's TMPDIR."""
        os.makedirs(self.path("/tmp"), exist_ok=True)
        for name in V4_PROGRAMS:
            path = os.path.join(self.root, "usr", "bin", name)
            write(path, "#!/usr/bin/python3 -IBS\n"
                        f"# A fake {name} for v4 (v4tools.py): run.sh mounts it over "
                        f"/usr/bin/{name}.\n"
                        "import sys\n"
                        f"sys.path.insert(0, {HERE!r})\n"
                        "import v4tools\n"
                        f"v4tools.main({name!r})\n")
            os.chmod(path, 0o755)

    def add_v4_path(self):
        """ROOT/v4bin, v4's PATH in the comparison harness: a link to each program v4 runs, as
        /usr/bin has it in the test's namespace, but none to a fake that isn't installed. In
        /usr/bin that fake is a file v4 can't execute, and bash's command -v reports such a file
        as found, where a system without the program has none."""
        folder = self.path("/v4bin")
        if os.path.lexists(folder):
            shutil.rmtree(folder)
        os.makedirs(folder)
        for name in V4_USES:
            fake = os.path.join(self.root, "usr", "bin", name)
            if not os.path.exists(fake) or os.access(fake, os.X_OK):
                os.symlink(f"/usr/bin/{name}", os.path.join(folder, name))

    def simulate(self, **scenario):
        """The hardware simulator (hardware.py) plays the hardware's part in this system's runs,
        as SCENARIO says: hardware.json, with this laptop's GPU, the port above it and the box"""
        members = dict(gpu=GPU, port=PORT, box=SWITCH)
        members.update(scenario)
        write(os.path.join(self.root, "hardware.json"), json.dumps(members))

    def set_services(self, enabled=(), active=()):
        """systemctl's answers: is-enabled succeeds for the units in ENABLED, is-active for
        those in ACTIVE, and both fail for any other, as for a unit that isn't installed"""
        def units(names):
            return " ".join(shlex.quote(name) for name in names)
        self.add_program("systemctl", f"enabled=({units(enabled)}) active=({units(active)})\n"
                         'case $1 in\n'
                         '    is-enabled) list=("${enabled[@]}") yes=enabled no=not-found rc=4 ;;\n'
                         '    is-active) list=("${active[@]}") yes=active no=inactive rc=3 ;;\n'
                         '    *) exit 1 ;;\n'
                         'esac\n'
                         'for unit in "${list[@]}"; do\n'
                         '    [[ $2 == "$unit" ]] && { echo "$yes"; exit 0; }\n'
                         'done\n'
                         'echo "$no"\n'
                         'exit "$rc"\n')

    def set_block_file(self, text):
        """/etc/modprobe.d/egpu-linklock.conf with TEXT, or None to remove it"""
        path = os.path.join(self.modprobe_d, BLOCK_FILE)
        if os.path.lexists(path):
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            else:
                os.remove(path)
        if text is not None:
            write(path, text)

    def set_softdep_file(self, text):
        """/etc/modprobe.d/egpuctl-softdep.conf with TEXT, or None to remove it"""
        self.set_file(f"/etc/modprobe.d/{SOFTDEP_FILE}", text)

    def set_driver_620(self, utils=True, module=True):
        """The NVIDIA driver 620's softdeps for nvidia, as on the laptop: UTILS, nvidia-utils.conf
        in /usr/lib/modprobe.d; MODULE, nvidia.ko's own in modules.softdep"""
        self.set_file("/usr/lib/modprobe.d/nvidia-utils.conf",
                      NVIDIA_UTILS_CONF if utils else None)
        self.set_file(f"/{kmod.MODULE_FOLDER}/modules.softdep",
                      MODULE_SOFTDEP if module else None)

    def set_show_depends(self, script):
        """What the fake modprobe does for --show-depends, in place of kmod.py: SCRIPT, bash
        code with the module in $2, or None for kmod.py again"""
        path = os.path.join(self.root, "programs", "modprobe-show-depends.sh")
        if script is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            write(path, script)

    def set_record(self, text):
        """The lock record, /run/egpuctl/state.json, with TEXT, or None to remove it"""
        path = os.path.join(self.run, "egpuctl", "state.json")
        if os.path.lexists(path):
            os.remove(path)
        if text is not None:
            write(path, text)

    def set_clock_record(self, text):
        """The clock record, /run/egpuctl/clocks.json, with TEXT, or None to remove it"""
        path = os.path.join(self.run, "egpuctl", "clocks.json")
        if os.path.lexists(path):
            os.remove(path)
        if text is not None:
            write(path, text)

    def hold_run_lock(self):
        """Takes the run lock, /run/egpuctl/lock, as another egpuctl would hold it, until the
        file this gives is closed. The folder and the file get the permissions egpuctl gives
        them."""
        folder = os.path.join(self.run, "egpuctl")
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o755)
        holder = open(os.path.join(folder, "lock"), "a", encoding="ascii")
        os.chmod(holder.name, 0o600)
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return holder

    def inode(self, address):
        """The inode number of the device's sysfs folder, as egpuctl sees it"""
        return os.stat(os.path.join(self.sys, self.devices[address])).st_ino

    def set_cmdline(self, text):
        write(os.path.join(self.root, "proc", "cmdline"), text + "\n")

    def set_kernel_log(self, data):
        """/dev/kmsg with DATA, text or bytes, such as kernel_log() gives"""
        self.set_file("/dev/kmsg", data)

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
        self.ids[address] = (vendor, device, class_)
        if config is None and pcie is not None:
            self.pcie[address] = pcie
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

    def set_pcie(self, address, **changes):
        """Changes the link registers of the PCI Express device at ADDRESS, such as aspm=2 or
        l1ss=0xf, and makes its config file again. self.pcie keeps what it holds."""
        self.pcie[address] = dataclasses.replace(self.pcie[address], **changes)
        self.set_config(address, config_space(*self.ids[address], self.pcie[address]).data)

    def set_power_control(self, address, value):
        """The device's power/control with VALUE, such as "on", or None for none there"""
        path = os.path.join(self.sys, self.devices[address], "power", "control")
        if value is None:
            os.remove(path)
        else:
            write(path, f"{value}\n")

    def set_power_state(self, address, value):
        """The device's power_state with VALUE, such as "D3hot", or None for none there"""
        path = os.path.join(self.sys, self.devices[address], "power_state")
        if value is None:
            os.remove(path)
        else:
            write(path, f"{value}\n")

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
    bound to the GPU, and the kernel log says when it loaded. CLX: thunderbolt's clx parameter
    (USB4 low-power states). LOCKED: the GPU link is locked at Gen4, as v4 leaves it."""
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
        system.set_kernel_log(kernel_log(*BOOT_LOG, (DRIVER_LOADED_AT, NVRM)))
    return system
