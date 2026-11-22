"""check_hardening.py EGPUCTL COMPILE_COMMANDS: S7 on the built program, and S2/S5.

S7: a PIE executable, full RELRO (BIND_NOW and a GNU_RELRO segment), a stack that isn't
executable, and stack protection: every source compiled with -fstack-protector-strong, and
the program calling __stack_chk_fail, the canary check.

S2 and S5: the program imports nothing that reads the environment (getenv, secure_getenv,
environ), so no build has a hidden input or a test hook. The tests mount their fakes over the
real paths instead.

S4: the program starts other programs only through pidfd_spawn(), by absolute path, and
imports nothing that runs a shell (system, popen), searches PATH (execvp, posix_spawnp ...) or
forks.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import fail, finish, ok  # noqa: E402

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

for what, good in (
        ("a PIE executable (file)", "pie executable" in kind),
        ("BIND_NOW (readelf -d)", re.search(r"\(FLAGS\)\s+BIND_NOW", dynamic)),
        ("FLAGS_1: NOW PIE (readelf -d)", re.search(r"\(FLAGS_1\)\s+Flags: NOW PIE", dynamic)),
        ("a GNU_RELRO segment (readelf -l)", "GNU_RELRO" in segments),
        ("a stack that isn't executable: GNU_STACK RW (readelf -l)", stack == ["RW"]),
        ("calls __stack_chk_fail (readelf --dyn-syms)", "__stack_chk_fail" in imports),
        (f"imports nothing that reads the environment (S2, S5){': ' if environment else ''}"
         f"{' '.join(environment)}", not environment and len(imports) > 10),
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

finish()
