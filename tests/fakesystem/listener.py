"""A fake /dev/log for the tests: it keeps every message sent to it in a file.

It receives syslog datagrams on DIR/log.sock, which run.sh mounts over /dev/log in the test's
namespace, and appends each one to OUT as a JSON string, one per line, until it gets the stop
datagram. It is needed so that a test sees exactly what a program sent to the journal, and the
real journal gets nothing. run.sh starts it before anything else in the namespace and stops it
once its command has ended.

The socket is bound through a relative path, as a socket's path may have at most 108 bytes, and
DIR can be longer.

Usage: listener.py DIR OUT
       listener.py --stop DIR

The first form receives the messages; the second sends the stop datagram.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import socket
import sys

# The datagram that stops the listener: no program's message starts with a NUL byte.
STOP = b"\0stop\0"


def main():
    """Receives the messages, or sends the stop datagram, as the command line says.

    The messages are kept as sent, bytes that aren't UTF-8 among them, and each is flushed to
    OUT at once. It is needed so that the test reads every message in order, however its
    program ends. It runs once, as the script starts.
    """
    if sys.argv[1] == "--stop":
        os.chdir(sys.argv[2])
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(STOP, "log.sock")
        return
    directory, out = sys.argv[1], os.path.abspath(sys.argv[2])
    os.chdir(directory)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s, open(out, "a", encoding="utf-8") as f:
        s.bind("log.sock")
        while True:
            data = s.recv(1 << 17)
            if data == STOP:
                break
            f.write(json.dumps(data.decode("utf-8", "surrogateescape")) + "\n")
            f.flush()


main()
