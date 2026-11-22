"""check_hardening.py EGPUCTL COMPILE_COMMANDS: S7 on the built program.

A PIE executable, full RELRO (BIND_NOW and a GNU_RELRO segment), a stack that isn't
executable, and stack protection: every source compiled with -fstack-protector-strong, and
the program calling __stack_chk_fail, the canary check.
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

for what, good in (
        ("a PIE executable (file)", "pie executable" in kind),
        ("BIND_NOW (readelf -d)", re.search(r"\(FLAGS\)\s+BIND_NOW", dynamic)),
        ("FLAGS_1: NOW PIE (readelf -d)", re.search(r"\(FLAGS_1\)\s+Flags: NOW PIE", dynamic)),
        ("a GNU_RELRO segment (readelf -l)", "GNU_RELRO" in segments),
        ("a stack that isn't executable: GNU_STACK RW (readelf -l)", stack == ["RW"]),
        ("calls __stack_chk_fail (readelf --dyn-syms)", "__stack_chk_fail" in symbols)):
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
