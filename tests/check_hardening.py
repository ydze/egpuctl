"""Checks the built egpuctl for the hardening every build of it must have (S1, S2, S4, S5, S7).

It reads the program with file and readelf, and the build's compile_commands.json, then runs it
on a fake system in two time zones. It is needed because the program runs as root, and the one
the package ships must keep every protection the requirements ask for, whatever the compiler or
the build's settings do; a review of the sources can't see what the build made. It runs as CTest's
test hardening, in every build, the package's own among them, and once more through
check_package.py, on the program in the package.

S7: a PIE executable, full RELRO (BIND_NOW and a GNU_RELRO segment), a stack that isn't
executable, and stack protection: every source compiled with -fstack-protector-strong, and the
program calling __stack_chk_fail, the canary check. And no text relocations, which PIE code
never needs.

S1 and S2: its libraries come only from the system's folders, which only root can write: no RPATH
or RUNPATH, which could point the loader elsewhere. It needs libc and libpci alone, and in the
sanitize build the sanitizers' runtimes too.

S2 and S5: the program imports nothing that reads the environment (getenv, secure_getenv,
environ), so no build has a hidden input or a test hook; the tests mount their fakes over the
real paths instead. And it calls clearenv() before anything else, so no library reads it either:
TZ=UTC-14 in its environment doesn't move the time glibc's syslog() writes into the journal.

S4: the program starts other programs only through pidfd_spawn(), by absolute path, and imports
nothing that runs a shell (system, popen), searches PATH (execvp, posix_spawnp ...) or forks.

Usage: check_hardening.py EGPUCTL COMPILE_COMMANDS

EGPUCTL is the egpuctl built, and COMPILE_COMMANDS the build's compile_commands.json. It prints
one line per check, then a last line that sums up. Exits with 0 when every check passed, 1
otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import RUN, fail, finish, ok
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys

# The egpuctl built, and the build's compile_commands.json, as CTest gives them.
egpuctl, compile_commands = sys.argv[1], sys.argv[2]


def output(*command):
    """Runs a program and gives what it printed on stdout.

    A program that fails ends the test with its error, as the check can't go on without what it
    reads. It is needed to read the program with file and readelf. It is used at the start, for
    each reading below.

    Args:
        *command: the program and its arguments.

    Returns:
        Its stdout, as text.
    """
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


# What file says the program is.
kind = output("file", "-b", egpuctl)

# The program's dynamic section, as readelf shows it.
dynamic = output("readelf", "-dW", egpuctl)

# The program's segments, as readelf shows them.
segments = output("readelf", "-lW", egpuctl)

# The program's dynamic symbols, as readelf shows them.
symbols = output("readelf", "--dyn-syms", "-W", egpuctl)

# The flags of the GNU_STACK segment, which say whether the stack is executable.
stack = [line.split()[6] for line in segments.splitlines() if line.split()[:1] == ["GNU_STACK"]]

# The names of the functions and variables the program takes from its libraries.
imports = {line.split()[7].split("@")[0] for line in symbols.splitlines() if len(line.split()) >= 8 and line.split()[6] == "UND"}

# The imports that read the environment: there must be none (S2, S5).
environment = sorted(imports & {"getenv", "secure_getenv", "__libc_secure_getenv", "environ", "__environ", "_environ"})

# The imports that fork, or start a program in any way other than pidfd_spawn(): there must be
# none (S4).
spawners = sorted(imports & {"system", "popen", "execl", "execle", "execlp", "execv", "execve", "execvp", "execvpe", "fexecve", "fork", "_Fork", "vfork", "clone", "clone3", "posix_spawn", "posix_spawnp", "pidfd_spawnp"})

# The libraries the program needs.
needed = re.findall(r"\(NEEDED\)\s+Shared library: \[([^]]+)\]", dynamic)

# The beginnings of the sanitizers' runtimes' names, which the sanitize build needs too.
sanitizers = ("libasan.so.", "libubsan.so.", "liblsan.so.", "libtsan.so.")

# The libraries it needs besides libc, libpci and the sanitizers' runtimes, which must be none.
others = sorted(name for name in needed if name not in ("libc.so.6", "libpci.so.3") and not name.startswith(sanitizers))

# Each check on what was read: what it checks, and whether it passed.
for what, good in (
    ("a PIE executable (file)", "pie executable" in kind),
    ("BIND_NOW (readelf -d)", re.search(r"\(FLAGS\)\s+BIND_NOW", dynamic)),
    ("FLAGS_1: NOW PIE (readelf -d)", re.search(r"\(FLAGS_1\)\s+Flags: NOW PIE", dynamic)),
    ("a GNU_RELRO segment (readelf -l)", "GNU_RELRO" in segments),
    ("a stack that isn't executable: GNU_STACK RW (readelf -l)", stack == ["RW"]),
    ("calls __stack_chk_fail (readelf --dyn-syms)", "__stack_chk_fail" in imports),
    ("no text relocations (readelf -d)", "TEXTREL" not in dynamic),
    ("no RPATH or RUNPATH: its libraries come from the system's folders (readelf -d)", not re.search(r"\((RPATH|RUNPATH)\)", dynamic)),
    (f"needs libc and libpci, and nothing more except a sanitizer's runtime{': ' if others else ''}{' '.join(others)}", "libc.so.6" in needed and "libpci.so.3" in needed and not others),
    (f"imports nothing that reads the environment (S2, S5){': ' if environment else ''}{' '.join(environment)}", not environment and len(imports) > 10),
    ("imports clearenv (S2)", "clearenv" in imports),
    (f"starts programs only through pidfd_spawn (S4){': ' if spawners else ''}{' '.join(spawners)}", not spawners and "pidfd_spawn" in imports),
):
    if good:
        ok(what)
    else:
        fail(what)

# The build's compile commands: one per source, and fuzz/replay.c's once for each fuzz target.
entries = json.load(open(compile_commands, encoding="utf-8"))

# The sources compiled without -fstack-protector-strong, or with neither -fPIE nor -fPIC.
missing = sorted(os.path.basename(e["file"]) for e in entries if "-fstack-protector-strong" not in e["command"].split() or not {"-fPIE", "-fPIC"} & set(e["command"].split()))
if entries and not missing:
    ok(f"all {len(entries)} compile commands have -fstack-protector-strong, and -fPIE or -fPIC")
else:
    fail("compile flags", f"missing in: {missing or 'nothing, as the build has no compile commands'}")


# ---- S2: the environment is cleared before any library reads it

def logged_time(environment):
    """Runs egpuctl on a fake system in an environment, and gives the time its journal message has.

    egpuctl runs with a GEN it doesn't take, which it logs; the time is the one glibc's syslog()
    wrote into the message. It is needed to show that the environment doesn't reach syslog(), as
    egpuctl clears it before anything else (S2). It is used twice, in this machine's time zone
    and in one far from it.

    Args:
        environment: the environment egpuctl starts in.

    Returns:
        The time, in seconds into the day, or None if the journal has no message with a time.
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        root = fakesys.FakeSystem(os.path.join(tmp, "root")).root
        journal = os.path.join(tmp, "journal.log")
        subprocess.run(["bash", RUN, root, journal, egpuctl, "link", "--lock", "9"], env=environment, capture_output=True, cwd=tmp, check=False)
        with open(journal, encoding="utf-8") as f:
            first = json.loads(f.readline() or '""')
    stamp = re.match(r"<\d+>\w{3} [ \d]\d (\d\d):(\d\d):(\d\d) ", first)
    if stamp is None:
        return None
    hours, minutes, seconds = (int(part) for part in stamp.groups())
    return hours * 3600 + minutes * 60 + seconds


# The test's environment without TZ, so that egpuctl runs in this machine's time zone.
plain = {name: value for name, value in os.environ.items() if name != "TZ"}
os.environ.pop("TZ", None)
time.tzset()

# A time zone other than this machine's: UTC+14, which POSIX writes UTC-14, or, where that is this
# machine's own, UTC-12. At UTC-10 it is 24 hours away, so the time of day is the same, and the
# check below can't fail there.
hostile_tz = "UTC-14" if time.localtime().tm_gmtoff != 14 * 3600 else "UTC+12"

# The environment with that time zone, and other variables a library could read.
hostile = dict(plain, TZ=hostile_tz, XDG_CACHE_HOME="/nonexistent", LC_ALL="de_DE.UTF-8")

# The time egpuctl's message has in either environment, in seconds into the day.
local, shifted = logged_time(plain), logged_time(hostile)
if local is not None and shifted is not None:
    apart = (shifted - local) % 86400
    apart = min(apart, 86400 - apart)
    if apart <= 60:
        ok(f"TZ={hostile_tz} in its environment doesn't move the time syslog() logs (S2)")
    else:
        fail(f"TZ={hostile_tz} moved the time syslog() logs by {apart} s (S2)")
else:
    fail("the time syslog() logs", f"not found in the journal: {local}, {shifted}")

finish()
