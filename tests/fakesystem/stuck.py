"""stuck.py FOLDER: a program stuck in the kernel, where no signal reaches it, as modprobe is
when a driver hangs while it loads (R1). A fake program execs it (check_programs.py), on the
fake system only, as root of its user namespace.

It mounts a FUSE file system on FOLDER and serves it from a process of its own, in a session of
its own, so the signals egpuctl sends to the program's process group don't reach the server.
The server answers the kernel's first request, INIT, then takes the next one, this program's
look-up of a file, and never answers it. The kernel waits for that answer: at first in a way any
signal ends, but once a signal has come, in a way none ends, so SIGKILL waits too. When egpuctl,
the program's parent, has gone (or after 60 s, before the kernel would report a hung task at
120 s), the server exits. That aborts the file system, and the program dies of the SIGKILL that
waited.

It never loads the fuse module: without FUSE in /proc/filesystems it exits with 3 at once.
"""
import ctypes
import os
import select
import struct
import sys

FUSE_INIT = 26
FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION = 7, 31
REQUEST = struct.Struct("<IIQ")   # struct fuse_in_header: len, opcode, unique, ...
REPLY = struct.Struct("<IiQ")     # struct fuse_out_header: len, error, unique
INIT_REPLY_SIZE = 64              # sizeof (struct fuse_init_out)
BUFFER = 1 << 17                  # a read of /dev/fuse needs room for any request
MS_NOSUID, MS_NODEV = 0x2, 0x4
SERVER_LIFETIME = 60


def serve(device, parent):
    _, opcode, unique = REQUEST.unpack_from(os.read(device, BUFFER))
    if opcode != FUSE_INIT:
        return
    # struct fuse_init_out: major, minor, max_readahead, flags, max_background,
    # congestion_threshold, max_write, time_gran, then zeros
    reply = struct.pack("<IIIIHHII", FUSE_KERNEL_VERSION, FUSE_KERNEL_MINOR_VERSION, 0, 0, 0, 0,
                        4096, 1)
    reply += bytes(INIT_REPLY_SIZE - len(reply))
    os.write(device, REPLY.pack(REPLY.size + len(reply), 0, unique) + reply)
    os.read(device, BUFFER)   # the program's look-up, never answered
    try:
        egpuctl = os.pidfd_open(parent)
    except ProcessLookupError:
        return                # gone already
    select.select([egpuctl], [], [], SERVER_LIFETIME)


def main():
    folder = sys.argv[1]
    with open("/proc/filesystems", encoding="ascii") as f:
        if ["nodev", "fuse"] not in (line.split() for line in f):
            sys.exit(3)
    parent = os.getppid()
    os.makedirs(folder, exist_ok=True)
    device = os.open("/dev/fuse", os.O_RDWR)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong,
                           ctypes.c_char_p)
    options = f"fd={device},rootmode=40000,user_id=0,group_id=0".encode()
    if libc.mount(b"egpuctl-stuck", folder.encode(), b"fuse", MS_NOSUID | MS_NODEV, options):
        sys.exit(4)
    if os.fork() == 0:
        try:
            os.setsid()
            serve(device, parent)
        finally:
            os._exit(0)
    os.close(device)   # the server's is the only one left: once it exits, the file system aborts
    os.stat(os.path.join(folder, "never"))
    sys.exit(5)        # not reached while the server runs


main()
