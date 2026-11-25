"""group.py PIDFILE COMMAND [ARGS...]: runs COMMAND in a process group of its own, as a terminal
runs a job, after writing its process ID, which is the group's, to PIDFILE. That is the group
Ctrl+C reaches: the hardware simulator sends its signal there (hardware.py), so v4's bash and
the program it waits for both get it, as on a terminal.

Python ignores SIGPIPE and SIGXFSZ, and an ignored signal stays ignored across exec, so both are
set back to their defaults first.
"""
import os
import signal
import sys

for number in (signal.SIGPIPE, signal.SIGXFSZ):
    signal.signal(number, signal.SIG_DFL)
os.setpgid(0, 0)
with open(sys.argv[1], "w", encoding="ascii") as f:
    f.write(str(os.getpid()))
os.execv(sys.argv[2], sys.argv[2:])
