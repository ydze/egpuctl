"""check_programs.py PROGRAM_DRIVER: other programs, run through program.c (S4, R1).

program_driver runs the fake programs (fakesys.py, program.sh), which run.sh mounts over the
real ones in /usr/bin, and prints how each run went. This checks that every program egpuctl
runs has a fake, each program's path, what a program starts with (S4), its output and how it
ended, and the time limits (R1): a program that ends at SIGTERM, one that ignores it, a
stopped one, and one stuck in the kernel, where no signal reaches it. The driver leaves its own
process as awkward as a caller could; the programs must see none of it.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import fail, finish, ok, run  # noqa: E402
import fakesys  # noqa: E402

driver = sys.argv[1]
TERM_GRACE, KILL_GRACE = 2.0, 2.0   # program.c's, in seconds
SLACK = 1.5                          # how much longer a run may take than it must, in seconds
STUCK = f'exec /usr/bin/python3 -I -B {fakesys.STUCK_PY} "$fake_root/stuck"'
SIGQUIT = 1 << (3 - 1)               # bash ignores it itself, whatever it was given


def printf(data):
    """A bash command that prints DATA, bytes, exactly"""
    return "printf '" + "".join(f"\\x{b:02x}" for b in data) + "'"


def warned(text):
    """What stderr and the journal hold for a warning"""
    return f"  [!] {text}\n".encode(), [f"egpuctl user.warning WARN: {text}"]


def gone(pid, wait=5.0):
    """Whether process PID has ended, waiting up to WAIT seconds for it"""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            with open(f"/proc/{pid}/stat", encoding="ascii") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True   # ended; its new parent just hasn't collected it yet
        except FileNotFoundError:
            return True
        time.sleep(0.05)
    return False


def go(program, mode="both", limit=5, args=(), script=None, installed=True):
    """Runs PROGRAM through the driver on a fake system where its fake runs SCRIPT, bash.
    Returns the driver's report (a dict, with its exit code), stderr, the journal, the calls
    the fakes recorded (fakesys.Call), and what a script wrote to "$fake_root/note"."""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        system.add_program(program, script=script, installed=installed)
        rc, out, err, journal, _ = run([driver, "run", program, mode, str(limit), *args],
                                       system.root)
        calls = fakesys.calls(system.root)
        note = os.path.join(system.root, "note")
        note = open(note, encoding="ascii").read() if os.path.exists(note) else ""
    report = {"exit": rc}
    for line in out.decode("ascii", "replace").splitlines():
        key, _, value = line.partition(" ")
        report[key] = value
    report["output"] = bytes.fromhex(report.get("output", ""))
    report["elapsed"] = int(report.get("elapsed", "-1000")) / 1000
    return report, err, journal, calls, note


def verify(name, report, end, ok_=False, cut=False, output=b"", seconds=(0, SLACK), err=b"",
           journal=(), problems=()):
    """Checks the driver's REPORT of a run, what went to stderr (ERR) and the journal, and
    adds the PROBLEMS the caller found"""
    found = list(problems)
    want = {"exit": 0, "end": end, "ok": "yes" if ok_ else "no", "cut": "yes" if cut else "no",
            "output": output}
    for key, value in want.items():
        if report.get(key) != value:
            found.append(f"{key}: got {report.get(key)!r:.300}, want {value!r:.300}")
    if not seconds[0] <= report["elapsed"] < seconds[1]:
        found.append(f"took {report['elapsed']:.3f} s, not {seconds[0]} to {seconds[1]} s")
    for label, got, wanted in (("stderr", report["stderr"], err),
                               ("journal", report["journal"], list(journal))):
        if got != wanted:
            found.append(f"{label}: got {got!r:.300}, want {wanted!r:.300}")
    if found:
        fail(name, "\n".join(found))
    else:
        ok(f"{name}: {end} after {report['elapsed']:.1f} s")


def scenario(name, program, end, args=(), mode="both", limit=5, script=None, installed=True,
             calls=1, **want):
    """Runs PROGRAM and verifies the run (see verify()). Expects CALLS calls of its fake.
    Returns the calls, so the caller can look closer."""
    report, err, journal, recorded, note = go(program, mode, limit, args, script, installed)
    report.update(stderr=err, journal=journal, note=note)
    problems = []
    if len(recorded) != calls or any(c.name != program for c in recorded):
        problems.append(f"calls: {[(c.name, c.args) for c in recorded]}, want {calls} of "
                        f"{program}")
    verify(name, report, end, problems=problems, **want)
    return recorded, note


def listing(name, missing=()):
    """Lists the programs on a fake system where those named in MISSING aren't installed"""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        for program in missing:
            system.add_program(program, installed=False)
        rc, out, err, journal, calls = run([driver, "list"], system.root)
    listed = out.decode("ascii", "replace").splitlines()
    want = [f"{program} /usr/bin/{program} {'missing' if program in missing else 'installed'}"
            for program in fakesys.PROGRAMS]
    if (rc, listed, err, journal, calls) == (0, want, b"", [], []):
        ok(f"{name}: {len(listed)} programs, as expected")
    else:
        fail(name, f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}\n"
             f"got  {listed}\nwant {want}")


print("== every program egpuctl runs has a fake, at its path in /usr/bin")
listing("each faked and installed")
listing("update-grub not installed", missing=["update-grub"])
for name in fakesys.PROGRAMS:
    recorded, _ = scenario(f"{name} runs from its path", name, "exited 0", ok_=True,
                           args=["--an-argument"], mode="discard")
    if recorded and (recorded[0].path, recorded[0].args) != (f"/usr/bin/{name}",
                                                             ["--an-argument"]):
        fail(f"{name}'s path and arguments", f"{recorded[0].path} {recorded[0].args}")


print("== what a program starts with (S4)")
ARGS = ["--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00", "", "two words",
        "'$(id)' `id`; *"]
for mode, stdout, stderr in (("both", "pipe", "the same pipe"), ("stdout", "pipe", "/dev/null"),
                             ("discard", "/dev/null", "/dev/null")):
    recorded, _ = scenario(f"{mode}: exit 0", "modprobe", "exited 0", ok_=True, args=ARGS,
                           mode=mode)
    if not recorded:
        continue
    call = recorded[0]
    fds = call.fds
    pipe = fds.get(1, "").startswith("pipe:")
    for what, good in (
            ("its absolute path", call.path == "/usr/bin/modprobe"),
            ("exactly its arguments, through no shell", call.args == ARGS),
            ("only PATH=/usr/bin and LC_ALL=C", call.env == ["PATH=/usr/bin", "LC_ALL=C"]),
            ("the folder /", call.cwd == "/"),
            ("stdin /dev/null", fds.get(0) == "/dev/null"),
            (f"stdout {stdout}", pipe if stdout == "pipe" else fds.get(1) == stdout),
            (f"stderr {stderr}", fds.get(2) == (fds.get(1) if stderr == "the same pipe"
                                                else stderr)),
            ("no other file open", sorted(fds) == [0, 1, 2]),
            ("no signal blocked", call.blocked == 0),
            ("no signal ignored, apart from bash's own SIGQUIT", (call.ignored & ~SIGQUIT) == 0),
            ("a session and process group of its own", call.pid == call.group == call.session)):
        if good:
            ok(f"{mode}: {what}")
        else:
            fail(f"{mode}: {what}", repr(call))


print("== its output")
OUT_AND_ERR = "printf 'out1 '; printf 'err1 ' >&2; printf 'out2\\n'"
scenario("stdout and stderr, in the order written", "nvidia-smi", "exited 0", ok_=True,
         script=OUT_AND_ERR, output=b"out1 err1 out2")
scenario("stdout only", "nvidia-smi", "exited 0", mode="stdout", ok_=True, script=OUT_AND_ERR,
         output=b"out1 out2")
scenario("discarded", "nvidia-smi", "exited 0", mode="discard", ok_=True, script=OUT_AND_ERR)
scenario("NUL bytes dropped and the last line breaks removed, as bash's $(...) does",
         "nvidia-smi", "exited 0", ok_=True, script=printf(b"a\0b\n\nc\0\n\n\n"),
         output=b"ab\n\nc")
# PROGRAM_OUTPUT_SIZE, 64 KiB with the NUL since step 19 (8 KiB before)
scenario("65535 bytes: just fits", "update-grub", "exited 0", ok_=True,
         script="printf '%*s' 65535 ''", output=b" " * 65535)
scenario("65536 bytes: cut", "update-grub", "exited 0", ok_=True, cut=True,
         script="printf '%*s' 65536 ''", output=b" " * 65535)
scenario("2 MB: cut, and still read to the end", "update-grub", "exited 0", ok_=True, cut=True,
         script="printf '%*s' 2000000 ''", output=b" " * 65535)


print("== how it ends")
scenario("exit 3", "systemctl", "exited 3", script="exit 3")
scenario("killed by a signal of its own", "systemctl", "signaled 10", script="kill -USR1 $$")
scenario("not installed", "update-grub", "not-started 13", installed=False, calls=0,
         **dict(zip(("err", "journal"),
                    warned("update-grub could not be started: Permission denied"))))
scenario("8 arguments", "udevadm", "exited 0", ok_=True, args=[str(n) for n in range(8)])
scenario("9 arguments: more than egpuctl ever passes", "udevadm", "not-started 7", calls=0,
         args=[str(n) for n in range(9)],
         **dict(zip(("err", "journal"),
                    warned("udevadm could not be started: Argument list too long"))))
scenario("1024 bytes of arguments, with the name: just fits", "udevadm", "exited 0", ok_=True,
         args=["x" * (1024 - len("udevadm\0") - 1)])
scenario("1025 bytes of arguments: too long", "udevadm", "not-started 7", calls=0,
         args=["x" * (1024 - len("udevadm\0"))],
         **dict(zip(("err", "journal"),
                    warned("udevadm could not be started: Argument list too long"))))
_, note = scenario("what it left running goes too, without being waited for", "modprobe",
                   "exited 0", ok_=True, output=b"done",
                   script="/usr/bin/sleep 30 & printf '%s' \"$!\" > \"$fake_root/note\"; "
                          "printf 'done'")
if note and gone(int(note)):
    ok("what it left running has gone")
else:
    fail("what it left running is still there", f"process {note!r}")


print("== time limits (R1)")
STOPPED = "modprobe did not finish within 1 s and was stopped"
scenario("it ends at SIGTERM; its output so far is kept", "modprobe", "timed-out 0", limit=1,
         script="printf 'started'; /usr/bin/sleep 30", output=b"started",
         seconds=(1, 1 + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))
# stdout only: bash, alive thanks to its trap, reports on stderr that sleep was terminated.
scenario("it exits with 0 at SIGTERM: still timed out", "modprobe", "timed-out 0", limit=1,
         mode="stdout", script="trap 'exit 0' TERM; /usr/bin/sleep 30",
         seconds=(1, 1 + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))
scenario("it ignores SIGTERM: SIGKILL", "modprobe", "timed-out 0", limit=1,
         script="trap '' TERM; /usr/bin/sleep 30",
         seconds=(1 + TERM_GRACE, 1 + TERM_GRACE + SLACK),
         **dict(zip(("err", "journal"), warned(STOPPED))))
scenario("it is stopped: SIGCONT lets it act on SIGTERM", "modprobe", "timed-out 0", limit=1,
         script="kill -STOP $$", seconds=(1, 1 + SLACK),
         **dict(zip(("err", "journal"), warned(STOPPED))))

with open("/proc/filesystems", encoding="ascii") as f:
    fuse = ["nodev", "fuse"] in (line.split() for line in f)
if not fuse:
    print("  skip  stuck in the kernel: FUSE isn't loaded, and the tests never load it")
else:
    recorded, _ = scenario(
        "stuck in the kernel: left running", "modprobe", "abandoned 0", limit=1, script=STUCK,
        seconds=(1 + TERM_GRACE + KILL_GRACE, 1 + TERM_GRACE + KILL_GRACE + SLACK),
        **dict(zip(("err", "journal"), warned(
            "modprobe did not finish within 1 s and could not be stopped: it is waiting in the "
            "kernel, so it was left running"))))
    if recorded and gone(recorded[0].pid):
        ok("the stuck program has gone once its server let go")
    else:
        fail("the stuck program is still there", repr(recorded))

finish()
