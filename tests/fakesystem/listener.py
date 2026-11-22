"""A fake /dev/log for the tests (see run.sh).

listener.py DIR OUT      receives syslog datagrams on DIR/log.sock and appends each one to
                         OUT as a JSON string, one per line, until it gets the stop datagram
listener.py --stop DIR   sends the stop datagram

The socket is bound through a relative path because a socket path may have at most 108
bytes, and DIR can be longer.
"""
import json
import os
import socket
import sys

STOP = b"\0stop\0"


def main():
    if sys.argv[1] == "--stop":
        os.chdir(sys.argv[2])
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(STOP, "log.sock")
        return
    directory, out = sys.argv[1], os.path.abspath(sys.argv[2])
    os.chdir(directory)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s, \
            open(out, "a", encoding="utf-8") as f:
        s.bind("log.sock")
        while True:
            data = s.recv(1 << 17)
            if data == STOP:
                break
            f.write(json.dumps(data.decode("utf-8", "surrogateescape")) + "\n")
            f.flush()


main()
