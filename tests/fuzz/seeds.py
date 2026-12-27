"""Writes the seeds of the fuzz targets, the inputs each starts from, to FOLDER/NAME.

Takes some of the seeds from the reference's fake system (fakesystem/fakesys.py) and writes the
others out here, so that each target starts from what egpuctl reads on the user's computer: its
command lines, sysfs values and paths, the lock record and the clock record, nvidia-smi's answers
and its list of supported clocks, the kernel's command line, the block file and the softdep file,
what modprobe --show-depends prints, the GRUB file, the kernel log and the eGPU path's
configuration spaces; with them go odd and wrong ones. A few more sit at the limits egpuctl keeps
(C2), so that inputs made from them cross them: an argument one character longer than egpuctl
shows, the most devices on a path, the longest string the JSON reader keeps, a kernel log line
longer than any record, a GRUB file over several of the chunks the menu's search reads, a list of
clocks longer than egpuctl keeps of a program's output. It is needed because a fuzzer that starts
from inputs a parser takes reaches deep into it at once, where random bytes would be refused at the
first one. check_fuzz.py imports it to write the seeds before each run, for the test fuzz and for
tools/fuzz.sh; run on its own, it writes them for a closer look at one input.

Usage: seeds.py FOLDER

Writes each target's seeds to FOLDER/NAME, one file each, named after what the seed is, replacing
what was there; then prints how many each target has, as JSON.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

# The folder this script is in.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "fakesystem"))
# fakesys is in tests/fakesystem, which the line above puts on the path.
import fakesys
from fakesys import GPU, GPU_AUDIO, PORT, ROOT_PORT, SWITCH

# The header line nvidia-smi printed on the user's computer for status's query on Nov 22
# (docs/hardware/program-readings.md).
SMI_HEADER = "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]"

# The line of values it printed with it.
SMI_VALUES = "4, 4, P8, 180 MHz, 405 MHz, 4.79 W"


def command_lines():
    """Returns fuzz_args's seeds: command lines, the ones egpuctl takes and wrong ones.

    Every command and action with its options, and wrong ones, each in its own way, as
    args_parse() refuses them; each line's arguments are joined with NUL bytes, as fuzz_args
    splits them. It is needed so that fuzz_args starts from every path through the grammar. It is
    used by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    lines = [
        ["link", "--lock", "4"],
        ["link", "--plan", "lock", "4"],
        ["link", "--lock", "4", "--json"],
        ["link", "--plan", "lock", "3", "--json", "--gpu", GPU, "--force"],
        ["status"],
        ["status", "--json", "--gpu", GPU],
        ["clock", "--lock", "low"],
        ["clock", "--unlock", "--json"],
        ["clock", "--plan", "lock", "none", "--gpu", GPU],
        ["clock", "--plan", "unlock"],
        ["link", "--unlock"],
        ["link", "--plan", "unlock", "--json", "--gpu", GPU, "--force"],
        ["system", "--prepare"],
        ["system", "--plan", "prepare", "--json"],
        ["system", "--restore"],
        ["system", "--plan", "restore"],
        ["help"],
        ["link", "help"],
        ["-h"],
        ["status", "--help"],
        ["help", "help"],
        ["version"],
        ["version", "--json"],
        # Wrong ones, each in its own way
        ["frobnicate"],
        ["run", "4", "none"],
        ["link", "--lock", "5"],
        ["link", "--lock"],
        ["link"],
        ["link", "--lock", "4", "--plan", "lock", "4"],
        ["link", "--plan", "prepare"],
        ["system", "--prepare", "--restore"],
        ["system", "--plan"],
        ["help", "link"],
        ["status", "--force"],
        ["status", "--gpu", "0000:03:00"],
        ["status", "--gpu"],
        ["version", "--json", "--json"],
        ["status", "a" * 41],
        ["status", "\x1b[31mred"],
        ["clock", "--lock", "p0"],
        ["clock", "--lock", "low", "--unlock"],
        ["clock", "--plan"],
        ["clock", "--unlock", "--force"],
        ["link", "--unlock", "4"],
        ["link", "--lock", "4", "--unlock"],
        ["link", "--plan", "unlock", "--unlock"],
    ]
    return [(" ".join(line)[:40], "\0".join(line).encode()) for line in lines]


def sysfs_values():
    """Returns fuzz_sysfs's seeds: values and links as egpuctl reads them in sysfs.

    A vendor, two classes, Y and N, power settings, the kernel's lockdown with and without
    integrity, and a driver's link, relative and absolute. It is needed so that fuzz_sysfs starts
    from what each parser and read takes. It is used by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    values = [
        "0x10de\n",
        "0x030000\n",
        "0x060400\n",
        "Y\n",
        "N\n",
        "on\n",
        "auto\n",
        "D0\n",
        "none [integrity] confidentiality\n",
        "[none] integrity confidentiality\n",
        "../../../../../../bus/pci/drivers/nvidia",
        "/sys/bus/pci/drivers/pcieport/",
    ]
    return [(value.strip(), value.encode()) for value in values]


def paths():
    """Returns fuzz_egpu's seeds: resolved sysfs paths of devices.

    The GPU's path on the reference, the iGPU's, a root port's, and paths of more devices than any
    path can have, EGPU_PATH_MAX (315), and of exactly that many. It is needed so that fuzz_egpu
    starts from the reference's path and from its limit. It is used by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    devices = "/sys/devices/pci0000:00"
    found = [
        ("the GPU", f"{devices}/{ROOT_PORT}/{SWITCH}/{PORT}/{GPU}"),
        ("the iGPU", f"{devices}/0000:00:08.1/0000:63:00.0"),
        ("a root port", f"{devices}/{ROOT_PORT}"),
        # More devices than any path can have, EGPU_PATH_MAX (315), and one fewer
        ("316 devices", devices + f"/{GPU}" * 316),
        ("315 devices", devices + f"/{GPU}" * 315),
    ]
    return [(name, path.encode()) for name, path in found]


def records():
    """Returns fuzz_record's seeds: lock records and clock records, most as egpuctl writes them.

    Lock records of a run that succeeded, of ones that failed after the lock, before it and
    before the GPU was found, of a later egpuctl, with the longest text; the unlock's record, and
    one with a GEN, which egpuctl refuses; a lock's with its action, which egpuctl reads but never
    writes; clock records of low and none, of a run that failed, and with the highest clocks. It is
    needed so that fuzz_record starts from every form a record takes. It is used by seeds() and
    json_lines().

    Returns:
        A list of (what it is, bytes).
    """
    found = [
        ("locked", fakesys.record()),
        ("failed after the lock", fakesys.record(ok=False, code="lock-not-taken", text="The link is at 32GT/s (Gen5), so the lock did not take effect. The driver was NOT loaded.")),
        ("failed before the lock", fakesys.record(ok=False, code="gpu-changed", port_lnkctl2=None, gpu_lnkctl2=None, text="The GPU 0000:03:00.0 went away\n\"?\"")),
        ("without the GPU", fakesys.record(ok=False, code="write-failed", gpu=None, inode=None, port=None, port_lnkctl2=None, gpu_lnkctl2=None)),
        ("from a later egpuctl", fakesys.record(more="a member this egpuctl doesn't know")),
        ("the longest text", fakesys.record(ok=False, code="interrupted", text="\x01" * 2047)),
        # The unlock's, and a lock's with its action
        ("unlocked", fakesys.unlock_record()),
        ("unlocked, with gen", fakesys.unlock_record(gen=4)),
        ("locked, its action given", fakesys.record(action="lock")),
        # The clock record
        ("clocks locked low", fakesys.clock_record()),
        ("clocks back at the defaults", fakesys.clock_record(clocks="none", memory=None, graphics=None, text="Clocks back at the driver's defaults")),
        ("clocks not set", fakesys.clock_record(ok=False, code="clocks-not-set", text="Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); both are back at the driver's defaults\n\"?\"")),
        ("the highest clocks", fakesys.clock_record(memory=999999999, graphics=999999999)),
    ]
    return [(name, line.encode()) for name, line in found]


# The member names fuzz_json.c gives the writer, in its order; None for none.
WRITER_NAMES = (None, "v", "event", "text", "ok", "port_lnkctl2", "a", "x_1")


def writer_ops(*ops):
    """Returns things for the writer to add, as fuzz_json.c reads them from its input.

    Each is a byte, its low 3 bits the kind and the next 3 the name, then what it adds: for a
    string, its length, in one byte, or in two if bit 6 is set, then its bytes; for a number, 8
    bytes; a flag is bit 7 itself. It is needed to write seeds that reach the writer's every case.
    It is used by json_lines().

    Args:
        *ops: each a tuple (kind, name, value): the kind 0 a string, 1 a number, 2 a flag, 3 null,
            4 and 5 an object begun and ended, 6 and 7 an array; the name one of WRITER_NAMES.

    Returns:
        The bytes.
    """
    out = b""
    for kind, name, value in ops:
        byte = kind | WRITER_NAMES.index(name) << 3
        if kind == 0:
            data = value.encode("latin-1")
            if len(data) > 255:
                out += bytes([byte | 0x40]) + len(data).to_bytes(2, "big")
            else:
                out += bytes([byte, len(data)])
            out += data
        elif kind == 1:
            out += bytes([byte]) + value.to_bytes(8, "little", signed=True)
        else:
            out += bytes([byte | (0x80 if value else 0)])
    return out


def json_lines():
    """Returns fuzz_json's seeds: lines as egpuctl writes them, and things for the writer to add.

    The records, lines --json prints, the ends of the numbers' range, an empty object and the
    longest string the reader keeps; then, for the writer, a result line as status's with an
    object and an array in it, a flat one, and one too long. It is needed so that fuzz_json
    starts from what the reader takes and from what reaches the writer's every case. It is used
    by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    found = [line for _, line in records()]
    found += [
        b'{"v":1,"event":"result","ok":true,"code":"done","text":"egpuctl 1.0.0-dev (interface 1)","version":"1.0.0-dev","interface":1}\n',
        b'{"v":1,"event":"step","n":1,"total":5,"title":"Keep the path awake"}',
        b'{"v":1,"event":"warn","text":"ASPM was re-enabled on 0000:03:00.0\\u001b\\ufffd"}',
        b'{"a":-9223372036854775808,"b":9223372036854775807,"c":null,"d":false,"e":""}',
        b"{}",
        # The longest string the reader keeps
        b'{"text":"' + b"x" * 2047 + b'"}',
        # For the writer: a result line as status's, nested; a flat one; one too long
        writer_ops((1, "v", 1), (0, "event", "result"), (2, "ok", True), (0, "text", "Status of the eGPU at 0000:03:00.0\x1b\xff\"\\"), (4, "a", None), (1, "port_lnkctl2", 36), (3, "x_1", None), (5, None, None), (6, "x_1", None), (0, None, "0000:03:00.0"), (2, None, False), (7, None, None)),
        writer_ops((1, "v", -9223372036854775808), (0, "text", "a\nb\tc\rd\x7f"), (3, "a", None)),
        writer_ops((0, "text", "\x01" * 3000)),
    ]
    return [(f"line {i}", line) for i, line in enumerate(found)]


def smi_outputs():
    """Returns fuzz_nvidia's seeds: what nvidia-smi printed for status's query and clock's list.

    status's query on the reference, locked and idle, with values the GPU doesn't support, and
    without a GPU; then the reference's list of supported clocks as clock asks for it, as program.c
    keeps it, its lowest pairs, one pair, with its header, with Windows line breaks, with leading
    zeros and the highest clocks, with values the GPU doesn't support, and lists longer than the
    65535 bytes egpuctl keeps of a program's output and just within them. It is needed so that
    fuzz_nvidia starts from what both readers take, and from the limit of what is kept. It is used
    by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    found = [
        ("status's query", f"{SMI_HEADER}\n{SMI_VALUES}"),
        ("locked and idle", f"{SMI_HEADER}\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W"),
        ("not supported", f"{SMI_HEADER}\n[Not Supported], [N/A], P0, 0 MHz, 0 MHz, [N/A]"),
        ("no GPU", "No devices were found"),
    ]
    # clock's list of supported clocks: the reference's, as it asks for it
    listed = fakesys.supported_clocks()
    first = listed.splitlines(keepends=True)
    found += [
        ("the reference's clocks", listed),
        ("the reference's clocks, as program.c keeps them", listed.rstrip("\n")),
        ("the reference's lowest", "".join(first[-3:])),
        ("one pair", "405, 180"),
        ("with its header and units", open(fakesys.SUPPORTED_CLOCKS, encoding="ascii").read()),
        ("Windows line breaks", "".join(first[:20]).replace("\n", "\r\n")),
        ("leading zeros and the highest", "0405, 0180\n999999999, 999999999\n"),
        ("not supported", "[N/A], [N/A]"),
        # More than the 65535 bytes egpuctl keeps of a program's output, and just within them
        ("over 64 KiB", listed * 4),
        ("just within 64 KiB", (listed * 4)[:65535].rsplit("\n", 1)[0]),
    ]
    return [(name, text.encode()) for name, text in found]


def show_depends(scratch):
    """Returns what the fake modprobe's --show-depends prints for each of the four modules.

    On the reference with the NVIDIA driver 620, before the softdep file and after it, as program.c
    keeps it: kmod.py's output, which check_fakesys.py compares with what modprobe printed on the
    user's computer. Each fake system is built in a folder of its own in SCRATCH, and removed. It
    is needed so that fuzz_host starts from what host_parse_depends() reads on the user's computer.
    It is used by host_files().

    Args:
        scratch: a folder to build the fake systems in.

    Returns:
        A list of (what it is, text).
    """
    found = []
    for label, softdep in (("the driver 620", None), ("with the softdep file", fakesys.SOFTDEP)):
        folder = tempfile.mkdtemp(dir=scratch)
        try:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            system.set_driver_620()
            system.set_softdep_file(softdep)
            for module in ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"):
                out, _, _ = fakesys.kmod.show_depends(system.root, module)
                found.append((f"--show-depends {module}, {label}", out.rstrip("\n")))
        finally:
            shutil.rmtree(folder)
    return found


def host_files(scratch):
    """Returns fuzz_host's seeds: the kernel's command line, the block files and modprobe's output.

    The reference's command line; the block file as it is, without its line break, with more lines
    and with NUL bytes; another block; the softdep file with and without its line break; what
    modprobe --show-depends prints on the user's computer; and an install line that loads nvidia,
    and a builtin line of one of the four modules. It is needed so that fuzz_host starts from what
    each of host.c's tests reads. It is used by seeds().

    Args:
        scratch: a folder to build the fake systems in.

    Returns:
        A list of (what it is, bytes).
    """
    found = [
        ("the kernel's command line", fakesys.CMDLINE + "\n"),
        ("the block file", fakesys.BLOCK_TEXT),
        ("the block file, its line break removed", fakesys.BLOCK_TEXT.rstrip("\n")),
        ("the block file with more lines", fakesys.BLOCK_TEXT + "\n\n\n"),
        ("the block file with NUL bytes", "\0" + fakesys.BLOCK_TEXT.replace("nvidia_drm", "nvidia\0_drm")),
        ("another block", "install nvidia /bin/true\n# install nvidia /bin/false\n"),
        ("the softdep file", fakesys.SOFTDEP),
        ("the softdep file, its line break removed", fakesys.SOFTDEP.rstrip("\n")),
        *show_depends(scratch),
        ("an install line that loads nvidia", "install /sbin/modprobe --ignore-install nvidia NVreg_TemporaryFilePath=/var/tmp "),
        ("builtin nvidia", "builtin nvidia_uvm\ninstall /bin/false "),
    ]
    return [(name, text.encode()) for name, text in found]


def grub_files():
    """Returns fuzz_grub's seeds: /etc/default/grub as egpuctl finds it, and GRUB's menu.

    The file as the reference has it and fresh, in double quotes, with Windows line breaks, without
    its last line break, with the parameters twice; the menu; and a file over several of the chunks
    the menu's search reads, in lines of digits that don't repeat, so that what straddles the end
    of a chunk is found there or nowhere. It is needed so that fuzz_grub starts from what each edit
    and the search take. It is used by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    grub = fakesys.grub_file()
    fresh = fakesys.grub_file(params=False)
    found = [
        ("as the reference has it", grub),
        ("fresh", fresh),
        ("in double quotes", fresh.replace("DEFAULT='quiet splash udev.log_priority=3'", 'DEFAULT="quiet splash udev.log_priority=3"')),
        ("Windows line breaks", fresh.replace("\n", "\r\n")),
        ("no last line break", fresh.rstrip("\n")),
        ("the parameters twice", grub.replace("splash", fakesys.PARAMS + " splash")),
        ("the menu", fakesys.menu(grub).decode()),
        # Over several of the chunks the menu's search reads, in lines of digits that don't
        # repeat, so what straddles the end of a chunk is found there or nowhere
        ("a long one", grub + "".join(f"# {hashlib.sha1(str(i).encode()).hexdigest()}\n" for i in range(300))),
    ]
    return [(name, text.encode()) for name, text in found]


def kernel_logs():
    """Returns fuzz_kmsg's seeds: the kernel's log as /dev/kmsg gives it.

    The reference's boot with the driver loaded and without; a record with a caller field; the
    longest line kept, of KMSG_LINE_SIZE bytes; and a line one byte longer, which is no record and
    is passed over. It is needed so that fuzz_kmsg starts from the log it reads, and from its
    limit. It is used by seeds().

    Returns:
        A list of (what it is, bytes).
    """
    boot = fakesys.BOOT_LOG
    loaded = (fakesys.DRIVER_LOADED_AT, fakesys.NVRM)
    found = [
        ("the driver loaded", fakesys.kernel_log(*boot, loaded).encode()),
        ("the driver not loaded", fakesys.kernel_log(*boot).encode()),
        ("a caller field", b"6,1,9512345,-,caller=T1;" + fakesys.NVRM.encode() + b"\n"),
        # The longest line kept, of KMSG_LINE_SIZE bytes, and one a byte longer: no record, passed
        # over
        ("the longest line", b"6,1,1,-;" + b"x" * (16384 - 8 - len(fakesys.NVRM)) + fakesys.NVRM.encode() + b"\n6,2,2000000,-;N\n"),
        ("a line too long", b"6,1,1,-;" + b"x" * (16385 - 8 - len(fakesys.NVRM)) + fakesys.NVRM.encode() + b"\n6,2,2000000,-;N\n"),
    ]
    return found


def config_spaces(scratch):
    """Returns fuzz_pcie's seeds: configuration spaces of PCI devices.

    Those of the reference's eGPU path, as the fake system has them, and of a device with L1 PM
    Substates, of one without PCI Express, and the header alone. The fake system is built in a
    folder of its own in SCRATCH, and removed. It is needed so that fuzz_pcie starts from devices
    whose capabilities the reader finds. It is used by seeds().

    Args:
        scratch: a folder to build the fake system in.

    Returns:
        A list of (what it is, bytes).
    """
    folder = tempfile.mkdtemp(dir=scratch)
    try:
        system = fakesys.reference(fakesys.FakeSystem(os.path.join(folder, "root")))
        system.add_device("0000:40:00.0", None, fakesys.NVIDIA, 0x2d04, fakesys.VGA, pcie=fakesys.Pcie(fakesys.TYPE_ENDPOINT, max_speed=4, max_width=4, speed=4, width=4, target=4, aspm=3, l1ss=0x4000000f))
        found = []
        for address in (ROOT_PORT, SWITCH, PORT, GPU, GPU_AUDIO, "0000:40:00.0"):
            with open(system.config_path(address), "rb") as f:
                found.append((address, f.read()))
    finally:
        shutil.rmtree(folder)
    plain = fakesys.config_space(fakesys.INTEL, 0x1234, fakesys.USB).data
    found += [("no PCI Express", bytes(plain)), ("the header alone", bytes(plain[:64]))]
    return found


def seeds(scratch):
    """Returns every target's seeds.

    It is needed to have them all in one place, by the targets' names. It is used by write().

    Args:
        scratch: a folder to build the fake systems in.

    Returns:
        A dict {name: [(what it is, bytes), ...]}, with an entry for each target.
    """
    return {
        "args": command_lines(),
        "egpu": paths(),
        "grub": grub_files(),
        "host": host_files(scratch),
        "json": json_lines(),
        "kmsg": kernel_logs(),
        "nvidia": smi_outputs(),
        "pcie": config_spaces(scratch),
        "record": records(),
        "sysfs": sysfs_values(),
    }


def write(folder):
    """Writes every target's seeds to FOLDER/NAME, replacing what was there.

    Each seed is a file named after its number and what it is. It is needed so that the targets
    read their seeds from folders, as libFuzzer and replay.c take them. It is used by
    check_fuzz.py before each run, and when the script runs on its own.

    Args:
        folder: the folder to write to; FOLDER/NAME is made for each target.

    Returns:
        A dict {name: how many seeds it has}.
    """
    os.makedirs(folder, exist_ok=True)
    every = seeds(folder)
    for name, found in every.items():
        target = os.path.join(folder, name)
        shutil.rmtree(target, ignore_errors=True)
        os.makedirs(target)
        for i, (what, data) in enumerate(found):
            label = "".join(c if c.isalnum() else "-" for c in what)[:40]
            with open(os.path.join(target, f"{i:02d}-{label}"), "wb") as f:
                f.write(data)
    return {name: len(found) for name, found in every.items()}


if __name__ == "__main__":
    print(json.dumps(write(sys.argv[1])))
