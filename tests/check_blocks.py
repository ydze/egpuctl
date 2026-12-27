"""Checks egpuctl system --prepare and --restore, and their plans, on fake systems.

--prepare puts the blocks in place, and --restore takes them away; their plans are system
--plan prepare and --plan restore. Each scenario builds a fake system and runs one of them on it,
on the terminal and with --json, each on a fresh one. stdout, stderr, the journal, the programs
called and every file in the folders prepare and restore change (/etc/default, /etc/modprobe.d
and /boot, with their permissions) are compared with what they must be. What the GRUB file must
become comes from sed and awk, run on a scratch copy of the file: an edit written another way
than egpuctl's, as a second opinion. It is needed because these two commands change how the computer
boots: a wrong GRUB file can keep it from booting, and without the block the driver loads
before the lock. It runs as CTest's test blocks, in every build.

The fake systems here start as prepare leaves the reference, with the block file, the softdep file
and the parameters, and a scenario that needs another state changes that. Prepare compares each of
the two files with its text byte for byte, and says whether it created the file or replaced one
that had another text. A plan must change no file, and run no program but the journal's sync after
a failure. The failures come from the system, as they would on the computer: a folder in the way of
a file, a file bind-mounted onto itself, which can't be removed (EBUSY), and a file size limit
(RLIMIT_FSIZE, with SIGXFSZ ignored), past which a write fails (EFBIG). Then the run lock (H7):
while another egpuctl holds it, --prepare and --restore stop with busy before they change anything,
as does a link --lock started while --prepare runs; the plans don't take it. Last, R2: --prepare
finishes even when nobody reads what it prints.

Usage: check_blocks.py EGPUCTL

EGPUCTL is the egpuctl built. It prints one line per check, then a last line that sums up. Exits
with 0 when every check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check_json_lines, fail, finish, ok, result, run
# texts too: the texts egpuctl shows, as the tests expect them.
import texts
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import PARAMS, BLOCK_TEXT

# The egpuctl built, as CTest gives it.
egpuctl = sys.argv[1]

# The block file's path.
BLOCK = "/etc/modprobe.d/egpuctl-block.conf"

# The softdep file's path, which prepare writes and restore removes.
SOFTDEP = "/etc/modprobe.d/egpuctl-softdep.conf"

# The GRUB file, whose kernel command line prepare and restore edit.
GRUB = "/etc/default/grub"

# The backup of the GRUB file, which prepare writes before it edits the file.
BACKUP = "/etc/default/grub.egpuctl-backup"

# The GRUB menu, which update-grub and grub-mkconfig rebuild.
MENU = "/boot/grub/grub.cfg"

# How prepare and restore run update-grub, which rebuilds the GRUB menu: (name, arguments).
UPDATE_GRUB = ("update-grub", [])

# How they run grub-mkconfig, which rebuilds the menu when update-grub isn't installed: with the
# arguments Manjaro's update-grub gives it.
GRUB_MKCONFIG = ("grub-mkconfig", ["-o", MENU])

# The programs restore runs, unless something stops it before it rebuilds the menu.
RESTORE_CALLS = [UPDATE_GRUB]

# Prepare's step title. It and the texts below, which prepare and restore show, are texts.py's, with
# this system's files filled in.
PREPARE = texts.PREPARE_STEP

# The step title of prepare's plan.
PREPARE_PLAN = texts.PREPARE_STEP_PLAN

# What prepare says when the block file is in place.
IN_PLACE = texts.PREPARE_IN_PLACE.format(what=texts.PREPARE_BLOCK, file=BLOCK)

# What prepare says when the softdep file is in place.
SOFTDEP_IN_PLACE = texts.PREPARE_IN_PLACE.format(what=texts.PREPARE_SOFTDEP, file=SOFTDEP)

# What prepare says when the GRUB file has the parameters.
PARAMS_IN_PLACE = texts.PREPARE_PARAMS_IN_PLACE.format(file=GRUB)

# What prepare says when the menu has the parameters.
UP_TO_DATE = texts.GRUB_MENU_UP_TO_DATE

# What prepare says when it wrote the block file where there was none.
CREATED = texts.PREPARE_BLOCK_CREATED.format(file=BLOCK)

# What prepare says when it wrote the softdep file where there was none.
SOFTDEP_CREATED = texts.PREPARE_BLOCK_CREATED.format(file=SOFTDEP)

# What prepare's plan says of a softdep file it would write.
SOFTDEP_WOULD_CREATE = texts.PREPARE_BLOCK_WOULD_CREATE.format(file=SOFTDEP)

# What prepare says when it wrote the block file over one with another text.
REPLACED = texts.PREPARE_BLOCK_REPLACED.format(file=BLOCK)

# What prepare says when it wrote the softdep file over one with another text.
SOFTDEP_REPLACED = texts.PREPARE_BLOCK_REPLACED.format(file=SOFTDEP)

# What prepare's plan says of a block file with another text, which it would write over.
WOULD_REPLACE = texts.PREPARE_BLOCK_WOULD_REPLACE.format(file=BLOCK)

# What prepare's plan says of a softdep file with another text, which it would write over.
SOFTDEP_WOULD_REPLACE = texts.PREPARE_BLOCK_WOULD_REPLACE.format(file=SOFTDEP)

# What prepare says when it added the parameters to the GRUB file.
ADDED = texts.PREPARE_PARAMS_ADDED.format(params=PARAMS)

# What prepare says of the backup it made before that.
BACKED_UP = texts.PREPARE_BACKUP_MADE.format(backup=BACKUP)

# What prepare's plan says of a block file it would write.
WOULD_CREATE = texts.PREPARE_BLOCK_WOULD_CREATE.format(file=BLOCK)

# What prepare's plan says of the parameters it would add.
WOULD_ADD = texts.PREPARE_PARAMS_WOULD_ADD.format(params=PARAMS)

# What prepare's plan says of the backup it would make.
WOULD_BACK_UP = texts.PREPARE_BACKUP_WOULD.format(backup=BACKUP)

# What a plan says of the menu it would rebuild.
WOULD_UPDATE = texts.GRUB_WOULD_UPDATE.format(program="update-grub")

# Restore's step title: the block file, the softdep file and the parameters.
BLOCKS = texts.RESTORE_STEP_BLOCKS

# The step title of restore's plan.
BLOCKS_PLAN = texts.RESTORE_STEP_BLOCKS_PLAN

# What restore says when it removed the parameters from the GRUB file.
REMOVED_PARAMS = texts.RESTORE_PARAMS_REMOVED.format(params=PARAMS)

# What restore's plan says of the parameters it would remove.
WOULD_REMOVE_PARAMS = texts.RESTORE_PARAMS_WOULD_REMOVE.format(params=PARAMS)

# What restore says when there's no block file.
NO_BLOCK = texts.RESTORE_BLOCK_ABSENT.format(file=BLOCK)

# What restore says when there's no softdep file.
NO_SOFTDEP = texts.RESTORE_BLOCK_ABSENT.format(file=SOFTDEP)

# What restore says when the GRUB file doesn't have the parameters.
NO_PARAMS = texts.RESTORE_PARAMS_ABSENT.format(file=GRUB)

# The failure when there's no GRUB file: (result code, message).
NOT_FOUND = ("grub-file-missing", texts.GRUB_FILE_MISSING.format(file=GRUB))

# The failure when the GRUB file has no GRUB_CMDLINE_LINUX_DEFAULT line.
NO_CMDLINE = ("no-grub-cmdline", texts.GRUB_NO_CMDLINE.format(file=GRUB))

# The failure when the edited GRUB file can't be made or written.
EDIT_FAILED = ("file-write-failed", texts.GRUB_EDIT_FAILED.format(file=GRUB))

# The failure when update-grub or grub-mkconfig fails.
UPDATE_FAILED = ("grub-update-failed", texts.GRUB_UPDATE_FAILED)

# The failure when egpuctl doesn't run as root.
NOT_ROOT = ("not-root", texts.PREFLIGHT_NOT_ROOT)

# The failure under kernel lockdown.
LOCKDOWN = ("lockdown", texts.PREFLIGHT_LOCKDOWN)

# The GRUB file before any prepare: without the parameters.
FRESH = fakesys.grub_file(params=False)

# The GRUB file as prepare leaves it: with the parameters.
PREPARED = fakesys.grub_file()

# The GRUB_CMDLINE_LINUX_DEFAULT line of the GRUB file before any prepare.
BARE_LINE = "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash udev.log_priority=3'\n"

# Runs egpuctl as a user other than root, inside the test's namespace.
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")


def size_limit(size):
    """Gives a prefix that runs egpuctl with a file size limit.

    A write past the limit fails with EFBIG, as SIGXFSZ is ignored. It is needed for the files
    prepare and restore can't write. It is used as scenario()'s prefix.

    Args:
        size: the most bytes a file egpuctl writes can hold.

    Returns:
        The prefix, as a tuple of a program and its arguments.
    """
    return (
        "/usr/bin/bash",
        "-c",
        'trap "" XFSZ; exec /usr/bin/prlimit --fsize="$0" "$@"',
        str(size),
    )


def mounted_on_itself(path):
    """Gives a prefix that runs egpuctl with a file bind-mounted onto itself.

    Such a file can't be removed (EBUSY). It is needed for the files restore can't remove. It is
    used as scenario()'s prefix.

    Args:
        path: the file's path in the fake system.

    Returns:
        The prefix, as a tuple of a program and its arguments.
    """
    return ("/usr/bin/bash", "-c", 'mount --bind "$0" "$0" && exec "$@"', path)


# ---- the GRUB file's edits by sed and awk: a second opinion on egpuctl's

# The sed command that adds the parameters, as prepare must: first in GRUB_CMDLINE_LINUX_DEFAULT,
# right after the quote that opens its value, with a space after them.
SED = f"s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\\1{PARAMS} /"

# The awk program that takes away the parameters, which it gets as p, as restore must. It removes
# them once from each line: at the first place where a space follows them, with that space, or
# where none does, at the first place they are.
AWK = (
    "{\n"
    '    i = index($0, p " ")\n'
    "    if (i) { $0 = substr($0, 1, i - 1) substr($0, i + length(p) + 1) }\n"
    "    else { i = index($0, p); if (i) $0 = substr($0, 1, i - 1) substr($0, i + length(p)) }\n"
    "    print\n"
    "}"
)


def grub_edit(tool, data):
    """Gives what sed or awk makes of a GRUB file: the parameters added, or taken away.

    The sed adds them as prepare must, the awk takes them away as restore must. They run on a
    scratch copy of the file, with LC_ALL=C. It is needed so that what the GRUB file must become
    comes from a second way of editing it, not from egpuctl's own code. It is used by the
    scenarios that edit the GRUB file.

    Args:
        tool: "sed" or "awk".
        data: the GRUB file's bytes.

    Returns:
        The edited file's bytes.
    """
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        path = os.path.join(tmp, "grub")
        with open(path, "wb") as f:
            f.write(data)
        command = (["sed", "-E", SED, path] if tool == "sed" else ["awk", "-v", f"p={PARAMS}", AWK, path])
        return subprocess.run(command, capture_output=True, check=True, env={"LC_ALL": "C", "PATH": "/usr/bin"}).stdout


def would_read(data):
    """Gives what system --plan restore shows of the lines the awk changes in a GRUB file.

    Each line that differs is shown by its number and as it would read, with '?' for every byte
    that isn't printable ASCII. A line break that awk adds at the file's end doesn't count as a
    change. It is needed for the plan of a GRUB file with odd bytes. It is used for one scenario.

    Args:
        data: the GRUB file's bytes.

    Returns:
        A list of info messages, one per line that changes.
    """
    def lines(text):
        """Splits a file's bytes into its lines, without their line breaks.

        It is needed so that the line break that ends a file makes no empty line. It is used for
        the file before and after the awk.

        Args:
            text: the file's bytes.

        Returns:
            A list of the lines' bytes.
        """
        found = text.split(b"\n")
        return found[:-1] if found[-1] == b"" else found
    old, new = lines(data), lines(grub_edit("awk", data))
    return [info(texts.GRUB_LINE_WOULD_READ.format(number=n, line="".join(chr(c) if 0x20 <= c <= 0x7e else "?" for c in line))) for n, line in enumerate(new, 1) if n > len(old) or line != old[n - 1]]


# ---- what egpuctl prints and logs, as output.c does it

def step(title):
    """Gives a step's message, as expected() takes it.

    It is needed so that a list of messages reads as what prepare and restore show. It is used
    for every step a scenario expects.

    Args:
        title: the step's title.

    Returns:
        A tuple ("step", title).
    """
    return ("step", title)


def info(text):
    """Gives an info message, as expected() takes it.

    It is needed so that a list of messages reads as what prepare and restore show. It is used
    for every info a scenario expects.

    Args:
        text: the message's text.

    Returns:
        A tuple ("info", text).
    """
    return ("info", text)


def warn(text):
    """Gives a warning, as expected() takes it.

    It is needed so that a list of messages reads as what prepare and restore show. It is used
    for every warning a scenario expects.

    Args:
        text: the warning's text.

    Returns:
        A tuple ("warn", text).
    """
    return ("warn", text)


def removed(path):
    """Gives what restore says of a file it removed.

    It is needed so that restore's messages read short. It is used for every file it removes.

    Args:
        path: the file's path.

    Returns:
        The info message.
    """
    return info(texts.RESTORE_REMOVED.format(file=path))


def would_remove(path):
    """Gives what restore's plan says of a file it would remove.

    It is needed so that the plan's messages read short. It is used for every file it would
    remove.

    Args:
        path: the file's path.

    Returns:
        The info message.
    """
    return info(texts.RESTORE_WOULD_REMOVE.format(file=path))


def updating(program="update-grub"):
    """Gives what grub_update_menu() says, then the lines the fake program prints.

    It is needed for every run that rebuilds the menu. It is used for each of them.

    Args:
        program: the program that rebuilds it, update-grub or grub-mkconfig.

    Returns:
        A list of info messages.
    """
    return [info(texts.GRUB_UPDATING.format(program=program)), *map(info, fakesys.UPDATE_LINES)]


def line(event, **members):
    """Gives a JSON line as egpuctl prints it, for any event other than the result.

    It is needed so that the JSON a scenario expects is egpuctl's byte for byte. It is used by
    expected() for every message in JSON mode.

    Args:
        event: the event's name.
        **members: its members after "v" and "event", in order.

    Returns:
        The line, with its line break.
    """
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, closing, done):
    """Gives what egpuctl prints and logs for messages, then a failure or the closing and result.

    A step's number and total are 0 in JSON, as these commands' steps have none. It is needed so
    that a scenario gives the messages once, and gets the terminal's, the JSON's and the
    journal's from them. It is used by scenario() for every run, and by the checks of --prepare
    run again and into a closed pipe.

    Args:
        events: the messages, as step(), info() and warn() give them.
        json_mode: whether egpuctl runs with --json.
        fails: the failure, as (result code, message), or None.
        closing: the closing text on the terminal when nothing fails.
        done: the text of the result in JSON when nothing fails.

    Returns:
        A tuple (stdout, stderr, journal): stdout and stderr as bytes, the journal as a list of
        strings.
    """
    out, err, journal = [], [], []
    for kind, text in events:
        if kind == "step":
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n{texts.OUTPUT_BULLET}{text}\n")
            journal.append(f"egpuctl user.notice {texts.OUTPUT_BULLET}{text}")
        elif kind == "info":
            out.append(line("info", text=text) if json_mode else f"  {text}\n")
            journal.append(f"egpuctl user.notice {text}")
        else:
            (out if json_mode else err).append(line("warn", text=text) if json_mode else f"  [!] {text}\n")
            journal.append(f"egpuctl user.warning WARN: {text}")
    if fails is not None:
        code, text = fails
        if json_mode:
            out.append(result(False, code, text).decode())
        else:
            err.append(f"\n[X] {text}\n")
        journal.append(f"egpuctl user.err FAIL: {text}")
    elif json_mode:
        out.append(result(True, "done", done).decode())
    else:
        out.append(f"\n{closing}\n")
    return "".join(out).encode(), "".join(err).encode(), journal


# ---- the files, as fakesys.snapshot() gives them

def rel(path):
    """Gives a real path as a snapshot's key: relative to the fake system's root.

    It is needed so that the scenarios name files by their real paths. It is used for every
    file a scenario expects to change.

    Args:
        path: the real path.

    Returns:
        The path without its leading /.
    """
    return path.lstrip("/")


def file_state(data, mode=0o644):
    """Gives a file's state as a snapshot holds it.

    It is needed for the files a scenario expects to be written. It is used for each of them whose
    permissions don't come from the snapshot before the run.

    Args:
        data: the file's text or bytes.
        mode: its permissions.

    Returns:
        A tuple ("file", permissions, bytes).
    """
    return ("file", mode, data.encode() if isinstance(data, str) else data)


def show(state):
    """Gives a file's state as a failure shows it.

    It is needed so that a failed check of the files reads in words. It is used by differences()
    for each file that differs.

    Args:
        state: the state as a snapshot holds it, or None for nothing there.

    Returns:
        The state in words, with at most 300 characters of a file's bytes.
    """
    if state is None:
        return "nothing"
    if state[0] == "file":
        return f"a file, {state[1]:o}, {state[2]!r:.300}"
    if state[0] == "link":
        return f"a link to {state[1]}"
    return f"{state[0]}, {state[1]:o}"


def differences(want, got):
    """Gives the files that differ between two snapshots, with both their states.

    It is needed so that a failed check names every file that differs. It is used by scenario()
    for every run.

    Args:
        want: the snapshot expected.
        got: the snapshot after the run.

    Returns:
        A list of lines, two per file that differs: what it is, then what it should be.
    """
    problems = []
    for path in sorted(set(want) | set(got)):
        if want.get(path) != got.get(path):
            problems.append(f"{path}: got  {show(got.get(path))}")
            problems.append(f"{path}: want {show(want.get(path))}")
    return problems


def scenario(name, build, events, fails=None, calls=(), changes=None, command="prepare", plan=False, prefix=()):
    """Runs system --prepare or --restore, or its plan, on a fake system, and checks all it did.

    It runs on the terminal and with --json, each time on a fresh system, which starts as prepare
    leaves the reference and which build then changes. The exit code, stdout, stderr, the journal,
    the programs called and the files must be what is expected: the messages, then the closing
    text and the result, or the failure. It is needed for every scenario of prepare and
    restore. It is used directly for prepare's, and through restore() for restore's.

    Args:
        name: the scenario's name, in the check's line.
        build: a function that builds the fake system on the FakeSystem it is given.
        events: the messages expected, as step(), info() and warn() give them.
        fails: the failure expected, as (result code, message), or None.
        calls: the programs expected to run, before the journal's sync that a failure adds.
        changes: a function that gives what the run changes from the snapshot before it, as a
            dict {real path: its state, or None for nothing there}; None when nothing changes.
        command: "prepare" or "restore".
        plan: whether to run system --plan with the command instead.
        prefix: what goes before egpuctl's own command, such as size_limit()'s.
    """
    if plan:
        closing, done = texts.PLAN_CLOSING, texts.PLAN_DONE
    elif command == "restore":
        closing, done = texts.RESTORE_CLOSING, texts.RESTORE_DONE
    else:
        closing, done = texts.PREPARE_CLOSING, texts.PREPARE_DONE
    action = ["--plan", command] if plan else [f"--{command}"]
    for json_mode in (False, True):
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            # As prepare leaves the reference.
            system.set_softdep_file(fakesys.SOFTDEP)
            build(system)
            before = system.snapshot()
            want_files = dict(before)
            for path, state in (changes(before) if changes else {}).items():
                if state is None:
                    want_files.pop(rel(path), None)
                else:
                    want_files[rel(path)] = state
            want_out, want_err, want_journal = expected(events, json_mode, fails, closing, done)
            want_calls = list(calls) + (SYNC if fails else [])
            label = f"{' '.join(action)}: {name}{', --json' if json_mode else ''}"
            rc, out, err, journal, got_calls = run([*prefix, egpuctl, "system", *action] + (["--json"] if json_mode else []), system.root)
            problems = []
            for what, got, want in (
                ("exit", rc, 1 if fails else 0),
                ("stdout", out, want_out),
                ("stderr", err, want_err),
                ("journal", journal, want_journal),
                ("calls", got_calls, want_calls),
            ):
                if got != want:
                    problems.append(f"{what}: got  {got!r:.600}")
                    problems.append(f"{what}: want {want!r:.600}")
            problems += differences(want_files, system.snapshot())
            if problems:
                fail(label, "\n".join(problems))
            else:
                ok(f"{label}: exit {rc}, output, journal, calls and files exact")


def restore(name, build, events, **kwargs):
    """Runs system --restore, or its plan, on a fake system, and checks all it did.

    It is needed so that restore's scenarios read short. It is used for each of them.

    Args:
        name: the scenario's name, in the check's line.
        build: a function that builds the fake system on the FakeSystem it is given.
        events: the messages expected, as step(), info() and warn() give them.
        **kwargs: scenario()'s other arguments.
    """
    scenario(name, build, events, command="restore", **kwargs)


def grub_of(before):
    """Gives the GRUB file's permissions and bytes in a snapshot.

    It is needed to work out what prepare and restore make of the GRUB file. It is used by
    prepared() and restored().

    Args:
        before: the snapshot, as fakesys.snapshot() gives it.

    Returns:
        A tuple (permissions, bytes).
    """
    _, mode, data = before[rel(GRUB)]
    return mode, data


def prepared(block=True, softdep=None, params=True, menu=True):
    """Gives a function that tells what prepare changes, as scenario() takes it.

    It is needed for the scenarios in which prepare edits the GRUB file and rebuilds the menu. It
    is used for each of them but the one whose GRUB file is a link.

    Args:
        block: whether it writes the block file.
        softdep: whether it writes the softdep file, or None for the same as block.
        params: whether it adds the parameters to the GRUB file, after a backup.
        menu: whether it rebuilds the menu.

    Returns:
        The function.
    """
    def changes(before):
        """Gives what prepare changes, from the snapshot before it.

        It is needed as the function prepared() gives. It is used once per run.

        Args:
            before: the snapshot before the run, as fakesys.snapshot() gives it.

        Returns:
            A dict {real path: its state}.
        """
        found = {}
        mode, data = grub_of(before)
        if block:
            found[BLOCK] = file_state(BLOCK_TEXT)
        if block if softdep is None else softdep:
            found[SOFTDEP] = file_state(fakesys.SOFTDEP)
        if params:
            found[BACKUP] = ("file", mode, data)
            data = grub_edit("sed", data)
            found[GRUB] = ("file", mode, data)
        if menu:
            found[MENU] = file_state(fakesys.menu(data), 0o600)
        return found
    return changes


def restored(block=True, params=True):
    """Gives a function that tells what restore changes, as scenario() takes it.

    The menu is rebuilt in any case. It is needed for the scenarios in which restore changes
    files and nothing stops it. It is used for each of them.

    Args:
        block: whether it removes the block file and the softdep file.
        params: whether it removes the parameters from the GRUB file.

    Returns:
        The function.
    """
    def changes(before):
        """Gives what restore changes, from the snapshot before it.

        It is needed as the function restored() gives. It is used once per run.

        Args:
            before: the snapshot before the run, as fakesys.snapshot() gives it.

        Returns:
            A dict {real path: its state, or None for nothing there}.
        """
        found = {}
        mode, data = grub_of(before)
        if block:
            found[BLOCK] = found[SOFTDEP] = None
        if params:
            data = grub_edit("awk", data)
            found[GRUB] = ("file", mode, data)
        found[MENU] = file_state(fakesys.menu(data), 0o600)
        return found
    return changes


# ---- fake systems: as prepare leaves the reference unless a build changes them

def as_prepare_leaves_it(system):
    """Leaves the fake system as it starts: in scenario(), as prepare leaves the reference.

    It is needed as the build of the scenarios that start there. It is used for each of them, and
    for the checks of restore's JSON lines, whose system starts without the softdep file.

    Args:
        system: the FakeSystem to build on.
    """
    pass


def without_softdep(system):
    """Builds the reference without the softdep file: the block file and the parameters alone.

    It is needed to show that prepare adds the file and restore goes on without it. It is used
    for those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    system.set_softdep_file(None)


def grub(text, mode=0o644, block=True):
    """Gives a build with a GRUB file, and the menu built from it.

    It is needed for the scenarios that start from another GRUB file than the one prepare leaves. It
    is used for each of them but those where the file is missing, a folder or a link.

    Args:
        text: the GRUB file's text or bytes.
        mode: its permissions.
        block: whether the block file and the softdep file are there.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Puts the GRUB file on a fake system, and rebuilds the menu from it.

        It is needed as the build grub() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        if not block:
            system.set_block_file(None)
            system.set_softdep_file(None)
        system.set_file(GRUB, text, mode)
        system.rebuild_menu()
    return build


# The reference before any prepare: no block file, no softdep file, no parameters.
fresh = grub(FRESH, block=False)


def then(*builds):
    """Gives a build that runs builds one after another.

    It is needed for the systems that differ in more than one way. It is used for each of them.

    Args:
        *builds: the builds, each a function that builds on the FakeSystem it is given.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    def build(system):
        """Runs the builds then() was given on a fake system, in order.

        It is needed as the build then() gives. It is used once per run.

        Args:
            system: the FakeSystem to build on.
        """
        for each in builds:
            each(system)
    return build


def put(path, data, mode=0o644):
    """Gives a build that puts a file in place, or removes it.

    It is needed for the files a scenario changes. It is used for each of them.

    Args:
        path: the file's real path.
        data: its text or bytes, or None to remove it.
        mode: its permissions.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    return lambda system: system.set_file(path, data, mode)


def link(path, target):
    """Gives a build that puts a symbolic link in place.

    It is needed for the links a scenario puts in a file's place. It is used for each of them.

    Args:
        path: the link's real path.
        target: what it points to.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    return lambda system: system.set_link(path, target)


def folder_at(path):
    """Gives a build that puts a folder in a file's place.

    It is needed to show what prepare and restore do with a folder where they expect a file. It is
    used for each scenario of one.

    Args:
        path: the folder's real path.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    return lambda system: system.set_folder(path)


def program(name, script=None, installed=True):
    """Gives a build that changes a fake program.

    It is needed for the programs that fail or aren't installed. It is used for each of them.

    Args:
        name: the program's name.
        script: the bash it runs, or None for none: it then exits with 0.
        installed: whether it is installed.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    return lambda system: system.add_program(name, script, installed)


# ---- the scenarios

print("== system --prepare: on the reference as prepare leaves it, on one without the softdep file, and on a fresh computer")
# What prepare says when everything is in place.
ALL_IN_PLACE = [info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)]

# Prepare's messages when it has nothing to do.
NOTHING_TO_DO = [step(PREPARE), *ALL_IN_PLACE]

# Prepare's messages on a fresh computer: everything written, the menu rebuilt.
FRESH_DONE = [
    step(PREPARE),
    info(CREATED),
    info(SOFTDEP_CREATED),
    info(ADDED),
    info(BACKED_UP),
    *updating(),
]

# The fresh GRUB file's GRUB_CMDLINE_LINUX_DEFAULT line, once prepare added the parameters.
FRESH_LINE = f"GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} quiet splash udev.log_priority=3'"

# Prepare's plan on a fresh computer.
FRESH_PLAN = [
    step(PREPARE_PLAN),
    info(WOULD_CREATE),
    info(SOFTDEP_WOULD_CREATE),
    info(WOULD_ADD),
    info(texts.GRUB_LINE_WOULD_READ.format(number=6, line=FRESH_LINE)),
    info(WOULD_BACK_UP),
    info(WOULD_UPDATE),
]
scenario("as prepare leaves it: all in place", as_prepare_leaves_it, NOTHING_TO_DO)
scenario("as prepare leaves it", as_prepare_leaves_it, [step(PREPARE_PLAN), *ALL_IN_PLACE], plan=True)
scenario("without the softdep file: it is added", without_softdep, [step(PREPARE), info(IN_PLACE), info(SOFTDEP_CREATED), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("without the softdep file", without_softdep, [step(PREPARE_PLAN), info(IN_PLACE), info(SOFTDEP_WOULD_CREATE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], plan=True)
scenario("a fresh computer", fresh, FRESH_DONE, calls=[UPDATE_GRUB], changes=prepared())
scenario("a fresh computer: what would change", fresh, FRESH_PLAN, plan=True)

print("== the output with --json, of --prepare, --restore and their plans: JSON lines, valid and in order")
for build, args in (
    (fresh, ["--prepare"]),
    (fresh, ["--plan", "prepare"]),
    (as_prepare_leaves_it, ["--restore"]),
    (as_prepare_leaves_it, ["--plan", "restore"]),
):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        build(system)
        check_json_lines(f"system {' '.join(args)} --json", run([egpuctl, "system", *args, "--json"], system.root)[1])

print("== system --prepare's backup keeps the times, as cp -a does; --prepare again changes nothing;")
print("   --restore then gives back the GRUB file byte for byte")
# The GRUB file's access and modification times, in nanoseconds, which the backup must keep.
TIMES = (1_000_000_000_000_000_500, 1_200_000_000_000_000_250)
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    with open(system.path(GRUB), "rb") as f:
        original = f.read()
    os.utime(system.path(GRUB), ns=TIMES)
    rc = run([egpuctl, "system", "--prepare"], system.root)[0]
    st = os.stat(system.path(BACKUP))
    if rc == 0 and (st.st_atime_ns, st.st_mtime_ns) == TIMES:
        ok("the backup has the old file's access and modification times")
    else:
        fail("the backup's times", f"exit {rc}, times {(st.st_atime_ns, st.st_mtime_ns)}")
    got = run([egpuctl, "system", "--prepare"], system.root)
    want = (0, *expected(NOTHING_TO_DO, False, None, texts.PREPARE_CLOSING, texts.PREPARE_DONE), [])
    if tuple(got) == want:
        ok("--prepare again: everything in place, no program run")
    else:
        fail("--prepare again", f"got  {got!r:.600}\nwant {want!r:.600}")
    rc = run([egpuctl, "system", "--restore"], system.root)[0]
    with open(system.path(GRUB), "rb") as f:
        back = f.read()
    if rc == 0 and back == original and not os.path.lexists(system.path(BLOCK)) and not os.path.lexists(system.path(SOFTDEP)):
        ok("--restore after --prepare: the GRUB file as it was, the block file and the softdep file gone")
    else:
        fail("--restore after --prepare", f"exit {rc}, the GRUB file {back!r:.300}")

print("== system --prepare: the block file, compared byte for byte with the text it must have")
# Prepare's messages when it writes the block file where there was none, and finds everything
# else in place.
CREATES_BLOCK = [
    step(PREPARE),
    info(CREATED),
    info(SOFTDEP_IN_PLACE),
    info(PARAMS_IN_PLACE),
    info(UP_TO_DATE),
]

# The same when it writes the block file over one with another text.
REPLACES_BLOCK = [
    step(PREPARE),
    info(REPLACED),
    info(SOFTDEP_IN_PLACE),
    info(PARAMS_IN_PLACE),
    info(UP_TO_DATE),
]
for name, data in (
    ("more line breaks at its end", BLOCK_TEXT + "\n\n"),
    ("no line break at its end", BLOCK_TEXT[:-1]),
    ("a NUL byte", BLOCK_TEXT.replace("install nvidia /", "install nvidia\0 /").encode()),
    ("a line changed", BLOCK_TEXT.replace("# Keeps", "# keeps")),
    ("Windows line breaks", BLOCK_TEXT.replace("\n", "\r\n")),
    ("its first line missing", BLOCK_TEXT.split("\n", 1)[1]),
    ("nothing in it", ""),
    ("over 64 KiB, too long to read", "#" * 70000 + "\n" + BLOCK_TEXT),
):
    scenario(f"a block file with {name}: replaced", put(BLOCK, data), REPLACES_BLOCK, changes=lambda before: {BLOCK: file_state(BLOCK_TEXT)})
scenario("a block file with another text: what would change", put(BLOCK, "# mine\n"), [step(PREPARE_PLAN), info(WOULD_REPLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], plan=True)
scenario("no block file: created", put(BLOCK, None), CREATES_BLOCK, changes=lambda before: {BLOCK: file_state(BLOCK_TEXT)})
scenario("no block file: what would change", put(BLOCK, None), [step(PREPARE_PLAN), info(WOULD_CREATE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], plan=True)
scenario("a link to a file with the right text: in place, as modprobe follows it", then(put("/etc/modprobe.d/real", BLOCK_TEXT), link(BLOCK, "real")), NOTHING_TO_DO)
scenario("a link to a file with another text: the link replaced, never followed (S6)", then(put("/etc/modprobe.d/real", "# mine\n"), link(BLOCK, "real")), REPLACES_BLOCK, changes=lambda before: {BLOCK: file_state(BLOCK_TEXT)})
scenario("a dangling link: replaced by the file, which prepare says it created", link(BLOCK, "nowhere"), CREATES_BLOCK, changes=lambda before: {BLOCK: file_state(BLOCK_TEXT)})
scenario("a folder in its place: it can't be written", folder_at(BLOCK), [step(PREPARE), warn(texts.FILES_ERROR.format(file=BLOCK, reason="Is a directory"))], fails=("file-write-failed", texts.FILES_WRITE_FAILED.format(file=BLOCK)))

print("== system --prepare: the softdep file, compared as the block file is")
# Prepare's messages when it writes the softdep file over one with another text, and finds
# everything else in place.
REPLACES_SOFTDEP = [
    step(PREPARE),
    info(IN_PLACE),
    info(SOFTDEP_REPLACED),
    info(PARAMS_IN_PLACE),
    info(UP_TO_DATE),
]
for name, data in (
    ("more line breaks at its end", fakesys.SOFTDEP + "\n\n"),
    ("no line break at its end", fakesys.SOFTDEP[:-1]),
    ("a NUL byte", ("\0" + fakesys.SOFTDEP).encode()),
    ("a line changed", fakesys.SOFTDEP.replace("pre:\n", "post:\n", 1)),
    ("only its softdeps", "softdep nvidia pre:\nsoftdep nvidia_modeset pre:\nsoftdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n"),
    ("the block file's text", BLOCK_TEXT),
):
    scenario(f"a softdep file with {name}: replaced", put(SOFTDEP, data), REPLACES_SOFTDEP, changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a link to a file with the right text: in place, as modprobe follows it", then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")), NOTHING_TO_DO)
scenario("a link to a file with another text: the link replaced, never followed (S6)", then(put("/etc/modprobe.d/real", "# mine\n"), link(SOFTDEP, "real")), REPLACES_SOFTDEP, changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a folder in its place: it can't be written", folder_at(SOFTDEP), [step(PREPARE), info(IN_PLACE), warn(texts.FILES_ERROR.format(file=SOFTDEP, reason="Is a directory"))], fails=("file-write-failed", texts.FILES_WRITE_FAILED.format(file=SOFTDEP)))
# The softdep file with another text, and no block file: one created, the other replaced.
OTHER_SOFTDEP = then(put(BLOCK, None), put(SOFTDEP, "# mine\nsoftdep nvidia pre:\n"))
scenario("another softdep file and no block file: one created, the other replaced", OTHER_SOFTDEP, [step(PREPARE), info(CREATED), info(SOFTDEP_REPLACED), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], changes=lambda before: {BLOCK: file_state(BLOCK_TEXT), SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("another softdep file and no block file: what would change", OTHER_SOFTDEP, [step(PREPARE_PLAN), info(WOULD_CREATE), info(SOFTDEP_WOULD_REPLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], plan=True)
scenario("the softdep file can't be written: the block file is, as it comes first", then(put(BLOCK, None), put(SOFTDEP, None)), [step(PREPARE), info(CREATED), warn(texts.FILES_ERROR.format(file=SOFTDEP, reason="File too large"))], fails=("file-write-failed", texts.FILES_WRITE_FAILED.format(file=SOFTDEP)), changes=lambda before: {BLOCK: file_state(BLOCK_TEXT)}, prefix=size_limit(len(BLOCK_TEXT)))

print("== system --prepare: the GRUB file, the parameters found as grep -F finds them and added as sed adds them")
scenario("no GRUB file: the failure, before anything changes", then(put(BLOCK, None), put(GRUB, None)), [step(PREPARE)], fails=NOT_FOUND)
scenario("a folder in the GRUB file's place: the same failure", folder_at(GRUB), [step(PREPARE)], fails=NOT_FOUND)
for name, text in (
    ("no GRUB_CMDLINE_LINUX_DEFAULT line", FRESH.replace(BARE_LINE, "")),
    ("the line commented out", FRESH.replace(BARE_LINE, "#" + BARE_LINE)),
    ("the line indented", FRESH.replace(BARE_LINE, "  " + BARE_LINE)),
    ("its value without quotes", FRESH.replace(BARE_LINE, BARE_LINE.replace("'quiet splash udev.log_priority=3'", "quiet"))),
    ("export in front", FRESH.replace(BARE_LINE, "export " + BARE_LINE)),
):
    scenario(f"{name}: no line for the parameters", grub(text), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE)], fails=NO_CMDLINE)
scenario("no such line, no block file and no softdep file: both files are created first, then the failure", grub(FRESH.replace(BARE_LINE, ""), block=False), [step(PREPARE), info(CREATED), info(SOFTDEP_CREATED)], fails=NO_CMDLINE, changes=lambda before: {BLOCK: file_state(BLOCK_TEXT), SOFTDEP: file_state(fakesys.SOFTDEP)})
# Prepare's messages when it adds only the parameters, then rebuilds the menu.
ADDED_ONLY = [
    step(PREPARE),
    info(IN_PLACE),
    info(SOFTDEP_IN_PLACE),
    info(ADDED),
    info(BACKED_UP),
    *updating(),
]
for name, text in (
    ("double quotes", FRESH.replace(BARE_LINE, BARE_LINE.replace("'", '"'))),
    ("two GRUB_CMDLINE_LINUX_DEFAULT lines", FRESH + 'GRUB_CMDLINE_LINUX_DEFAULT="nomodeset"\n'),
    ("an empty value", FRESH.replace(BARE_LINE, "GRUB_CMDLINE_LINUX_DEFAULT=''\n")),
    ("the line last, without a line break", FRESH.replace(BARE_LINE, "") + BARE_LINE.rstrip("\n")),
    ("Windows line breaks", FRESH.replace("\n", "\r\n")),
    ("bytes beyond ASCII and control codes", FRESH.encode() + "# Gr\u00fc\u00dfe \x1b[31m\0\n".encode()),
):
    scenario(f"{name}: as sed adds them", grub(text), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("two GRUB_CMDLINE_LINUX_DEFAULT lines, one with odd bytes: each as it would read, control codes as '?'", grub(FRESH + "GRUB_CMDLINE_LINUX_DEFAULT='a\x1b[31m b'\r\n"), [step(PREPARE_PLAN), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(WOULD_ADD), info(texts.GRUB_LINE_WOULD_READ.format(number=6, line=FRESH_LINE)), info(f"Line 22 would read: GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} a?[31m b'?"), info(WOULD_BACK_UP), info(WOULD_UPDATE)], plan=True)
scenario("the parameters only in a comment: already in, as for grep -F", grub(FRESH + f"# {PARAMS}\n"), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), *updating()], calls=[UPDATE_GRUB])
scenario("the parameters in GRUB_CMDLINE_LINUX: already in, and in the menu", grub(FRESH.replace('GRUB_CMDLINE_LINUX=""', f'GRUB_CMDLINE_LINUX="{PARAMS}"')), NOTHING_TO_DO)
scenario("a GRUB file only root reads: the new one and the backup keep its permissions", grub(FRESH, 0o600), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))


def through_link(before):
    """Gives what prepare changes when the GRUB file is a link to a file not everyone can read.

    The backup and the new GRUB file keep the permissions of the file the link points to, and
    the new file replaces the link, as sed -i does. It is needed for that scenario. It is used
    once.

    Args:
        before: the snapshot before the run, as fakesys.snapshot() gives it.

    Returns:
        A dict {real path: its state}.
    """
    edited = grub_edit("sed", FRESH.encode())
    return {BACKUP: file_state(FRESH, 0o640), GRUB: file_state(edited, 0o640), MENU: file_state(fakesys.menu(edited), 0o600)}


scenario("a link to the GRUB file: read through it, then replaced by the new file, as sed -i", then(put("/etc/default/grub.real", FRESH, 0o640), link(GRUB, "grub.real"), lambda system: system.rebuild_menu()), ADDED_ONLY, calls=[UPDATE_GRUB], changes=through_link)
# A comment line of 80 bytes, to make a GRUB file of any size.
PADDING = "# " + "x" * 77 + "\n"


def padded(size):
    """Gives the fresh GRUB file, made longer with comment lines.

    The last of them has no line break. It is needed for the longest GRUB file prepare reads
    whole, and one a byte longer. It is used for those two scenarios.

    Args:
        size: the file's size in bytes.

    Returns:
        The file's text.
    """
    pad = size - len(FRESH)
    return FRESH + PADDING * (pad // len(PADDING)) + "#" * (pad % len(PADDING))


scenario("64 KiB, the longest it reads whole", grub(padded(65536)), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a byte longer: too long to edit (C2)", grub(padded(65537)), [step(PREPARE)], fails=("file-read-failed", texts.FILES_TOO_LONG.format(file=GRUB, size=64)))
# A GRUB file of nearly 64 KiB of empty GRUB_CMDLINE_LINUX_DEFAULT lines: with the parameters
# added to each, it is too long.
EVERY_LINE = "GRUB_CMDLINE_LINUX_DEFAULT=''\n" * (65536 // 30)
for plan, title in ((False, PREPARE), (True, PREPARE_PLAN)):
    scenario("nearly 64 KiB of empty GRUB_CMDLINE_LINUX_DEFAULT lines: too long once each has the parameters (C2)", grub(EVERY_LINE), [step(title), info(IN_PLACE), info(SOFTDEP_IN_PLACE)], fails=EDIT_FAILED, plan=plan)

print("== system --prepare: the backup")
scenario("an older backup: replaced", then(grub(FRESH), put(BACKUP, "an older backup\n")), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("the backup a link: replaced, never followed (S6)", then(grub(FRESH), put("/etc/default/mine", "mine\n"), link(BACKUP, "mine")), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a folder in the backup's place: the failure, the GRUB file as it was", then(grub(FRESH), folder_at(BACKUP)), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), warn(texts.FILES_ERROR.format(file=BACKUP, reason="Is a directory"))], fails=("backup-failed", texts.PREPARE_BACKUP_FAILED.format(file=GRUB)))
scenario("the new GRUB file can't be written: the failure, the old one as it was", grub(FRESH), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), warn(texts.FILES_ERROR.format(file=GRUB, reason="File too large"))], fails=EDIT_FAILED, changes=lambda before: {BACKUP: before[rel(GRUB)]}, prefix=size_limit(len(FRESH)))

print("== system --prepare: the GRUB menu, rebuilt only if it lacks the parameters")
# A menu built before the parameters were added.
STALE = put(MENU, fakesys.menu(FRESH), 0o600)

# Prepare's messages when only the menu lacks the parameters, before it rebuilds it.
MENU_ONLY = [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE)]


def rebuilt(before):
    """Gives what prepare changes when it rebuilds only the menu: the menu, from PREPARED.

    It is needed for the scenarios of the menu. It is used for each of them that rebuilds it.

    Args:
        before: the snapshot before the run, as fakesys.snapshot() gives it.

    Returns:
        A dict {real path: its state}.
    """
    return {MENU: file_state(fakesys.menu(PREPARED), 0o600)}


scenario("no menu: built", put(MENU, None), MENU_ONLY + updating(), calls=[UPDATE_GRUB], changes=rebuilt)
scenario("a menu without the parameters: rebuilt", STALE, MENU_ONLY + updating(), calls=[UPDATE_GRUB], changes=rebuilt)
scenario("a link to a menu with them: up to date", then(put("/boot/grub/real.cfg", fakesys.menu(PREPARED), 0o600), link(MENU, "real.cfg")), NOTHING_TO_DO)
scenario("the parameters only past 64 KiB of it: up to date, however long it is", put(MENU, "#" * 100000 + f"\nlinux /boot/vmlinuz {PARAMS}\n", 0o600), NOTHING_TO_DO)
scenario("no update-grub: grub-mkconfig, which update-grub runs", then(STALE, program("update-grub", installed=False)), MENU_ONLY + updating("grub-mkconfig"), calls=[GRUB_MKCONFIG], changes=rebuilt)
# The failure when there's nothing to rebuild the menu with.
NO_TOOL = ("no-grub-tool", texts.GRUB_NO_TOOL)

# A build without update-grub and without grub-mkconfig.
NO_GRUB_TOOL = then(program("update-grub", installed=False), program("grub-mkconfig", installed=False))
for plan, title in ((False, PREPARE), (True, PREPARE_PLAN)):
    scenario("neither update-grub nor grub-mkconfig: the failure", then(STALE, NO_GRUB_TOOL), [step(title), *MENU_ONLY[1:]], fails=NO_TOOL, plan=plan)
# What a failing update-grub prints.
GRUB_ERROR = "/usr/bin/grub-probe: error: failed to get canonical path of `/dev/root'."

# A fake update-grub that prints it on stderr and fails.
FAILING_UPDATE = f"echo {shlex.quote(GRUB_ERROR)} >&2; exit 1"
scenario("update-grub fails: its lines, then the failure", then(STALE, program("update-grub", FAILING_UPDATE)), MENU_ONLY + [info(texts.GRUB_UPDATING.format(program="update-grub")), info(GRUB_ERROR)], fails=UPDATE_FAILED, calls=[UPDATE_GRUB])

print("== system --prepare: the preflight")
scenario("not root", fresh, [], fails=NOT_ROOT, prefix=AS_USER)
scenario("kernel lockdown", then(fresh, lambda system: system.set_lockdown("integrity")), [], fails=LOCKDOWN)

print("== system --restore: as prepare leaves the reference, and without the softdep file")
# Restore's messages as prepare leaves the reference.
RESTORED = [
    step(BLOCKS),
    removed(BLOCK),
    removed(SOFTDEP),
    info(REMOVED_PARAMS),
    *updating(),
]

# Restore's messages without the softdep file, which it says isn't there.
RESTORED_WITHOUT_SOFTDEP = [step(BLOCKS), removed(BLOCK), info(NO_SOFTDEP), info(REMOVED_PARAMS), *updating()]
restore("as prepare leaves it", as_prepare_leaves_it, RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("without the softdep file: restore says that it isn't there", without_softdep, RESTORED_WITHOUT_SOFTDEP, calls=RESTORE_CALLS, changes=restored())
restore("the softdep file a link: the link removed, never followed", then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")), RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("a folder in the softdep file's place: left there, and restore says that there is no file", folder_at(SOFTDEP), RESTORED_WITHOUT_SOFTDEP, calls=RESTORE_CALLS, changes=lambda before: {**restored()(before), SOFTDEP: before[rel(SOFTDEP)]})
restore("nothing to remove: the menu rebuilt all the same", fresh, [step(BLOCKS), info(NO_BLOCK), info(NO_SOFTDEP), info(NO_PARAMS), *updating()], calls=RESTORE_CALLS)

print("== system --plan restore: what --restore would change, and nothing changed")
# What restore's plan says the GRUB_CMDLINE_LINUX_DEFAULT line would read, without the parameters.
BARE = texts.GRUB_LINE_WOULD_READ.format(number=6, line=BARE_LINE.rstrip())

# Restore's plan as prepare leaves the reference.
RESTORE_PLAN = [
    step(BLOCKS_PLAN),
    would_remove(BLOCK),
    would_remove(SOFTDEP),
    info(WOULD_REMOVE_PARAMS),
    info(BARE),
    info(WOULD_UPDATE),
]
restore("as prepare leaves it", as_prepare_leaves_it, RESTORE_PLAN, plan=True)
restore("without the softdep file", without_softdep, [*RESTORE_PLAN[:2], info(NO_SOFTDEP), *RESTORE_PLAN[3:]], plan=True)
restore("nothing to remove: it would rebuild the menu all the same", fresh, [step(BLOCKS_PLAN), info(NO_BLOCK), info(NO_SOFTDEP), info(NO_PARAMS), info(WOULD_UPDATE)], plan=True)
# The GRUB file as prepare leaves it, and a second line with the parameters and odd bytes.
ODD = PREPARED + f"GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} a\x1b[31m b'\r\n"
restore("two lines with the parameters, one with odd bytes: each as awk would leave it", grub(ODD), [*RESTORE_PLAN[:4], *would_read(ODD.encode()), info(WOULD_UPDATE)], plan=True)
restore("no GRUB file: the failure, after the files it would remove", put(GRUB, None), RESTORE_PLAN[:3], fails=NOT_FOUND, plan=True)
restore("no update-grub: grub-mkconfig", program("update-grub", installed=False), [*RESTORE_PLAN[:-1], info(texts.GRUB_WOULD_UPDATE.format(program="grub-mkconfig"))], plan=True)
restore("neither update-grub nor grub-mkconfig: the failure", NO_GRUB_TOOL, RESTORE_PLAN[:-1], fails=NO_TOOL, plan=True)
restore("not root: the preflight, as for --restore", as_prepare_leaves_it, [], fails=NOT_ROOT, prefix=AS_USER, plan=True)

print("== system --restore: the parameters, as awk removes them")
for name, text, mode in (
    ("at the end of the value", FRESH.replace("udev.log_priority=3'", f"udev.log_priority=3 {PARAMS}'"), 0o644),
    ("twice in it", PREPARED.replace(PARAMS, f"{PARAMS} {PARAMS}"), 0o644),
    ("in a comment too", PREPARED + f"# {PARAMS}\n", 0o644),
    ("in the last line, without a line break: awk adds one", FRESH.replace(BARE_LINE, "") + BARE_LINE.replace("'q", f"'{PARAMS} q").rstrip("\n"), 0o644),
    ("with Windows line breaks", PREPARED.replace("\n", "\r\n"), 0o644),
    ("in double quotes", PREPARED.replace("'", '"'), 0o644),
    ("in a GRUB file only root reads: it keeps its permissions", PREPARED, 0o600),
):
    restore(f"the parameters {name}", grub(text, mode), RESTORED, calls=RESTORE_CALLS, changes=restored())

print("== system --restore: what stops it")
restore("no GRUB file: the failure, after the block file and the softdep file are removed", put(GRUB, None), [step(BLOCKS), removed(BLOCK), removed(SOFTDEP)], fails=NOT_FOUND, changes=lambda before: {BLOCK: None, SOFTDEP: None})
restore("the block file can't be removed", as_prepare_leaves_it, [step(BLOCKS), warn(texts.FILES_ERROR.format(file=BLOCK, reason="Device or resource busy"))], fails=("file-remove-failed", texts.FILES_REMOVE_FAILED.format(file=BLOCK)), prefix=mounted_on_itself(BLOCK))
restore("the softdep file can't be removed", as_prepare_leaves_it, [step(BLOCKS), removed(BLOCK), warn(texts.FILES_ERROR.format(file=SOFTDEP, reason="Device or resource busy"))], fails=("file-remove-failed", texts.FILES_REMOVE_FAILED.format(file=SOFTDEP)), changes=lambda before: {BLOCK: None}, prefix=mounted_on_itself(SOFTDEP))
restore("the new GRUB file can't be written: the old one as it was", as_prepare_leaves_it, [step(BLOCKS), removed(BLOCK), removed(SOFTDEP), warn(texts.FILES_ERROR.format(file=GRUB, reason="File too large"))], fails=EDIT_FAILED, changes=lambda before: {BLOCK: None, SOFTDEP: None}, prefix=size_limit(len(grub_edit("awk", PREPARED.encode())) - 1))
restore("update-grub fails", program("update-grub", FAILING_UPDATE), [step(BLOCKS), removed(BLOCK), removed(SOFTDEP), info(REMOVED_PARAMS), info(texts.GRUB_UPDATING.format(program="update-grub")), info(GRUB_ERROR)], fails=UPDATE_FAILED, calls=RESTORE_CALLS, changes=lambda before: {BLOCK: None, SOFTDEP: None, GRUB: file_state(grub_edit("awk", PREPARED.encode()))})
restore("not root", as_prepare_leaves_it, [], fails=NOT_ROOT, prefix=AS_USER)
restore("kernel lockdown", lambda system: system.set_lockdown("confidentiality"), [], fails=LOCKDOWN)

print("== H7: the run lock, which system --prepare and --restore take after the preflight")
# The failure while another egpuctl holds the run lock: (result code, message).
BUSY = (
    "busy",
    texts.RUNLOCK_BUSY,
)

# The locks taken, as another egpuctl would hold them, until the end of these scenarios.
held = []


def holding(system):
    """Takes the run lock of a fake system, as another egpuctl would hold it.

    The lock stays taken until the end of the run lock's scenarios. It is needed to show that
    prepare and restore stop at once rather than wait for the lock, and that their plans don't
    take it. It is used as a build for those scenarios.

    Args:
        system: the FakeSystem whose run lock to take.
    """
    held.append(system.hold_run_lock())


scenario("while another egpuctl holds the run lock: busy, right after the preflight", then(fresh, holding), [], fails=BUSY)
scenario("while another egpuctl holds the run lock: the same output, as a plan takes none", then(fresh, holding), FRESH_PLAN, plan=True)
restore("while another egpuctl holds the run lock: busy, right after the preflight", holding, [], fails=BUSY)
restore("while another egpuctl holds the run lock: the same output, as a plan takes none", holding, RESTORE_PLAN, plan=True)
for holder in held:
    holder.close()

# While system --prepare holds the run lock and rebuilds the menu, the fake update-grub starts
# link --lock, which must stop with busy.
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    system.add_program("update-grub", fakesys.GRUB_REBUILD + f'{shlex.quote(egpuctl)} link --lock 4 --json > "$call/lock" 2>&1\n' + 'echo "exit $?" >> "$call/lock"\n')
    rc = run([egpuctl, "system", "--prepare"], system.root)[0]
    with open(os.path.join(system.root, "calls", "0", "lock"), "rb") as f:
        inner = f.read()
if (rc, inner) == (0, result(False, *BUSY) + b"exit 1\n"):
    ok("link --lock started while system --prepare goes on: busy; --prepare goes on")
else:
    fail("link --lock during system --prepare", f"--prepare's exit {rc}, the lock printed {inner!r}")

print("== R2: nobody reads stdout; system --prepare still finishes, logs everything and exits with 0")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    _, _, want_journal = expected(FRESH_DONE, True, None, None, texts.PREPARE_DONE)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl, "system", "--prepare", "--json"], system.root, stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (0, b"", want_journal, [UPDATE_GRUB]) and os.path.exists(system.path(BLOCK)):
        ok("system --prepare --json into a closed pipe: exit 0, the whole journal, the files written")
    else:
        fail("system --prepare --json into a closed pipe", f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
