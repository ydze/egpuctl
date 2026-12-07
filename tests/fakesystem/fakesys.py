"""The fake system the tests run on, laid out like the real one, and the laptop in it.

It builds, in a folder, the parts of /sys, /proc, /run, /dev, /etc, /usr and /boot that egpuctl
and v4 read or change, and a fake for every program egpuctl runs; run.sh mounts them over the
real paths in the test's namespace. It is needed because egpuctl has no test hooks (S5): the
build that is tested reads, writes and runs what is at the real paths, so the tests put fakes
there, and nothing real is read, written or run. Every test that runs egpuctl or v4 builds its
systems with it, and so do the fuzz targets' seeds and fuzz_pcie.

    system = FakeSystem(folder)       # a system with no PCI devices, prepared as v4 left it
    laptop(system, driver=False)      # this laptop with the eGPU connected

Each PCI device has a config file, its configuration space, which egpuctl reads through libpci
(config_space(), register_at()). Each program in /usr/bin that egpuctl runs has a fake, which
records its calls (calls()) and does what its test says (add_program()). /run holds the lock
record and the clock record; /etc/modprobe.d holds v4's block file, and where a test puts them,
the softdep file and the driver 620's softdeps, which the fake modprobe's --show-depends reads
(kmod.py). The other folders prepare and restore change are there too: /etc/default with the
GRUB file, /boot with the GRUB menu, which the fake update-grub and grub-mkconfig rebuild, the
folders of v4's boot service, and /usr/local/sbin; snapshot() tells what is in them. /dev/kmsg
is the kernel log (set_kernel_log()). hold_run_lock() takes egpuctl's run lock, as another
egpuctl would hold it. add_v4_programs() fakes the programs only v4 runs, and simulate() has
hardware.py play the hardware's part in a run.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import dataclasses
import fcntl
import json
import os
import shlex
import shutil
import stat

# The fake modprobe's --show-depends, kmod.py, next to this file.
import kmod

# The file run.sh looks for after it has mounted /sys, to know it mounted the fake.
MARKER = ".egpuctl-fake"

# The folder this file is in, with the rest of the fake system's scripts.
HERE = os.path.dirname(os.path.abspath(__file__))

# What every fake program does.
PROGRAM_SH = os.path.join(HERE, "program.sh")

# A program stuck in the kernel.
STUCK_PY = os.path.join(HERE, "stuck.py")

# The programs egpuctl runs (program.c), each faked at its path in /usr/bin.
PROGRAMS = ("journalctl", "sync", "modprobe", "udevadm", "nvidia-smi", "systemctl", "update-grub", "grub-mkconfig")

# The programs only v4 runs, faked by v4tools.py.
V4_PROGRAMS = ("setpci", "logger", "dmesg")

# Every program v4 runs, bash's builtins aside: its PATH in the comparison harness has a link to
# each that is installed (add_v4_path()).
V4_USES = ("bash", "env", "basename", "dirname", "readlink", "cat", "grep", "sed", "awk", "head", "tr", "sleep", "mkdir", "cp", "rm", "mktemp", "install", "mv") + PROGRAMS + V4_PROGRAMS

# v4's PARAMS: what prepare puts on the kernel's command line.
PARAMS = "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"

# The kernel's command line, /proc/cmdline, as this laptop boots with v4's parameters.
CMDLINE = f"BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 root=UUID=00000000-0000-0000-0000-000000000000 rw {PARAMS} quiet splash"

# The folders prepare and restore change, from the fake system's root; run.sh mounts each over the
# real one, and snapshot() tells what is in them.
CHANGED = ("etc/default", "etc/modprobe.d", "etc/systemd/system", "etc/udev/rules.d", "usr/local/sbin", "boot")

# The name of v4's block file, in /etc/modprobe.d.
BLOCK_FILE = "egpu-linklock.conf"

# v4's block file, as its install and prepare wrote it: MODCONF_TEXT and a line break.
V4_BLOCK = (
    '# Written by egpu-linklock ("install" or "prepare"); removed by "egpu-linklock uninstall".\n'
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
    '# it through nvidia-modprobe), so the eGPU stays untouched until "egpu-linklock run"\n'
    '# loads the driver on purpose with "modprobe --ignore-install".\n'
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n"
)

# The name of the softdep file, in /etc/modprobe.d, which makes v4's install lines apply when a
# module has a softdep.
SOFTDEP_FILE = "egpuctl-softdep.conf"

# The softdep file, as prepare writes it (HOST_SOFTDEP_TEXT in host.h), and as the user put it in
# place by hand on Nov 28, 2026.
SOFTDEP = (
    '# Written by "egpuctl prepare"; removed by "egpuctl undo".\n'
    "# modprobe skips a module's \"install\" line (egpu-linklock.conf) when the module has a softdep,\n"
    "# and it uses only the first softdep line it finds for a module, reading its files sorted by\n"
    "# name. nvidia.ko 620 brings its own softdep (modules.softdep), and\n"
    "# nvidia-utils.conf adds another. These empty ones come first, as this file's name sorts\n"
    '# before both, so the install lines apply again. "egpuctl run" loads the modules with\n'
    '# "modprobe --ignore-install", which skips their softdeps either way.\n'
    "softdep nvidia pre:\n"
    "softdep nvidia_modeset pre:\n"
    "softdep nvidia_drm pre:\n"
    "softdep nvidia_uvm pre:\n"
)

# The NVIDIA driver 620 on the laptop (Nov 28, 2026), each with a softdep for nvidia that makes
# modprobe skip its install line: nvidia-utils' /usr/lib/modprobe.d/nvidia-utils.conf, and
# nvidia.ko's own softdep, as depmod put it in modules.softdep (MODULE_SOFTDEP). The fake
# modprobe's --show-depends reads both (kmod.py); egpuctl reads neither.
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
    "options nvidia NVreg_TemporaryFilePath=/var/tmp\n"
)

# nvidia.ko's own softdep, in modules.softdep (see NVIDIA_UTILS_CONF).
MODULE_SOFTDEP = "softdep nvidia pre: ecdh_generic ecdsa_generic hmac x509_key_parser drbg jitterentropy_rng ghash_ce aesni_intel aes gcm ctr ghash\n"

# Where /dev/log leads on this machine, into /run: run.sh mounts the test's journal socket
# there, over an empty file in the fake /run.
JOURNAL_SOCKET = os.path.join("systemd", "journal", "dev-log")

# ---- the kernel log, /dev/kmsg: one line per record, "PRIORITY,SEQUENCE,MICROSECONDS,FLAGS;"
# and the message, then the record's dictionary, lines that start with a space. The real one
# gives one record per read(); the fake is a regular file, which a read() may split anywhere.

# The NVIDIA driver's first message, which v4's grep looked for.
NVRM = "NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04  Release Build  (builduser@manjaro)  Sat Oct 24 10:00:00 UTC 2026"

# When the driver loads in laptop(), in seconds after boot.
DRIVER_LOADED_AT = 9.512345


def kernel_log(*records):
    """Makes a kernel log, as /dev/kmsg gives it.

    Each record is a line with its number, from 0, and its time, at priority 6 (info), then its
    dictionary lines, each with a space before it. It is needed so that the tests can give
    egpuctl and v4 the kernel log they read the driver's load time from. It is used for every
    fake system's log, and by the tests that need another one.

    Args:
        *records: each a tuple (seconds after boot, message), or with a third member, a list
            of the record's dictionary lines.

    Returns:
        The log, as text.
    """
    lines = []
    for seq, (seconds, message, *dictionary) in enumerate(records):
        lines.append(f"6,{seq},{round(seconds * 1e6)},-;{message}\n")
        lines += [f" {line}\n" for line in (dictionary[0] if dictionary else ())]
    return "".join(lines)


# The start of this laptop's kernel log, as every fake system has it.
BOOT_LOG = (
    (0.0, "Linux version 7.2.9-1-MANJARO (builduser@manjaro) (gcc (GCC) 16.2.1) #1 SMP PREEMPT_DYNAMIC"),
    (0.0, f"Command line: {CMDLINE}"),
    (0.412345, "pci 0000:00:01.1: [1022:150a] type 01 class 0x060400 PCIe Root Port", ("SUBSYSTEM=pci", "DEVICE=+pci:0000:00:01.1")),
    (2.345678, "thunderbolt 0-2: new device found, vendor=0x47 device=0x6"),
)


def grub_file(params=True):
    """Makes /etc/default/grub as Manjaro writes it, in part, with or without v4's parameters.

    The parameters go where v4's prepare put them: at the start of GRUB_CMDLINE_LINUX_DEFAULT,
    in line 6, which this laptop has in single quotes. It is needed so that prepare and restore
    edit a GRUB file like the laptop's. It is used for every fake system, and by the tests of
    prepare and restore.

    Args:
        params: whether the parameters are there.

    Returns:
        The file, as text.
    """
    cmdline = (PARAMS + " " if params else "") + "quiet splash udev.log_priority=3"
    return (
        "# GRUB boot loader configuration\n"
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
        "GRUB_DISABLE_OS_PROBER=false\n"
    )


# The fake GRUB menu: what the fake update-grub and grub-mkconfig build from /etc/default/grub,
# its GRUB_CMDLINE_LINUX lines after this header, as egpuctl looks only for the parameters.
MENU_HEADER = "# A fake GRUB menu, built from /etc/default/grub\n"

# What both print on stderr while they build it, as the real ones do.
UPDATE_LINES = (
    "Generating grub configuration file ...",
    "Found linux image: /boot/vmlinuz-7.2-x86_64",
    "Found initrd image: /boot/amd-ucode.img /boot/initramfs-7.2-x86_64.img",
    "done",
)

# The fakes' script: grub-mkconfig writes where -o says, update-grub to /boot/grub/grub.cfg.
GRUB_REBUILD = (
    "menu=/boot/grub/grub.cfg\n"
    '[[ $fake_name == grub-mkconfig && $1 == -o ]] && menu=$2\n'
    f"echo {shlex.quote(UPDATE_LINES[0])} >&2\n"
    f"{{ printf '%s' {shlex.quote(MENU_HEADER)}\n"
    "  grep -a '^GRUB_CMDLINE_LINUX' /etc/default/grub; } > \"$menu.new\"\n"
    'chmod 600 "$menu.new"\n'
    'mv -f "$menu.new" "$menu"\n'
) + "".join(f"echo {shlex.quote(line)} >&2\n" for line in UPDATE_LINES[1:])


def lines(data):
    """Splits bytes into lines, as sed and awk read them: a last line may have no line break.

    It is needed so that menu() reads the GRUB file as the real tools would. It is used by
    menu().

    Args:
        data: the bytes.

    Returns:
        A list of the lines, as bytes, without their line breaks.
    """
    found = data.split(b"\n")
    if found[-1] == b"":
        found.pop()
    return found


def menu(grub):
    """Makes the menu the fake update-grub builds from a GRUB file.

    MENU_HEADER, then the file's lines that start with GRUB_CMDLINE_LINUX, each with its line
    break, as GRUB_REBUILD's grep gives them. It is needed so that a test knows what the menu
    must hold after a rebuild. It is used for every fake system's menu, and by the tests of
    prepare and restore.

    Args:
        grub: the bytes or text of /etc/default/grub.

    Returns:
        The menu, as bytes.
    """
    data = grub.encode() if isinstance(grub, str) else grub
    return MENU_HEADER.encode() + b"".join(line + b"\n" for line in lines(data) if line.startswith(b"GRUB_CMDLINE_LINUX"))


# The udev rule of egpu-linklock v4's boot service, as its install left it.
V4_RULE = (
    '# Written by "egpu-linklock install"; removed by "egpu-linklock uninstall".\n'
    "# When an NVIDIA GPU appears on the PCI bus (the eGPU, at boot or when plugged in), start\n"
    "# egpu-linklock.service, which locks its PCIe link speed and then loads the NVIDIA driver.\n"
    'ACTION=="add", SUBSYSTEM=="pci", ATTR{vendor}=="0x10de", ATTR{class}=="0x03*", TAG+="systemd", ENV{SYSTEMD_WANTS}+="egpu-linklock.service"\n'
)

# The systemd unit of v4's boot service, as its install left it with GEN 4.
V4_UNIT = (
    '# Written by "egpu-linklock install"; removed by "egpu-linklock uninstall".\n'
    "# Started by /etc/udev/rules.d/99-egpu-linklock.rules when the eGPU appears (at boot or when plugged in).\n"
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
    "TimeoutStartSec=60\n"
)


def write(path, text):
    """Writes a text file, with the folders it needs.

    It is needed to build the fake system's files. It is used for each of them.

    Args:
        path: the file's path.
        text: its text, plain ASCII.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(text)


def write_bytes(path, data):
    """Writes a file of bytes, with the folders it needs.

    It is needed for the files that aren't plain ASCII, such as config files. It is used for
    each of them.

    Args:
        path: the file's path.
        data: its bytes.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


# ---- PCI configuration space, as the kernel gives it to root in
# /sys/bus/pci/devices/ADDRESS/config: 4096 bytes for a PCI Express device, 256 for any other.
# The offsets are written here from the PCI and PCI Express specifications, apart from
# egpuctl's own, so the tests compare two readings of them.

# The size of a PCI Express device's configuration space, and of any other's.
CONFIG_SIZE, COMPATIBLE_SIZE = 0x1000, 0x100

# The header's registers: Vendor ID, Device ID, Command, Status, Class Code and Revision ID,
# Header Type, and the Capabilities Pointer.
VENDOR_ID, DEVICE_ID, COMMAND, STATUS, CLASS_REVISION, HEADER_TYPE, CAPABILITY_LIST = (0x00, 0x02, 0x04, 0x06, 0x08, 0x0e, 0x34)

# Status: Capabilities List.
STATUS_CAP_LIST = 0x0010

# The capability IDs of power management, MSI and PCI Express.
CAP_PM, CAP_MSI, CAP_EXP = 0x01, 0x05, 0x10

# The extended capability IDs of AER and L1 PM Substates.
EXT_CAP_AER, EXT_CAP_L1PM = 0x0001, 0x001e

# The Device/Port Types of the PCI Express capability.
TYPE_ENDPOINT, TYPE_LEGACY_ENDPOINT, TYPE_ROOT_PORT, TYPE_UPSTREAM, TYPE_DOWNSTREAM = 0, 1, 4, 5, 6

# Where a fake device has its capabilities, each pointing to the next: power management, MSI
# and PCI Express, then the extended ones, AER and L1 PM Substates.
PM_AT, MSI_AT, EXP_AT, AER_AT, L1PM_AT = 0x40, 0x50, 0x70, 0x100, 0x148


@dataclasses.dataclass
class Pcie:
    """A PCI Express device's link, as its registers hold it.

    Speeds are generations, 1 (2.5 GT/s) to 5 (32 GT/s). config_space() makes a device's
    registers from it, and set_pcie() changes it.

    Attributes:
        type: PCI Express Capabilities: Device/Port Type.
        max_speed: Link Capabilities: Max Link Speed.
        max_width: Link Capabilities: Maximum Link Width.
        speed: Link Status: Current Link Speed.
        width: Link Status: Negotiated Link Width.
        target: Link Control 2: Target Link Speed.
        autonomous: Link Control 2: False if Hardware Autonomous Speed Disable is set.
        aspm: Link Control: ASPM Control, 0 (off) to 3 (L0s and L1).
        dll_reporting: Link Capabilities: Data Link Layer Link Active Reporting Capable.
        dll_active: Link Status: Data Link Layer Link Active.
        training: Link Status: Link Training.
        l1ss: L1 PM Substates Control 1, or None without that capability.
        l1ss_supported: L1 PM Substates Capabilities, which v4 read instead.
    """
    type: int
    max_speed: int
    max_width: int
    speed: int
    width: int
    target: int
    autonomous: bool = True
    aspm: int = 0
    dll_reporting: bool = False
    dll_active: bool = False
    training: bool = False
    l1ss: int | None = None
    l1ss_supported: int = 0x1f

    def registers(self):
        """Gives the registers egpuctl reads in the device's capabilities, with their values.

        A few bits egpuctl ignores are set, as real devices have them. It is needed to build the
        device's configuration space, and so that a test knows what each register holds. It is
        used by config_space().

        Returns:
            A dict: each register's name in setpci's notation -> a tuple (the capability it
            lies in, its offset in it, its width, its value).
        """
        regs = {
            # Version 2
            "CAP_EXP+02.w": (CAP_EXP, 0x02, 2, 0x0002 | self.type << 4),
            # With ASPM L0s and L1 Support
            "CAP_EXP+0c.l": (CAP_EXP, 0x0c, 4, self.max_speed | self.max_width << 4 | 0x0c00 | (0x00100000 if self.dll_reporting else 0)),
            # With Common Clock Configuration
            "CAP_EXP+10.w": (CAP_EXP, 0x10, 2, 0x0040 | self.aspm),
            # With Slot Clock Configuration
            "CAP_EXP+12.w": (CAP_EXP, 0x12, 2, self.speed | self.width << 4 | 0x1000 | (0x0800 if self.training else 0) | (0x2000 if self.dll_active else 0)),
            "CAP_EXP+30.w": (CAP_EXP, 0x30, 2, self.target | (0 if self.autonomous else 0x0020)),
        }
        if self.l1ss is not None:
            regs["ECAP_L1PM+04.l"] = (EXT_CAP_L1PM, 0x04, 4, self.l1ss_supported)
            regs["ECAP_L1PM+08.l"] = (EXT_CAP_L1PM, 0x08, 4, self.l1ss)
        return regs


class Config:
    """A configuration space, as bytes, with registers written little-endian.

    Attributes:
        data: the bytes.
    """

    def __init__(self, size):
        """Makes a configuration space of zeros.

        It is needed before config_space() writes the registers. It is used once for each
        device.

        Args:
            size: its size in bytes.
        """
        self.data = bytearray(size)

    def put(self, offset, width, value):
        """Writes a register.

        It is needed to lay out a device's registers. It is used by config_space().

        Args:
            offset: the register's offset.
            width: its width in bytes.
            value: its value.

        Raises:
            ValueError: the register lies past the end, where a bytearray would grow and hide
                the mistake.
        """
        if offset + width > len(self.data):
            raise ValueError(f"{width} bytes at 0x{offset:x} are past the end")
        self.data[offset:offset + width] = value.to_bytes(width, "little")

    def get(self, offset, width):
        """Reads a register.

        It is needed by the tests that look at a register they laid out. It is used by them.

        Args:
            offset: the register's offset.
            width: its width in bytes.

        Returns:
            Its value.
        """
        return int.from_bytes(self.data[offset:offset + width], "little")


def config_space(vendor, device, class_, pcie=None, exp_at=EXP_AT, l1pm_at=L1PM_AT):
    """Makes a device's configuration space: the header, and a PCI Express device's capabilities.

    A PCI Express device has power management, MSI and PCI Express capabilities, then AER and,
    if it has one, L1 PM Substates, each pointing to the next. It is needed so that egpuctl and
    v4 read a device's registers as libpci and setpci find them. It is used for each device
    added, and by the tests that lay out a configuration space of their own.

    Args:
        vendor: its vendor ID.
        device: its device ID.
        class_: its class code.
        pcie: its link, a Pcie, or None for a device that isn't PCI Express.
        exp_at: where the PCI Express capability lies.
        l1pm_at: where L1 PM Substates lies, if the device has it.

    Returns:
        The configuration space, a Config.
    """
    config = Config(CONFIG_SIZE if pcie else COMPATIBLE_SIZE)
    config.put(VENDOR_ID, 2, vendor)
    config.put(DEVICE_ID, 2, device)
    # Memory space, bus master
    config.put(COMMAND, 2, 0x0006)
    # Revision a1
    config.put(CLASS_REVISION, 4, class_ << 8 | 0xa1)
    # A bridge, or not
    config.put(HEADER_TYPE, 1, 1 if class_ >> 8 == 0x0604 else 0)
    if pcie is None:
        return config
    config.put(STATUS, 2, STATUS_CAP_LIST)
    config.put(CAPABILITY_LIST, 1, PM_AT)
    # Power management, version 3
    config.put(PM_AT, 4, 0x0003 << 16 | MSI_AT << 8 | CAP_PM)
    config.put(MSI_AT, 2, exp_at << 8 | CAP_MSI)
    # PCI Express, the last one
    config.put(exp_at, 2, CAP_EXP)
    regs = pcie.registers()
    # AER, version 2
    config.put(AER_AT, 4, (l1pm_at if pcie.l1ss is not None else 0) << 20 | 2 << 16 | EXT_CAP_AER)
    if pcie.l1ss is not None:
        # L1 PM Substates, the last one, version 1
        config.put(l1pm_at, 4, 1 << 16 | EXT_CAP_L1PM)
    for capability, offset, width, value in regs.values():
        config.put((exp_at if capability == CAP_EXP else l1pm_at) + offset, width, value)
    return config


def register_at(data, name):
    """Finds a register given in setpci's notation, such as "CAP_EXP+30.w", in a config space.

    It follows the capability lists as the PCI and PCI Express specifications lay them out,
    stopping at a loop or the end of the data. It is needed so that a test can tell what a write
    must leave in a config file, without egpuctl's own reading of it. It is used by the tests
    that check writes.

    Args:
        data: the configuration space, as bytes.
        name: the register, in CAP_EXP or ECAP_L1PM, of width w or l.

    Returns:
        A tuple (offset, width), or None if its capability isn't there.
    """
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
    """One call of a fake program, as program.sh recorded it.

    Attributes:
        name: the fake's name, such as "modprobe".
        path: the path it was started as.
        args: its arguments, after its name.
        env: its environment: "NAME=value" strings, in order.
        cwd: its working folder.
        fds: its open files: number -> what it is; not bash's own script (255).
        blocked: its blocked signals, as a bit mask (bit 0 is signal 1).
        ignored: its ignored signals, as a bit mask.
        pid: its process ID.
        group: its process group.
        session: its session.
    """
    name: str
    path: str
    args: list
    env: list
    cwd: str
    fds: dict
    blocked: int
    ignored: int
    pid: int
    group: int
    session: int


def _text(call, what):
    """Reads one file of a recorded call.

    It is needed because a call that ended early may not have written every file. It is used
    by calls().

    Args:
        call: the call's folder.
        what: the file's name.

    Returns:
        Its text, or "" if it wasn't written.
    """
    try:
        with open(os.path.join(call, what), "rb") as f:
            return f.read().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return ""


def calls(root):
    """Reads the calls the fake programs recorded in a fake system.

    It is needed so that a test can check which programs egpuctl ran, how, and with what. It is
    used by the tests after each run.

    Args:
        root: the fake system's root.

    Returns:
        A list of Call, in the order the calls started.
    """
    folder = os.path.join(root, "calls")
    found = []
    for n in sorted(int(name) for name in os.listdir(folder)):
        call = os.path.join(folder, str(n))
        signals = dict(line.split() for line in _text(call, "signals").splitlines())
        stat = _text(call, "stat")
        # After the name: state, parent, group, session
        ids = stat.rsplit(")", 1)[-1].split()
        fds = {}
        for line in _text(call, "fds").splitlines():
            number, _, target = line.partition(" ")
            # No target: it closed before find read it
            if target and number != "255":
                fds[int(number)] = target
        found.append(Call(name=_text(call, "name"), path=_text(call, "path"), args=_text(call, "args").split("\0")[:-1], env=_text(call, "environ").split("\0")[:-1], cwd=_text(call, "cwd").rstrip("\n"), fds=fds, blocked=int(signals.get("SigBlk:", "0"), 16), ignored=int(signals.get("SigIgn:", "0"), 16), pid=int(stat.split(" ", 1)[0] or 0), group=int(ids[2]) if len(ids) > 3 else 0, session=int(ids[3]) if len(ids) > 3 else 0))
    return found


def forget_calls(root):
    """Forgets the calls recorded in a fake system, so the next run's are its own.

    It is needed because a test may run several programs on one fake system. It is used before
    each run.

    Args:
        root: the fake system's root.
    """
    folder = os.path.join(root, "calls")
    shutil.rmtree(folder)
    os.mkdir(folder)


# What the laptop's nvidia-smi printed for --query-supported-clocks=memory,graphics --format=csv
# on Dec 3, once the link was locked: a header, then 1651 pairs of clocks, the lowest last.
SUPPORTED_CLOCKS = os.path.join(HERE, "supported-clocks.csv")


def supported_clocks():
    """Gives the laptop's list of clocks as clock asks for it, --format=csv,noheader,nounits.

    SUPPORTED_CLOCKS without its header and its units. It is needed so that the fake nvidia-smi
    answers clock with the laptop's own list. It is used by the tests of clock and the fuzz
    targets' seeds.

    Returns:
        The list, each line "MEMORY, GRAPHICS" and a line break.
    """
    with open(SUPPORTED_CLOCKS, encoding="ascii") as f:
        lines = f.read().splitlines()[1:]
    return "".join(line.replace(" MHz", "") + "\n" for line in lines)


def clock_record(**changes):
    """Makes a clock record's line, as egpuctl writes it (record.h).

    clock --lock low on this laptop's eGPU, with the changes given. It is needed so that the
    tests can put a clock record in /run, and know what one must hold. It is used by the tests
    of status and clock.

    Args:
        **changes: members to change; one set to None is left out.

    Returns:
        The line, with its line break.
    """
    members = dict(v=1, version="1.0.0-dev", time=1795433115, uptime=1618, gpu="0000:03:00.0", inode=0, clocks="low", memory=405, graphics=180, ok=True, code="done", text="Clocks locked low: memory 405 MHz, graphics 180 MHz")
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None}, separators=(",", ":")) + "\n"


def record(**changes):
    """Makes a lock record's line, as egpuctl writes it (record.h).

    A run that locked this laptop's eGPU at Gen4, with the changes given. It is needed so that
    the tests can put a lock record in /run, and know what one must hold. It is used by the
    tests of status, the lock and the unlock.

    Args:
        **changes: members to change; one set to None is left out.

    Returns:
        The line, with its line break.
    """
    members = dict(v=1, version="1.0.0-dev", time=1795432251, uptime=754, gpu="0000:03:00.0", inode=0, port="0000:02:00.0", gen=4, clocks="none", ok=True, code="done", text="Setup finished: Gen4 lock, clocks=none", port_lnkctl2=0x24, gpu_lnkctl2=0x24)
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None}, separators=(",", ":")) + "\n"


# The text of an unlock's record on this laptop.
UNLOCKED_TEXT = "Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0"


def unlock_record(**changes):
    """Makes an unlock's record, as egpuctl writes it (record.h).

    link --unlock that unlocked this laptop's eGPU, with the changes given. It is needed so that
    the tests can put an unlock's record in /run, and know what one must hold. It is used by the
    tests of status and the unlock.

    Args:
        **changes: members to change; one set to None is left out.

    Returns:
        The line, with its line break.
    """
    members = dict(v=1, version="1.0.0-dev", time=1795433400, uptime=1903, gpu="0000:03:00.0", inode=0, port="0000:02:00.0", action="unlock", ok=True, code="done", text=UNLOCKED_TEXT, port_lnkctl2=0x4, gpu_lnkctl2=0x5)
    members.update(changes)
    return json.dumps({k: v for k, v in members.items() if v is not None}, separators=(",", ":")) + "\n"


class FakeSystem:
    """A fake system in a folder, as v4 left this laptop, without PCI devices.

    It starts with the kernel's command line, lockdown off, the start of the laptop's kernel
    log, v4's block file, the GRUB file and its menu, the folders prepare and restore change,
    and a fake for each program egpuctl runs. A test then adds what it needs, devices
    (add_device(), laptop()), files, records and the fakes' scripts, and runs a program on it
    through run.sh.

    Attributes:
        root: the fake system's root, an absolute path.
        sys: its /sys.
        run: its /run.
        modprobe_d: its /etc/modprobe.d.
        devices: each PCI device's folder, relative to sys: address -> folder.
        pcie: each PCI device's link, if add_device() made its config from one: address ->
            Pcie.
        ids: each PCI device's IDs: address -> (vendor, device, class).
    """

    def __init__(self, folder):
        """Builds the fake system in a folder.

        It is needed before a test can add to it or run anything on it. It is used once for
        each fake system.

        Args:
            folder: the folder, which must not have the system's folders yet.
        """
        self.root = os.path.abspath(folder)
        self.sys = os.path.join(self.root, "sys")
        self.run = os.path.join(self.root, "run")
        self.modprobe_d = os.path.join(self.root, "etc", "modprobe.d")
        self.devices = {}
        self.pcie = {}
        self.ids = {}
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
        """Gives where a real path, such as /etc/default/grub, is in the fake system.

        It is needed so that a test names files by their real paths. It is used throughout.

        Args:
            path: the real path.

        Returns:
            The path in the fake system.
        """
        return os.path.join(self.root, path.lstrip("/"))

    def set_file(self, path, data, mode=0o644):
        """Puts a file at a real path, or nothing there.

        Whatever was there goes first: a file, a link, a folder. It is needed so that a test can
        give any file the content and permissions it needs. It is used throughout.

        Args:
            path: the real path.
            data: the file's text or bytes, or None for nothing there.
            mode: its permissions.
        """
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
        """Puts a link at a real path, in place of whatever was there.

        It is needed for the tests of a link where egpuctl expects a file. It is used by them.

        Args:
            path: the real path.
            target: the link's target.
        """
        self.set_file(path, None)
        os.symlink(target, self.path(path))

    def set_folder(self, path):
        """Puts a folder at a real path, with a file in it, in place of whatever was there.

        It is needed for the tests of a folder where egpuctl expects a file. It is used by them.

        Args:
            path: the real path.
        """
        self.set_file(path, None)
        write(os.path.join(self.path(path), "inside"), "")

    def rebuild_menu(self):
        """Rebuilds /boot/grub/grub.cfg from /etc/default/grub, as the fake update-grub would.

        It is needed after a test changes the GRUB file, so that the menu matches it. It is used
        by those tests.
        """
        with open(self.path("/etc/default/grub"), "rb") as f:
            self.set_file("/boot/grub/grub.cfg", menu(f.read()), 0o600)

    def set_boot_service(self):
        """Puts egpu-linklock v4's boot service in place, as its install left it.

        It is needed for the tests of what restore removes, and of what status says. It is used
        by them.
        """
        self.set_file("/etc/udev/rules.d/99-egpu-linklock.rules", V4_RULE)
        self.set_file("/etc/systemd/system/egpu-linklock.service", V4_UNIT)

    def snapshot(self):
        """Tells what is in the folders prepare and restore change.

        It is needed so that a test can compare them, byte for byte and with their permissions,
        before and after a run. It is used by the tests of prepare and restore, and of every
        run that must change none of them.

        Returns:
            A dict: each path, from the fake system's root -> ("file", permissions, bytes),
            ("link", target), ("folder", permissions) or ("other", permissions).
        """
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
        """Puts the fake of a program in ROOT/usr/bin, which run.sh mounts over the real one.

        The fake records each call (calls()), then runs the script given, bash code, and exits
        with 0 unless the script exits otherwise. A fake that isn't installed can't be executed,
        as if the real program were missing, and records nothing. It is needed so that egpuctl
        runs no real system program in a test, and the test sees each call. It is used for each
        program as the fake system is built, and by the tests that give a program a script.

        Args:
            name: the program's name in /usr/bin.
            script: the bash code it runs after recording its call, or None for none.
            installed: whether it can be executed.
        """
        path = os.path.join(self.root, "usr", "bin", name)
        text = (
            "#!/usr/bin/bash\n"
            f"# A fake {name} (fakesys.py): run.sh mounts it over /usr/bin/{name}.\n"
            f"fake_root={shlex.quote(self.root)} fake_name={shlex.quote(name)}\n"
            f"source {shlex.quote(PROGRAM_SH)}\n"
        )
        write(path, text)
        os.chmod(path, 0o755 if installed else 0o644)
        script_path = os.path.join(self.root, "programs", f"{name}.sh")
        if script is not None:
            write(script_path, script)
        elif os.path.exists(script_path):
            os.remove(script_path)

    def add_v4_programs(self):
        """Puts fakes of the programs v4 runs and egpuctl doesn't: setpci, logger and dmesg.

        Each is a Python script, mounted over the real one, that runs v4tools.py; they record
        no calls. ROOT/tmp is made too, for v4's TMPDIR. It is needed so that v4 runs on the
        fake system in the comparison harness. It is used for each of the harness's systems.
        """
        os.makedirs(self.path("/tmp"), exist_ok=True)
        for name in V4_PROGRAMS:
            path = os.path.join(self.root, "usr", "bin", name)
            text = (
                "#!/usr/bin/python3 -IBS\n"
                f"# A fake {name} for v4 (v4tools.py): run.sh mounts it over /usr/bin/{name}.\n"
                "import sys\n"
                f"sys.path.insert(0, {HERE!r})\n"
                "import v4tools\n"
                f"v4tools.main({name!r})\n"
            )
            write(path, text)
            os.chmod(path, 0o755)

    def add_v4_path(self):
        """Makes ROOT/v4bin, v4's PATH in the comparison harness.

        A link to each program v4 runs, as /usr/bin has it in the test's namespace, but none to
        a fake that isn't installed. In /usr/bin that fake is a file v4 can't execute, and
        bash's command -v reports such a file as found, where a system without the program has
        none. It is needed so that v4 finds a program missing exactly where the scenario says.
        It is used for each of the harness's systems.
        """
        folder = self.path("/v4bin")
        if os.path.lexists(folder):
            shutil.rmtree(folder)
        os.makedirs(folder)
        for name in V4_USES:
            fake = os.path.join(self.root, "usr", "bin", name)
            if not os.path.exists(fake) or os.access(fake, os.X_OK):
                os.symlink(f"/usr/bin/{name}", os.path.join(folder, name))

    def simulate(self, **scenario):
        """Has the hardware simulator, hardware.py, play the hardware's part in the runs.

        It writes ROOT/hardware.json, with this laptop's GPU, the port above it and the box
        unless the scenario says otherwise; run.sh starts the simulator when it is there. It is
        needed for the comparison harness. It is used for each of its systems.

        Args:
            **scenario: the scenario's members, as hardware.py reads them.
        """
        members = dict(gpu=GPU, port=PORT, box=SWITCH)
        members.update(scenario)
        write(os.path.join(self.root, "hardware.json"), json.dumps(members))

    def set_services(self, enabled=(), active=()):
        """Gives the fake systemctl its answers for is-enabled and is-active.

        Each succeeds for the units given, and fails for any other, as for a unit that isn't
        installed; any other command fails. It is needed for the warning about supergfxd,
        which v4 and egpuctl give. It is used as the fake system is built, and by the tests of
        that warning.

        Args:
            enabled: the units is-enabled finds enabled.
            active: the units is-active finds active.
        """
        def units(names):
            """Quotes unit names for a bash array.

            It is needed so that any name reaches systemctl's script as given. It is used for
            both lists.

            Args:
                names: the names.

            Returns:
                The names, each quoted, with a space between them.
            """
            return " ".join(shlex.quote(name) for name in names)
        script = (
            f"enabled=({units(enabled)}) active=({units(active)})\n"
            'case $1 in\n'
            '    is-enabled) list=("${enabled[@]}") yes=enabled no=not-found rc=4 ;;\n'
            '    is-active) list=("${active[@]}") yes=active no=inactive rc=3 ;;\n'
            '    *) exit 1 ;;\n'
            'esac\n'
            'for unit in "${list[@]}"; do\n'
            '    [[ $2 == "$unit" ]] && { echo "$yes"; exit 0; }\n'
            'done\n'
            'echo "$no"\n'
            'exit "$rc"\n'
        )
        self.add_program("systemctl", script)

    def set_block_file(self, text):
        """Puts the block file, /etc/modprobe.d/egpu-linklock.conf, in place, or removes it.

        It is needed for the tests of the block file's forms. It is used as the fake system is
        built, and by those tests.

        Args:
            text: its text, or None to remove it.
        """
        path = os.path.join(self.modprobe_d, BLOCK_FILE)
        if os.path.lexists(path):
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            else:
                os.remove(path)
        if text is not None:
            write(path, text)

    def set_softdep_file(self, text):
        """Puts the softdep file, /etc/modprobe.d/egpuctl-softdep.conf, in place, or removes it.

        It is needed for the tests of the block's check, and of prepare and restore. It is used
        by them.

        Args:
            text: its text, or None to remove it.
        """
        self.set_file(f"/etc/modprobe.d/{SOFTDEP_FILE}", text)

    def set_driver_620(self, utils=True, module=True):
        """Puts the NVIDIA driver 620's softdeps for nvidia in place, as on the laptop, or not.

        It is needed for the tests of the block's check, as either softdep makes modprobe skip
        nvidia's install line. It is used by them.

        Args:
            utils: whether nvidia-utils.conf is in /usr/lib/modprobe.d.
            module: whether nvidia.ko's own softdep is in modules.softdep.
        """
        self.set_file("/usr/lib/modprobe.d/nvidia-utils.conf", NVIDIA_UTILS_CONF if utils else None)
        self.set_file(f"/{kmod.MODULE_FOLDER}/modules.softdep", MODULE_SOFTDEP if module else None)

    def set_show_depends(self, script):
        """Gives the fake modprobe's --show-depends a script, in place of kmod.py, or kmod.py again.

        It is needed for the tests of modprobe failing, or printing what kmod never prints. It
        is used by them.

        Args:
            script: bash code, with the module in $2, or None for kmod.py again.
        """
        path = os.path.join(self.root, "programs", "modprobe-show-depends.sh")
        if script is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            write(path, script)

    def set_record(self, text):
        """Puts the lock record, /run/egpuctl/state.json, in place, or removes it.

        It is needed for the tests of what status, the lock and the unlock make of a record. It
        is used by them.

        Args:
            text: its text, or None to remove it.
        """
        path = os.path.join(self.run, "egpuctl", "state.json")
        if os.path.lexists(path):
            os.remove(path)
        if text is not None:
            write(path, text)

    def set_clock_record(self, text):
        """Puts the clock record, /run/egpuctl/clocks.json, in place, or removes it.

        It is needed for the tests of what status and clock make of a record. It is used by
        them.

        Args:
            text: its text, or None to remove it.
        """
        path = os.path.join(self.run, "egpuctl", "clocks.json")
        if os.path.lexists(path):
            os.remove(path)
        if text is not None:
            write(path, text)

    def hold_run_lock(self):
        """Takes the run lock, /run/egpuctl/lock, as another egpuctl would hold it.

        The folder and the file get the permissions egpuctl gives them. It is needed for the
        tests of busy (H7). It is used by them.

        Returns:
            The lock's file, open: the lock is held until it is closed.
        """
        folder = os.path.join(self.run, "egpuctl")
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o755)
        holder = open(os.path.join(folder, "lock"), "a", encoding="ascii")
        os.chmod(holder.name, 0o600)
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return holder

    def inode(self, address):
        """Gives the inode number of a device's sysfs folder, as egpuctl sees it.

        It is needed because the lock record keeps the GPU's. It is used by the tests that
        check a record.

        Args:
            address: the device's PCI address.

        Returns:
            The inode number.
        """
        return os.stat(os.path.join(self.sys, self.devices[address])).st_ino

    def set_cmdline(self, text):
        """Sets the kernel's command line, /proc/cmdline.

        It is needed for the tests of the boot blacklist. It is used as the fake system is
        built, and by those tests.

        Args:
            text: the command line, without its line break.
        """
        write(os.path.join(self.root, "proc", "cmdline"), text + "\n")

    def set_kernel_log(self, data):
        """Sets the kernel log, /dev/kmsg.

        It is needed for the tests of the driver's load time. It is used as the fake system is
        built, and by those tests.

        Args:
            data: the log, text or bytes, such as kernel_log() gives.
        """
        self.set_file("/dev/kmsg", data)

    def set_lockdown(self, mode):
        """Sets the kernel's lockdown mode, as the kernel writes it, the mode in brackets.

        It is needed for the tests of lockdown. It is used as the fake system is built, and by
        those tests.

        Args:
            mode: none, integrity or confidentiality.
        """
        levels = " ".join(f"[{m}]" if m == mode else m for m in ("none", "integrity", "confidentiality"))
        write(os.path.join(self.sys, "kernel", "security", "lockdown"), levels + "\n")

    def load_module(self, name, **parameters):
        """Shows a module as loaded: /sys/module/NAME, with its parameters.

        It is needed for the driver's modules and thunderbolt's clx parameter. It is used by
        laptop(), and by the tests of a loaded driver.

        Args:
            name: the module's name.
            **parameters: its parameters' values; True and False are written as Y and N.
        """
        folder = os.path.join(self.sys, "module", name)
        os.makedirs(folder, exist_ok=True)
        for parameter, value in parameters.items():
            if isinstance(value, bool):
                value = "Y" if value else "N"
            write(os.path.join(folder, "parameters", parameter), f"{value}\n")

    def add_device(self, address, parent, vendor, device, class_, driver=None, power_state="D0", control="auto", pcie=None, config=None):
        """Adds a PCI device, below a port or on the host bridge.

        Its folder under /sys/devices, its link in /sys/bus/pci/devices, its attributes, its
        config file, and its driver link if it has a driver. It is needed for every device of a
        test's system. It is used by laptop(), and by the tests that build systems of their own.

        Args:
            address: its PCI address.
            parent: the address of the port above it, or None for a root port on host bridge
                pci0000:00.
            vendor: its vendor ID.
            device: its device ID.
            class_: its class code.
            driver: the driver bound to it, or None.
            power_state: its power_state.
            control: its power/control.
            pcie: its link, a Pcie, or None for a device that isn't PCI Express.
            config: its configuration space, a Config, or None for what config_space() makes
                of its IDs and its link.
        """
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
        """Gives the path of a device's config file in the fake system.

        It is needed by the tests that read, change or remove one. It is used by them.

        Args:
            address: the device's PCI address.

        Returns:
            The path.
        """
        return os.path.join(self.sys, self.devices[address], "config")

    def patch_config(self, address, offset, width, value):
        """Changes some bytes of a device's config file.

        It is needed for the tests of registers egpuctl must read or reject. It is used by them.

        Args:
            address: the device's PCI address.
            offset: where the bytes start.
            width: how many there are.
            value: their value, little-endian.
        """
        with open(self.config_path(address), "r+b") as f:
            f.seek(offset)
            f.write(value.to_bytes(width, "little"))

    def set_config(self, address, data):
        """Replaces a device's config file, or removes it.

        It is needed for the tests of a config file cut short or missing. It is used by them.

        Args:
            address: the device's PCI address.
            data: the file's bytes, or None to remove it.
        """
        if data is None:
            os.remove(self.config_path(address))
        else:
            write_bytes(self.config_path(address), data)

    def set_pcie(self, address, **changes):
        """Changes the link registers of a PCI Express device, and makes its config file again.

        self.pcie keeps what the device holds. It is needed for the tests of ASPM, L1 PM
        Substates, speeds and a lock in place. It is used by them.

        Args:
            address: the device's PCI address.
            **changes: the fields of its Pcie to change, such as aspm=2 or l1ss=0xf.
        """
        self.pcie[address] = dataclasses.replace(self.pcie[address], **changes)
        self.set_config(address, config_space(*self.ids[address], self.pcie[address]).data)

    def set_power_control(self, address, value):
        """Sets a device's power/control, or removes it.

        It is needed for the tests of runtime power management. It is used by them.

        Args:
            address: the device's PCI address.
            value: such as "on", or None for none there.
        """
        path = os.path.join(self.sys, self.devices[address], "power", "control")
        if value is None:
            os.remove(path)
        else:
            write(path, f"{value}\n")

    def set_power_state(self, address, value):
        """Sets a device's power_state, or removes it.

        It is needed for the tests of power states other than D0. It is used by them.

        Args:
            address: the device's PCI address.
            value: such as "D3hot", or None for none there.
        """
        path = os.path.join(self.sys, self.devices[address], "power_state")
        if value is None:
            os.remove(path)
        else:
            write(path, f"{value}\n")

    def bind(self, address, driver):
        """Binds a device to a driver: its driver link, to /sys/bus/pci/drivers/DRIVER.

        It is needed because egpuctl reads a device's driver from that link. It is used by
        add_device() and laptop().

        Args:
            address: the device's PCI address.
            driver: the driver's name.
        """
        drivers = os.path.join(self.sys, "bus", "pci", "drivers", driver)
        os.makedirs(drivers, exist_ok=True)
        path = os.path.join(self.sys, self.devices[address])
        os.symlink(os.path.relpath(drivers, path), os.path.join(path, "driver"))


# The PCI classes of the fake devices: a PCI bridge, a VGA controller, a display controller, an
# audio device, and a USB controller (xHCI).
BRIDGE, VGA, DISPLAY, AUDIO, USB = 0x060400, 0x030000, 0x038000, 0x040300, 0x0c0330

# Their vendor IDs.
AMD, INTEL, NVIDIA = 0x1022, 0x8086, 0x10de

# This laptop's eGPU path (sysfs on the user's machine, 2026-11-22): root port 00:01.1, the
# box's switch with its upstream port 01:00.0 and downstream port 02:00.0, the GPU 03:00.0 and
# its audio function 03:00.1.
GPU, GPU_AUDIO, PORT, SWITCH, ROOT_PORT = ("0000:03:00.0", "0000:03:00.1", "0000:02:00.0", "0000:01:00.0", "0000:00:01.1")

# Its links, as v4 logged them on the user's machine (journalctl -t egpu-linklock, Nov 22):
#   GPU link now: 16GT/s (Gen4) x4   (GPU max 32GT/s (Gen5), port max 16GT/s (Gen4))
#   0000:02:00.0: target 16GT/s (Gen4), autonomous speed changes on; ASPM off; no L1 substates
#   0000:03:00.0: target 32GT/s (Gen5), autonomous speed changes on; ASPM off; no L1 substates
#   link 0000:00:01.1 -> 0000:01:00.0: port ASPM off, device ASPM off, no L1 substates
# and after the lock, "target 16GT/s (Gen4), autonomous speed changes OFF" on both. So ASPM is
# off, and no device on the path has L1 PM Substates. Assumed: the widths the devices could
# do, and the link from the root port to the box, a PCIe tunnel through USB4, which TUNNEL is.
TUNNEL = dict(max_speed=1, max_width=1, speed=1, width=1, target=1)

# The link of the GPU and of its audio function: Gen5 at most, Gen4 x4 now.
GPU_LINK = dict(max_speed=5, max_width=8, speed=4, width=4)


def laptop(system, box=True, driver=False, clx=False, locked=False):
    """Adds this laptop's devices to a fake system, and the eGPU's box if it is connected.

    The root port the box hangs on, the internal bridge with the Radeon iGPU and the USB
    controller, the thunderbolt module; with the box, its switch and four downstream ports, the
    GPU and its audio function. It is needed for every test that runs on this laptop. It is
    used by the tests, the harness and the fuzz targets' seeds.

    Args:
        system: the fake system, a FakeSystem.
        box: whether the eGPU box is connected.
        driver: whether the NVIDIA driver is loaded and bound to the GPU, and the kernel log
            says when it loaded.
        clx: thunderbolt's clx parameter (USB4 low-power states).
        locked: whether the GPU link is locked at Gen4, as v4 leaves it.

    Returns:
        The system.
    """
    system.add_device(ROOT_PORT, None, AMD, 0x150a, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, dll_reporting=True, dll_active=box, **TUNNEL))
    inside = dict(max_speed=4, max_width=16, speed=4, width=16, target=4)
    system.add_device("0000:00:08.1", None, AMD, 0x14eb, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_ROOT_PORT, **inside))
    system.add_device("0000:63:00.0", "0000:00:08.1", 0x1002, 0x150e, DISPLAY, driver="amdgpu", pcie=Pcie(TYPE_ENDPOINT, **inside))
    system.add_device("0000:63:00.4", "0000:00:08.1", AMD, 0x15b9, USB, driver="xhci_hcd", pcie=Pcie(TYPE_ENDPOINT, **inside))
    system.load_module("thunderbolt", clx=clx)
    if box:
        system.add_device(SWITCH, ROOT_PORT, INTEL, 0x5786, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_UPSTREAM, **TUNNEL))
        for port in (PORT, "0000:02:01.0", "0000:02:02.0", "0000:02:03.0"):
            # The other three have nothing below them
            up = port == PORT
            system.add_device(port, SWITCH, INTEL, 0x5786, BRIDGE, driver="pcieport", pcie=Pcie(TYPE_DOWNSTREAM, max_speed=4, max_width=4, speed=4 if up else 1, width=4 if up else 0, target=4, autonomous=not (locked and up), dll_reporting=True, dll_active=up))
        system.add_device(GPU, PORT, NVIDIA, 0x2d04, VGA, pcie=Pcie(TYPE_ENDPOINT, target=4 if locked else 5, autonomous=not locked, **GPU_LINK))
        system.add_device(GPU_AUDIO, PORT, NVIDIA, 0x22eb, AUDIO, driver="snd_hda_intel", pcie=Pcie(TYPE_ENDPOINT, target=5, **GPU_LINK))
    if driver:
        for module in ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"):
            system.load_module(module)
        if box:
            system.bind(GPU, "nvidia")
        system.set_kernel_log(kernel_log(*BOOT_LOG, (DRIVER_LOADED_AT, NVRM)))
    return system
