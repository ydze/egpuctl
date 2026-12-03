"""check_hardening.py EGPUCTL COMPILE_COMMANDS: S7 on the built program, and what any build of it
must be, the release build the package ships among them (S1, S2, S4, S5).

S7: a PIE executable, full RELRO (BIND_NOW and a GNU_RELRO segment), a stack that isn't
executable, and stack protection: every source compiled with -fstack-protector-strong, and
the program calling __stack_chk_fail, the canary check. And no text relocations, which PIE
code never needs.

S1 and S2: its libraries come only from the system's folders, as root's are: no RPATH or
RUNPATH, which could point the loader elsewhere. It needs libc and libpci, and nothing more but
the sanitizers' runtimes in the sanitize build.

S2 and S5: the program imports nothing that reads the environment (getenv, secure_getenv,
environ), so no build has a hidden input or a test hook; the tests mount their fakes over the
real paths instead. And it calls clearenv() before anything else, so no library reads it either:
TZ=UTC-14 in its environment doesn't move the time glibc's syslog() writes into the journal, as
it did before step 15.

S4: the program starts other programs only through pidfd_spawn(), by absolute path, and
imports nothing that runs a shell (system, popen), searches PATH (execvp, posix_spawnp ...) or
forks.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import RUN, fail, finish, ok  # noqa: E402
import fakesys  # noqa: E402

egpuctl, compile_commands = sys.argv[1], sys.argv[2]


def output(*command):
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


kind = output("file", "-b", egpuctl)
dynamic = output("readelf", "-dW", egpuctl)
segments = output("readelf", "-lW", egpuctl)
symbols = output("readelf", "--dyn-syms", "-W", egpuctl)
stack = [line.split()[6] for line in segments.splitlines() if line.split()[:1] == ["GNU_STACK"]]
imports = {line.split()[7].split("@")[0] for line in symbols.splitlines()
           if len(line.split()) >= 8 and line.split()[6] == "UND"}
environment = sorted(imports & {"getenv", "secure_getenv", "__libc_secure_getenv", "environ",
                                "__environ", "_environ"})
spawners = sorted(imports & {"system", "popen", "execl", "execle", "execlp", "execv", "execve",
                             "execvp", "execvpe", "fexecve", "fork", "_Fork", "vfork", "clone",
                             "clone3", "posix_spawn", "posix_spawnp", "pidfd_spawnp"})
needed = re.findall(r"\(NEEDED\)\s+Shared library: \[([^]]+)\]", dynamic)
sanitizers = ("libasan.so.", "libubsan.so.", "liblsan.so.", "libtsan.so.")
others = sorted(name for name in needed
                if name not in ("libc.so.6", "libpci.so.3") and not name.startswith(sanitizers))

for what, good in (
        ("a PIE executable (file)", "pie executable" in kind),
        ("BIND_NOW (readelf -d)", re.search(r"\(FLAGS\)\s+BIND_NOW", dynamic)),
        ("FLAGS_1: NOW PIE (readelf -d)", re.search(r"\(FLAGS_1\)\s+Flags: NOW PIE", dynamic)),
        ("a GNU_RELRO segment (readelf -l)", "GNU_RELRO" in segments),
        ("a stack that isn't executable: GNU_STACK RW (readelf -l)", stack == ["RW"]),
        ("calls __stack_chk_fail (readelf --dyn-syms)", "__stack_chk_fail" in imports),
        ("no text relocations (readelf -d)", "TEXTREL" not in dynamic),
        ("no RPATH or RUNPATH: its libraries come from the system's folders (readelf -d)",
         not re.search(r"\((RPATH|RUNPATH)\)", dynamic)),
        (f"needs libc and libpci, nothing more{': ' if others else ''}{' '.join(others)}",
         "libc.so.6" in needed and "libpci.so.3" in needed and not others),
        (f"imports nothing that reads the environment (S2, S5){': ' if environment else ''}"
         f"{' '.join(environment)}", not environment and len(imports) > 10),
        ("imports clearenv (S2)", "clearenv" in imports),
        (f"starts programs only through pidfd_spawn (S4){': ' if spawners else ''}"
         f"{' '.join(spawners)}", not spawners and "pidfd_spawn" in imports)):
    if good:
        ok(what)
    else:
        fail(what)

entries = json.load(open(compile_commands, encoding="utf-8"))
missing = sorted(os.path.basename(e["file"]) for e in entries
                 if "-fstack-protector-strong" not in e["command"].split()
                 or not {"-fPIE", "-fPIC"} & set(e["command"].split()))
if entries and not missing:
    ok(f"all {len(entries)} sources compiled with -fstack-protector-strong and -fPIE or -fPIC")
else:
    fail("compile flags", f"missing in: {missing or 'no sources'}")


# ---- S2: the environment is cleared before any library reads it

def logged_time(environment):
    """Runs egpuctl on a fake system with a GEN it doesn't take, which it logs, in ENVIRONMENT.
    Gives the time glibc's syslog() wrote into the message, in seconds into the day."""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        root = fakesys.FakeSystem(os.path.join(tmp, "root")).root
        journal = os.path.join(tmp, "journal.log")
        subprocess.run(["bash", RUN, root, journal, egpuctl, "link", "--lock", "9"],
                       env=environment, capture_output=True, cwd=tmp, check=False)
        with open(journal, encoding="utf-8") as f:
            first = json.loads(f.readline() or '""')
    stamp = re.match(r"<\d+>\w{3} [ \d]\d (\d\d):(\d\d):(\d\d) ", first)
    if stamp is None:
        return None
    hours, minutes, seconds = (int(part) for part in stamp.groups())
    return hours * 3600 + minutes * 60 + seconds


# A time zone other than this machine's, by at least an hour: UTC+14 (POSIX's UTC-14), or UTC-12
plain = {name: value for name, value in os.environ.items() if name != "TZ"}
os.environ.pop("TZ", None)
time.tzset()
hostile_tz = "UTC-14" if time.localtime().tm_gmtoff != 14 * 3600 else "UTC+12"
hostile = dict(plain, TZ=hostile_tz, XDG_CACHE_HOME="/nonexistent", LC_ALL="de_DE.UTF-8")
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
