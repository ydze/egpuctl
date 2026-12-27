"""Checks running other programs through program.c: how they start, their output and time limits.

program_driver runs the fake programs (fakesys.py, program.sh), which run.sh mounts over the
real ones in /usr/bin, and prints how each run went. This checks that every program egpuctl
runs has a fake, each program's path, what a program starts with (S4), its output and how it
ended, and the time limits (R1): a program that ends at SIGTERM, one that ignores it, a stopped
one, and one stuck in the kernel, where no signal reaches it. It is needed because egpuctl runs
these programs as root, so each must start with only what egpuctl means to give it (S4), and one
that hangs must not hang egpuctl (R1). It runs as CTest's test programs, in every build.

Before a run the driver puts its own process in as awkward a state as egpuctl's caller could, such
as with stdin closed and signals blocked; the program must see none of it.

Usage: check_programs.py PROGRAM_DRIVER

PROGRAM_DRIVER is the test program built from tests/unit/program_driver.c. It prints one line
per check, then a last line that sums up. Exits with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import fail, finish, ok, run
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys

# The test program program_driver, as CTest gives it.
driver = sys.argv[1]

# program.c's TERM_GRACE and KILL_GRACE, in seconds: how long it waits after SIGTERM, then after
# SIGKILL.
TERM_GRACE, KILL_GRACE = 2.0, 2.0

# How much longer a run may take than it must, in seconds.
SLACK = 1.5

# The script of a fake that gets stuck in the kernel, on a FUSE file system that never answers.
STUCK = f'exec /usr/bin/python3 -I -B {fakesys.STUCK_PY} "$fake_root/stuck"'

# SIGQUIT's bit in a signal mask: bash ignores it itself, whatever it was given.
SIGQUIT = 1 << (3 - 1)


def printf(data):
    """Gives a bash command that prints bytes exactly, each as an escape.

    It is needed for output that a script can't spell out plainly, such as NUL bytes. It is used
    for the check of those.

    Args:
        data: the bytes to print.

    Returns:
        The command.
    """
    return "printf '" + "".join(f"\\x{b:02x}" for b in data) + "'"


def warned(text):
    """Gives what stderr and the journal hold for a warning.

    It is needed so that a check of a run that warns says only the warning's text. It is used
    for every run that warns.

    Args:
        text: the warning's text.

    Returns:
        A tuple (stderr, as bytes; journal, as testlib.run() gives it).
    """
    return f"  [!] {text}\n".encode(), [f"egpuctl user.warning WARN: {text}"]


def gone(pid, wait=5.0):
    """Tells whether a process has ended, waiting a while for it.

    A zombie counts as ended: its new parent just hasn't collected it yet. It is needed to show
    that no process of a run stays. It is used for one a program left running, which egpuctl
    ends, and for a program stuck in the kernel, which egpuctl leaves.

    Args:
        pid: the process's ID.
        wait: how long to wait for it, in seconds.

    Returns:
        True if it ended within that time.
    """
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            with open(f"/proc/{pid}/stat", encoding="ascii") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except FileNotFoundError:
            return True
        time.sleep(0.05)
    return False


def go(program, mode="both", limit=5, args=(), script=None, installed=True):
    """Runs a program through program_driver on a fake system, and gives what the run did.

    It is needed so that every check starts from a fresh fake system with only that program's
    fake changed. It is used by scenario() for every run.

    Args:
        program: the program's name.
        mode: what program_driver does with its output: both, stdout or discard.
        limit: its time limit, in seconds.
        args: its arguments.
        script: the bash script its fake runs, or None for none: it then exits with 0.
        installed: whether it is installed.

    Returns:
        A tuple (the driver's report, as a dict with its exit code; stderr; the journal; the
        calls the fakes recorded, as fakesys.Call; what a script wrote to "$fake_root/note").
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        system.add_program(program, script=script, installed=installed)
        rc, out, err, journal, _ = run([driver, "run", program, mode, str(limit), *args], system.root)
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


def verify(name, report, end, ok_=False, cut=False, output=b"", seconds=(0, SLACK), err=b"", journal=(), problems=()):
    """Checks the driver's report of a run, its stderr and journal, and how long it took.

    It is needed so that every run is checked in the same way. It is used by scenario() for every
    run.

    Args:
        name: the check, as one line.
        report: the driver's report, as go() gives it, with the run's stderr and journal added.
        end: how the program must have ended, as the driver prints it, such as "exited 0".
        ok_: whether program.c must call the run a success.
        cut: whether its output must have been cut at PROGRAM_OUTPUT_SIZE.
        output: the output it must have kept.
        seconds: the shortest and the longest time the run may take, in seconds.
        err: what must be on stderr.
        journal: what must be in the journal.
        problems: what the caller found wrong already, which fails the check too.
    """
    found = list(problems)
    want = {
        "exit": 0,
        "end": end,
        "ok": "yes" if ok_ else "no",
        "cut": "yes" if cut else "no",
        "output": output,
    }
    for key, value in want.items():
        if report.get(key) != value:
            found.append(f"{key}: got {report.get(key)!r:.300}, want {value!r:.300}")
    if not seconds[0] <= report["elapsed"] < seconds[1]:
        found.append(f"took {report['elapsed']:.3f} s, not {seconds[0]} to {seconds[1]} s")
    for label, got, wanted in (
        ("stderr", report["stderr"], err),
        ("journal", report["journal"], list(journal)),
    ):
        if got != wanted:
            found.append(f"{label}: got {got!r:.300}, want {wanted!r:.300}")
    if found:
        fail(name, "\n".join(found))
    else:
        ok(f"{name}: {end} after {report['elapsed']:.1f} s")


def scenario(name, program, end, args=(), mode="both", limit=5, script=None, installed=True, calls=1, **want):
    """Runs a program through the driver, checks the run, and gives its fake's calls.

    The program's fake must have been called as often as expected, by its own name. It is needed
    so that every run's report and its fake's calls are checked alike. It is used for each case.

    Args:
        name: the check, as one line.
        program: the program's name.
        end: how it must end, as verify() takes it.
        args: its arguments.
        mode: what the driver does with its output: both, stdout or discard.
        limit: its time limit, in seconds.
        script: the bash script its fake runs, or None for none: it then exits with 0.
        installed: whether it is installed.
        calls: how often its fake must have been called.
        **want: the rest of what verify() checks, by its parameters' names.

    Returns:
        A tuple (the calls its fake recorded, as fakesys.Call; what the script wrote to
        "$fake_root/note"), so that the caller can look closer.
    """
    report, err, journal, recorded, note = go(program, mode, limit, args, script, installed)
    report.update(stderr=err, journal=journal, note=note)
    problems = []
    if len(recorded) != calls or any(c.name != program for c in recorded):
        problems.append(f"calls: {[(c.name, c.args) for c in recorded]}, want {calls} of {program}")
    verify(name, report, end, problems=problems, **want)
    return recorded, note


def listing(name, missing=()):
    """Lists the programs on a fake system with some not installed, and checks the list.

    Each program egpuctl runs must be listed at its path in /usr/bin, installed or missing, in
    the order of fakesys.PROGRAMS. It is needed so that no program egpuctl runs is without a fake,
    as the tests would then run the real one. It is used with every program installed, and with
    one missing.

    Args:
        name: the check, as one line.
        missing: the names of the programs that aren't installed.
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        for program in missing:
            system.add_program(program, installed=False)
        rc, out, err, journal, calls = run([driver, "list"], system.root)
    listed = out.decode("ascii", "replace").splitlines()
    want = [f"{program} /usr/bin/{program} {'missing' if program in missing else 'installed'}" for program in fakesys.PROGRAMS]
    if (rc, listed, err, journal, calls) == (0, want, b"", [], []):
        ok(f"{name}: {len(listed)} programs, as expected")
    else:
        detail = (
            f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}\n"
            f"got  {listed}\n"
            f"want {want}"
        )
        fail(name, detail)


print("== every program egpuctl runs has a fake, at its path in /usr/bin")
listing("each faked and installed")
listing("update-grub not installed", missing=["update-grub"])
for name in fakesys.PROGRAMS:
    recorded, _ = scenario(f"{name} runs from its path", name, "exited 0", ok_=True, args=["--an-argument"], mode="discard")
    if recorded and (recorded[0].path, recorded[0].args) != (f"/usr/bin/{name}", ["--an-argument"]):
        fail(f"{name}'s path and arguments", f"{recorded[0].path} {recorded[0].args}")


print("== what a program starts with (S4)")
# Arguments, the last three of which a shell would change: an empty one, one with a space, and one
# with quotes, $(...), backquotes, ; and *.
ARGS = [
    "--ignore-install",
    "nvidia",
    "NVreg_DynamicPowerManagement=0x00",
    "",
    "two words",
    "'$(id)' `id`; *",
]
for mode, stdout, stderr in (
    ("both", "pipe", "the same pipe"),
    ("stdout", "pipe", "/dev/null"),
    ("discard", "/dev/null", "/dev/null"),
):
    recorded, _ = scenario(f"{mode}: exit 0", "modprobe", "exited 0", ok_=True, args=ARGS, mode=mode)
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
        (f"stderr {stderr}", fds.get(2) == (fds.get(1) if stderr == "the same pipe" else stderr)),
        ("no other file open", sorted(fds) == [0, 1, 2]),
        ("no signal blocked", call.blocked == 0),
        ("no signal ignored, apart from bash's own SIGQUIT", (call.ignored & ~SIGQUIT) == 0),
        ("a session and process group of its own", call.pid == call.group == call.session),
    ):
        if good:
            ok(f"{mode}: {what}")
        else:
            fail(f"{mode}: {what}", repr(call))


print("== its output")
# A script that writes to stdout and stderr in turn, so that their order shows.
OUT_AND_ERR = "printf 'out1 '; printf 'err1 ' >&2; printf 'out2\\n'"
scenario("stdout and stderr, in the order written", "nvidia-smi", "exited 0", ok_=True, script=OUT_AND_ERR, output=b"out1 err1 out2")
scenario("stdout only", "nvidia-smi", "exited 0", mode="stdout", ok_=True, script=OUT_AND_ERR, output=b"out1 out2")
scenario("discarded", "nvidia-smi", "exited 0", mode="discard", ok_=True, script=OUT_AND_ERR)
scenario("NUL bytes dropped and the last line breaks removed, as bash's $(...) does", "nvidia-smi", "exited 0", ok_=True, script=printf(b"a\0b\n\nc\0\n\n\n"), output=b"ab\n\nc")
# PROGRAM_OUTPUT_SIZE: 64 KiB, with the NUL.
scenario("65535 bytes: just fits", "update-grub", "exited 0", ok_=True, script="printf '%*s' 65535 ''", output=b" " * 65535)
scenario("65536 bytes: cut", "update-grub", "exited 0", ok_=True, cut=True, script="printf '%*s' 65536 ''", output=b" " * 65535)
scenario("2 MB: cut, and still read to the end", "update-grub", "exited 0", ok_=True, cut=True, script="printf '%*s' 2000000 ''", output=b" " * 65535)


print("== how it ends")
scenario("exit 3", "systemctl", "exited 3", script="exit 3")
scenario("killed by a signal of its own", "systemctl", "signaled 10", script="kill -USR1 $$")
scenario("not installed", "update-grub", "not-started 13", installed=False, calls=0, **dict(zip(("err", "journal"), warned(texts.PROGRAM_NOT_STARTED.format(program="update-grub", reason="Permission denied")))))
scenario("8 arguments", "udevadm", "exited 0", ok_=True, args=[str(n) for n in range(8)])
scenario("9 arguments: more than egpuctl ever passes", "udevadm", "not-started 7", calls=0, args=[str(n) for n in range(9)], **dict(zip(("err", "journal"), warned(texts.PROGRAM_NOT_STARTED.format(program="udevadm", reason="Argument list too long")))))
scenario("1024 bytes of arguments, with the name: just fits", "udevadm", "exited 0", ok_=True, args=["x" * (1024 - len("udevadm\0") - 1)])
scenario("1025 bytes of arguments: too long", "udevadm", "not-started 7", calls=0, args=["x" * (1024 - len("udevadm\0"))], **dict(zip(("err", "journal"), warned(texts.PROGRAM_NOT_STARTED.format(program="udevadm", reason="Argument list too long")))))
# The process ID of what the program left running, as its script wrote it.
_, note = scenario("what it left running is ended too, without being waited for", "modprobe", "exited 0", ok_=True, output=b"done", script="/usr/bin/sleep 30 & printf '%s' \"$!\" > \"$fake_root/note\"; printf 'done'")
if note and gone(int(note)):
    ok("what it left running has gone")
else:
    fail("what it left running is still there", f"process {note!r}")


print("== time limits (R1)")
# The warning of a program stopped at its time limit of 1 s.
STOPPED = texts.PROGRAM_TIMED_OUT.format(program="modprobe", seconds=1)
scenario("it ends at SIGTERM; its output so far is kept", "modprobe", "timed-out 0", limit=1, script="printf 'started'; /usr/bin/sleep 30", output=b"started", seconds=(1, 1 + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))
# stdout only: bash, alive thanks to its trap, reports on stderr that sleep was terminated.
scenario("it exits with 0 at SIGTERM: still timed out", "modprobe", "timed-out 0", limit=1, mode="stdout", script="trap 'exit 0' TERM; /usr/bin/sleep 30", seconds=(1, 1 + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))
scenario("it ignores SIGTERM: SIGKILL ends it", "modprobe", "timed-out 0", limit=1, script="trap '' TERM; /usr/bin/sleep 30", seconds=(1 + TERM_GRACE, 1 + TERM_GRACE + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))
scenario("it is stopped: SIGCONT lets it act on SIGTERM", "modprobe", "timed-out 0", limit=1, script="kill -STOP $$", seconds=(1, 1 + SLACK), **dict(zip(("err", "journal"), warned(STOPPED))))

with open("/proc/filesystems", encoding="ascii") as f:
    # Whether the kernel has FUSE, which the stuck program needs.
    fuse = ["nodev", "fuse"] in (line.split() for line in f)
if not fuse:
    print("  skip  stuck in the kernel: FUSE isn't loaded, and the tests never load it")
else:
    recorded, _ = scenario("stuck in the kernel: left running", "modprobe", "abandoned 0", limit=1, script=STUCK, seconds=(1 + TERM_GRACE + KILL_GRACE, 1 + TERM_GRACE + KILL_GRACE + SLACK), **dict(zip(("err", "journal"), warned(texts.PROGRAM_ABANDONED.format(program="modprobe", seconds=1)))))
    if recorded and gone(recorded[0].pid):
        ok("the stuck program has gone once its server let go")
    else:
        fail("the stuck program is still there", repr(recorded))

finish()
