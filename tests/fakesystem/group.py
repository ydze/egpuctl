"""Runs a command in a process group of its own, as a terminal runs a job.

Writes its own process ID, which is the new group's, to PIDFILE, then becomes COMMAND. It is
needed because a Ctrl+C on a terminal reaches the whole job: the hardware simulator sends its
signal to that group (hardware.py), so v4's bash and the program it waits for both get it, as
they would on a terminal. The comparison harness starts v4 and egpuctl through it, in the
test's namespace (check_harness.py).

Python ignores SIGPIPE and SIGXFSZ, and an ignored signal stays ignored across exec, so both are
set back to their defaults first.

Usage: group.py PIDFILE COMMAND [ARGS...]

COMMAND is a path, run without a search of PATH. It replaces this script, so its exit code is
the script's.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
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
