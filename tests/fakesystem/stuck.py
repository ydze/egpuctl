"""A program stuck in the kernel, where no signal reaches it, as modprobe is when a driver hangs.

It mounts a FUSE file system on FOLDER and serves it from a process of its own, in a session of
its own, so the signals egpuctl sends to the program's process group don't reach the server.
The server answers the kernel's first request, INIT, then takes the next one, this program's
look-up of a file, and never answers it. The kernel waits for that answer: at first in a way
any signal ends, but once a signal has come, in a way none ends, so SIGKILL waits too. When the
program's parent, program_driver in egpuctl's place, has gone (or after 60 s, before the kernel
would report a hung task at 120 s), the server exits. That aborts the file system, and the program
dies of the SIGKILL that waited. It is needed to check that egpuctl abandons a program it can't
end, and goes on (R1). A fake program execs it in the test programs (check_programs.py), on the
fake system only, as root of the test's user namespace.

It never loads the fuse module: without FUSE in /proc/filesystems it exits at once.

Usage: stuck.py FOLDER

Exits with 3 without FUSE, and with 4 if the mount fails. Otherwise the SIGKILL ends it; if none
came before the server went, the look-up fails, and Python exits with 1. It would exit with 5 only
if the look-up found the file, which the server never says.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import ctypes
import os
import select
import struct
import sys

# The opcode of FUSE's first request, INIT.
FUSE_INIT = 26

# The version of the kernel's FUSE protocol the server answers INIT with: 7.31.
FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION = 7, 31

# The start of a request, struct fuse_in_header: its length, its opcode and its number; the rest
# isn't read.
REQUEST = struct.Struct("<IIQ")

# The header of a reply, struct fuse_out_header: its length, its error and the request's number.
REPLY = struct.Struct("<IiQ")

# The size of INIT's reply after its header, sizeof (struct fuse_init_out).
INIT_REPLY_SIZE = 64

# The size of a read of /dev/fuse, which needs room for any request.
BUFFER = 1 << 17

# The mount's flags: no set-user-ID programs, no device files.
MS_NOSUID, MS_NODEV = 0x2, 0x4

# How long the server waits for the program's parent to go, in seconds: well before the kernel
# would report a hung task, at 120 s.
SERVER_LIFETIME = 60


def serve(device, parent):
    """Answers INIT, then takes the program's look-up and never answers it.

    It waits until the parent has gone, or SERVER_LIFETIME has passed, then returns, and its
    process exits. It is needed so that the program stays stuck in the kernel for as long as its
    parent waits for it. It runs in the server's own process, in a session of its own.

    Args:
        device: the open /dev/fuse the file system was mounted with.
        parent: the process ID of the program's parent, program_driver, in egpuctl's place.
    """
    _, opcode, unique = REQUEST.unpack_from(os.read(device, BUFFER))
    if opcode != FUSE_INIT:
        return
    # struct fuse_init_out: major, minor, max_readahead, flags, max_background,
    # congestion_threshold, max_write, time_gran, then zeros
    reply = struct.pack("<IIIIHHII", FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION, 0, 0, 0, 0, 4096, 1)
    reply += bytes(INIT_REPLY_SIZE - len(reply))
    os.write(device, REPLY.pack(REPLY.size + len(reply), 0, unique) + reply)
    # The program's look-up, never answered
    os.read(device, BUFFER)
    try:
        egpuctl = os.pidfd_open(parent)
    except ProcessLookupError:
        # Gone already
        return
    select.select([egpuctl], [], [], SERVER_LIFETIME)


def main():
    """Mounts the file system, starts its server, and looks up a file in it.

    It is needed to get the program stuck in the kernel (see the script's docstring). It runs
    once, as the script starts.
    """
    folder = sys.argv[1]
    with open("/proc/filesystems", encoding="ascii") as f:
        if ["nodev", "fuse"] not in (line.split() for line in f):
            sys.exit(3)
    parent = os.getppid()
    os.makedirs(folder, exist_ok=True)
    device = os.open("/dev/fuse", os.O_RDWR)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p)
    options = f"fd={device},rootmode=40000,user_id=0,group_id=0".encode()
    if libc.mount(b"egpuctl-stuck", folder.encode(), b"fuse", MS_NOSUID | MS_NODEV, options):
        sys.exit(4)
    if os.fork() == 0:
        try:
            os.setsid()
            serve(device, parent)
        finally:
            os._exit(0)
    # The server's copy is then the only one: once the server exits, the file system aborts.
    os.close(device)
    os.stat(os.path.join(folder, "never"))
    # Not reached: once the server goes, the look-up fails
    sys.exit(5)


main()
