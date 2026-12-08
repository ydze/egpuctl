"""Checks egpuctl system --prepare and --restore, and their plans, on fake systems, against v4.

--prepare and --restore do what v4's cmd_prepare() and cmd_uninstall() did; their dry runs are
system --plan prepare and --plan restore. Each scenario builds a fake system and runs one of them
on it, on the terminal and with --json, each on a fresh one. stdout, stderr, the journal, the
programs called and every file in the folders prepare and restore change (/etc/default,
/etc/modprobe.d, /etc/systemd/system, /etc/udev/rules.d, /usr/local/sbin and /boot, with their
permissions) are compared with what v4 does, apart from the changes under Feature parity in
docs/parity.md. What the GRUB file must become comes from v4's own sed and awk, taken from V4 and
run on a scratch copy of the file; the block file's text and the kernel parameters are compared
with V4's too. It is needed because these two commands change how the laptop boots: a wrong GRUB
file can keep it from booting, and without the block the driver loads before the lock. It runs
as CTest's test blocks, in every build.

Prepare writes the softdep file too, which restore removes; the fake systems here start as
prepare leaves the laptop, with both files, unless a scenario says otherwise, as for this laptop
as v4 left it. A dry run must change no file and run no program. The failures come from the
system, as they would on the laptop: a folder in the way of a file, a file bind-mounted onto
itself, which can't be removed (EBUSY), and a file size limit (RLIMIT_FSIZE, with SIGXFSZ
ignored), past which a write fails (EFBIG). Then the run lock (H7): --prepare and --restore stop
with busy while another egpuctl holds it, before anything else, and link --lock started while
--prepare goes on does too; the dry runs take none. Last, R2: --prepare finishes when nobody
reads what it prints.

Usage: check_blocks.py EGPUCTL V4

EGPUCTL is the egpuctl built, and V4 is v4's script, reference/egpu-linklock-v4.sh. It prints
one line per check, then a last line that sums up. Exits with 0 when every check passed, 1
otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# testlib is in tests/, which the line above puts on the path.
from testlib import SYNC, check_json_lines, fail, finish, ok, result, run
# testlib puts tests/fakesystem, where fakesys is, on the path.
import fakesys
from fakesys import PARAMS, V4_BLOCK

# The egpuctl built and v4's script, as CTest gives them.
egpuctl, v4 = sys.argv[1], sys.argv[2]

# The block file's path, v4's.
BLOCK = "/etc/modprobe.d/egpu-linklock.conf"

# The softdep file's path, which prepare writes and restore removes.
SOFTDEP = "/etc/modprobe.d/egpuctl-softdep.conf"

# The GRUB file, whose kernel command line prepare and restore edit.
GRUB = "/etc/default/grub"

# v4's backup of the GRUB file, which prepare writes before it edits the file.
BACKUP = "/etc/default/grub.egpu-backup"

# The GRUB menu, which update-grub and grub-mkconfig rebuild.
MENU = "/boot/grub/grub.cfg"

# The udev rule of v3's and v4's boot service, which restore removes.
RULE = "/etc/udev/rules.d/99-egpu-linklock.rules"

# The systemd unit of that boot service, which restore removes too.
UNIT = "/etc/systemd/system/egpu-linklock.service"

# v4's copy of itself, which v4 installed and restore keeps.
COPY = "/usr/local/sbin/egpu-linklock"

# The programs prepare and restore run. This one rebuilds the GRUB menu.
UPDATE_GRUB = ("update-grub", [])

# This one rebuilds it when update-grub isn't installed, as in v4.
GRUB_MKCONFIG = ("grub-mkconfig", ["-o", MENU])

# What restore runs after the boot service's step, as v4: systemd and udev read their files again.
RELOADS = [("systemctl", ["daemon-reload"]), ("udevadm", ["control", "--reload"])]

# What restore runs when it succeeds.
RESTORE_CALLS = RELOADS + [UPDATE_GRUB]

# What they say: v4's words, and new ones where egpuctl does something v4 didn't. This is
# prepare's step title.
PREPARE = "Blocking automatic loading of the NVIDIA driver"

# The step title of prepare's plan.
PREPARE_DRY = PREPARE + " (dry run)"

# What prepare says when the block file is in place.
IN_PLACE = f"Block for apps / nvidia-modprobe: already in place ({BLOCK})"

# What prepare says when the softdep file is in place.
SOFTDEP_IN_PLACE = f"Block for modules with a softdep: already in place ({SOFTDEP})"

# What prepare says when the GRUB file has the parameters.
PARAMS_IN_PLACE = f"Boot parameters: already in {GRUB}"

# What prepare says when the menu has the parameters.
UP_TO_DATE = "GRUB menu already up to date"

# What prepare says when it wrote the block file.
CREATED = f"Created {BLOCK}"

# What prepare says when it wrote the softdep file.
SOFTDEP_CREATED = f"Created {SOFTDEP}"

# What prepare's plan says of a softdep file it would write.
SOFTDEP_WOULD_CREATE = f"Would create {SOFTDEP}"

# What prepare says when it added the parameters to the GRUB file.
ADDED = f"Added to the kernel command line: {PARAMS}"

# What prepare says of the backup it made before that.
BACKED_UP = f"Backup of the old file: {BACKUP}"

# What prepare's plan says of a block file it would write.
WOULD_CREATE = f"Would create {BLOCK}"

# What prepare's plan says of the parameters it would add.
WOULD_ADD = f"Would add to the kernel command line: {PARAMS}"

# What prepare's plan says of the backup it would make.
WOULD_BACK_UP = f"Would back up the old file as {BACKUP}"

# The text of prepare's result in JSON.
PREPARE_DONE = "Done. Reboot now."

# Prepare's closing text on the terminal.
PREPARE_CLOSING = (
    "== Done. Reboot now. After the reboot the eGPU stays unused until you run:\n"
    "       sudo egpuctl link --lock 4"
)

# A plan's last line, and the text of its result in JSON.
DRY_DONE = "Dry run: nothing was changed."

# A plan's closing text on the terminal.
DRY_CLOSING = "== " + DRY_DONE

# What a plan says of the menu it would rebuild.
WOULD_UPDATE = "Would update the GRUB menu with update-grub"

# Restore's first step title: v3's and v4's boot service.
SETUP = "Removing the automatic setup"

# Restore's second step title: the block file, the softdep file and the parameters.
BLOCKS = "Removing the driver-autoload blocks"

# The first step title of restore's plan.
SETUP_DRY = SETUP + " (dry run)"

# The second step title of restore's plan.
BLOCKS_DRY = BLOCKS + " (dry run)"

# What restore says when it removed the parameters from the GRUB file.
REMOVED_PARAMS = f"Removed from the kernel command line: {PARAMS}"

# What restore's plan says of the parameters it would remove.
WOULD_REMOVE_PARAMS = f"Would remove from the kernel command line: {PARAMS}"

# What restore says when there's no block file.
NO_BLOCK = f"{BLOCK} is not there; nothing to remove"

# What restore says when the GRUB file hasn't the parameters.
NO_PARAMS = f"The boot parameters are not in {GRUB}; nothing to remove"

# What restore says of v4's copy, which it keeps.
KEPT = f"Kept {COPY}, which egpu-linklock installed: delete it by hand once you no longer need it"

# What restore's plan says of it.
WOULD_KEEP = f"Would keep {COPY}, which egpu-linklock installed: delete it by hand once you no longer need it"

# v4's copy of itself, as a stand-in: its first lines.
V4_COPY_TEXT = "#!/usr/bin/env bash\n# egpu-linklock v4\n"

# The text of restore's result in JSON.
RESTORE_DONE = "Done. Reboot to return to the normal setup."

# Restore's closing text on the terminal.
RESTORE_CLOSING = (
    "== Done. Reboot to return to the normal setup. Note: without the link lock, the NVIDIA\n"
    "   driver loads at boot as before, and rendering on the eGPU will reset the laptop again."
)

# v4's failure when there's no GRUB file: (result code, message).
NOT_FOUND = ("grub-file-missing", f"{GRUB} not found")

# v4's failure when the GRUB file has no GRUB_CMDLINE_LINUX_DEFAULT line.
NO_CMDLINE = ("no-grub-cmdline", f"No GRUB_CMDLINE_LINUX_DEFAULT line in {GRUB}")

# v4's failure when the edited GRUB file can't be made or written.
EDIT_FAILED = ("file-write-failed", f"Editing {GRUB} failed")

# v4's failure when update-grub or grub-mkconfig fails.
UPDATE_FAILED = ("grub-update-failed", "Updating GRUB failed")

# v4's failure when egpuctl doesn't run as root.
NOT_ROOT = ("not-root", "Please run with sudo.")

# v4's failure under kernel lockdown.
LOCKDOWN = (
    "lockdown",
    "Kernel lockdown is on (usually because of Secure Boot), which blocks PCI register writes.",
)

# The GRUB file before any prepare: without the parameters.
FRESH = fakesys.grub_file(params=False)

# The GRUB file as v4's prepare leaves it: with the parameters.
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


# ---- v4 itself: its texts, and its sed and awk on the GRUB file

# v4's script, from which its texts, its sed and its awk are taken.
script = open(v4, encoding="utf-8").read()


def from_v4(pattern):
    """Gives the first group of a pattern's first match in v4's script.

    It is needed so that the texts compared with v4's come from v4 itself. It is used for each of
    them.

    Args:
        pattern: the regular expression, with one group; ^ and $ match at each line, and . matches
            a line break.

    Returns:
        The group's text, or "" when the pattern doesn't match.
    """
    match = re.search(pattern, script, re.M | re.S)
    return match.group(1) if match else ""


# v4's MODCONF_TEXT, the block file's text, without printf's line break.
V4_MODCONF = from_v4(r'^MODCONF_TEXT="(.*?)(?<!\\)"$').replace('\\"', '"')

# v4's PARAMS, the kernel parameters prepare adds.
V4_PARAMS = from_v4(r'^PARAMS="([^"]*)"')

# The sed command of apply_blocks() as bash passes it: \" is ", \\ is \, $PARAMS its value.
V4_SED = (from_v4(r'sed -i -E "(s/.*?)" "\$GRUB_FILE"').replace('\\"', '"').replace("\\\\", "\\").replace("$PARAMS", PARAMS))

# The awk program with which v4 removes the parameters, which it gets as p.
V4_AWK = from_v4(r"awk -v p=\"\$PARAMS\" '(.*?)' \"\$GRUB_FILE\"")


def v4_edit(tool, data):
    """Gives what v4's sed or awk makes of a GRUB file.

    The sed is prepare's, the awk v4's undo, which egpuctl's restore follows. They run on a
    scratch copy of the file, with LC_ALL=C. It is needed so that what the GRUB file must become
    comes from v4 itself. It is used by the scenarios that edit the GRUB file.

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
        command = (["sed", "-E", V4_SED, path] if tool == "sed" else ["awk", "-v", f"p={PARAMS}", V4_AWK, path])
        return subprocess.run(command, capture_output=True, check=True, env={"LC_ALL": "C", "PATH": "/usr/bin"}).stdout


def would_read(data):
    """Gives what system --plan restore shows of the lines v4's awk changes in a GRUB file.

    Each line that differs shows by its number, as it would read, any byte but printable ASCII
    as '?'. A line break that awk adds at the end changes no line. It is needed for the plan of a
    GRUB file with odd bytes. It is used for one scenario.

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
    old, new = lines(data), lines(v4_edit("awk", data))
    return [info(f"Line {n} would read: " + "".join(chr(c) if 0x20 <= c <= 0x7e else "?" for c in line)) for n, line in enumerate(new, 1) if n > len(old) or line != old[n - 1]]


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
    return info(f"Removed {path}")


def would_remove(path):
    """Gives what restore's plan says of a file it would remove.

    It is needed so that the plan's messages read short. It is used for every file it would
    remove.

    Args:
        path: the file's path.

    Returns:
        The info message.
    """
    return info(f"Would remove {path}")


def updating(program="update-grub"):
    """Gives what grub_update_menu() says, then the lines the fake program prints.

    It is needed for every run that rebuilds the menu. It is used for each of them.

    Args:
        program: the program that rebuilds it, update-grub or grub-mkconfig.

    Returns:
        A list of info messages.
    """
    return [info(f"Updating the GRUB menu with {program}"), *map(info, fakesys.UPDATE_LINES)]


def line(event, **members):
    """Gives a JSON line as egpuctl prints it, without the result line's members.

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
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n== {text}\n")
            journal.append(f"egpuctl user.notice == {text}")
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

    It is needed for every file a scenario expects to be written. It is used for each of them.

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

    It runs on the terminal and with --json, each on a fresh system that build makes, which
    starts with the softdep file, as prepare leaves it. The exit code, stdout, stderr, the
    journal, the programs called and the files must be what is expected: the messages, then the
    closing text and the result, or the failure. It is needed for every scenario of prepare and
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
        closing, done = DRY_CLOSING, DRY_DONE
    elif command == "restore":
        closing, done = RESTORE_CLOSING, RESTORE_DONE
    else:
        closing, done = PREPARE_CLOSING, PREPARE_DONE
    action = ["--plan", command] if plan else [f"--{command}"]
    for json_mode in (False, True):
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            # As prepare leaves the laptop.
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

    It is needed for the scenarios in which prepare writes files. It is used for each of them.

    Args:
        block: whether it writes the block file.
        softdep: whether it writes the softdep file; None for as the block file.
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
            found[BLOCK] = file_state(V4_BLOCK)
        if block if softdep is None else softdep:
            found[SOFTDEP] = file_state(fakesys.SOFTDEP)
        if params:
            found[BACKUP] = ("file", mode, data)
            data = v4_edit("sed", data)
            found[GRUB] = ("file", mode, data)
        if menu:
            found[MENU] = file_state(fakesys.menu(data), 0o600)
        return found
    return changes


def restored(block=True, params=True, service=False):
    """Gives a function that tells what restore changes, as scenario() takes it.

    The menu is rebuilt in any case. It is needed for the scenarios in which restore changes
    files. It is used for each of them.

    Args:
        block: whether it removes the block file and the softdep file.
        params: whether it removes the parameters from the GRUB file.
        service: whether it removes the boot service.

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
        if service:
            found[RULE] = found[UNIT] = None
        if block:
            found[BLOCK] = found[SOFTDEP] = None
        if params:
            data = v4_edit("awk", data)
            found[GRUB] = ("file", mode, data)
        found[MENU] = file_state(fakesys.menu(data), 0o600)
        return found
    return changes


# ---- fake systems: as v4 left them unless a build changes them

def as_prepare_leaves_it(system):
    """Leaves the fake system as it starts: as prepare leaves the laptop.

    It is needed as the build of the scenarios that start there. It is used for each of them.

    Args:
        system: the FakeSystem to build on.
    """
    pass


def as_v4_left_it(system):
    """Builds this laptop as v4 left it: without the softdep file, which v4 never wrote.

    It is needed to show that prepare adds the file and restore goes on without it. It is used
    for those scenarios.

    Args:
        system: the FakeSystem to build on.
    """
    system.set_softdep_file(None)


def grub(text, mode=0o644, block=True):
    """Gives a build with a GRUB file, and the menu built from it.

    It is needed for the scenarios of the GRUB file. It is used for each of them.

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


# This laptop before any prepare: no block file, no softdep file, no parameters.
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

    It is needed for the files that can't be written or removed. It is used for each of them.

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
        script: the bash it runs, or None for the fake's own.
        installed: whether it is installed.

    Returns:
        A function that builds the system on the FakeSystem it is given.
    """
    return lambda system: system.add_program(name, script, installed)


# ---- the scenarios

print("== v4's texts, from v4 itself: the block file, the kernel parameters, its sed and awk")
for what, good in (
    ("its MODCONF_TEXT is the fake block file's, with printf's line break", V4_MODCONF + "\n" == V4_BLOCK),
    ("its PARAMS are the parameters egpuctl uses", V4_PARAMS == PARAMS),
    ("its sed command and its awk program found", V4_SED.startswith("s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\\1modprobe") and "index($0, p \" \")" in V4_AWK),
):
    if good:
        ok(what)
    else:
        fail(what)

print("== system --prepare: this laptop as prepare leaves it, as v4 left it, and a fresh one")
# What prepare says when everything is in place.
ALL_IN_PLACE = [info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)]

# Prepare's messages when it has nothing to do.
NOTHING_TO_DO = [step(PREPARE), *ALL_IN_PLACE]

# Prepare's messages on a fresh laptop: everything written, the menu rebuilt.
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

# Prepare's plan on a fresh laptop.
FRESH_DRY = [
    step(PREPARE_DRY),
    info(WOULD_CREATE),
    info(SOFTDEP_WOULD_CREATE),
    info(WOULD_ADD),
    info(f"Line 6 would read: {FRESH_LINE}"),
    info(WOULD_BACK_UP),
    info("Would update the GRUB menu with update-grub"),
]
scenario("as prepare leaves it: all in place", as_prepare_leaves_it, NOTHING_TO_DO)
scenario("as prepare leaves it", as_prepare_leaves_it, [step(PREPARE_DRY), *ALL_IN_PLACE], plan=True)
scenario("as v4 left it: the softdep file added", as_v4_left_it, [step(PREPARE), info(IN_PLACE), info(SOFTDEP_CREATED), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("as v4 left it", as_v4_left_it, [step(PREPARE_DRY), info(IN_PLACE), info(SOFTDEP_WOULD_CREATE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)], plan=True)
scenario("a fresh laptop", fresh, FRESH_DONE, calls=[UPDATE_GRUB], changes=prepared())
scenario("a fresh laptop: what would change", fresh, FRESH_DRY, plan=True)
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

print("== system --prepare's backup keeps the times, as cp -a; --prepare again changes nothing;")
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
    want = (0, *expected(NOTHING_TO_DO, False, None, PREPARE_CLOSING, PREPARE_DONE), [])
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

print("== system --prepare: the block file, as v4 compares it with its text")
# Prepare's messages when it writes the block file and finds everything else in place.
REPLACED = [
    step(PREPARE),
    info(CREATED),
    info(SOFTDEP_IN_PLACE),
    info(PARAMS_IN_PLACE),
    info(UP_TO_DATE),
]
for name, data in (
    ("with more line breaks at its end", V4_BLOCK + "\n\n"),
    ("without its last line break", V4_BLOCK[:-1]),
    ("with a NUL byte, which bash's $(<) dropped", V4_BLOCK.replace("install nvidia /", "install nvidia\0 /").encode()),
):
    scenario(f"v4's text {name}: in place", put(BLOCK, data), NOTHING_TO_DO)
for name, data in (
    ("a line changed", V4_BLOCK.replace("# Makes", "# makes")),
    ("Windows line breaks", V4_BLOCK.replace("\n", "\r\n")),
    ("its first line missing", V4_BLOCK.split("\n", 1)[1]),
    ("nothing", ""),
):
    scenario(f"a block file with {name}: replaced", put(BLOCK, data), REPLACED, changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("no block file", put(BLOCK, None), REPLACED, changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a link to v4's text: in place, as v4's [[ -f ]] follows it", then(put("/etc/modprobe.d/real", V4_BLOCK), link(BLOCK, "real")), NOTHING_TO_DO)
scenario("a link to another text: the link replaced, never followed (S6)", then(put("/etc/modprobe.d/real", "# mine\n"), link(BLOCK, "real")), REPLACED, changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a dangling link: replaced", link(BLOCK, "nowhere"), REPLACED, changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a folder in its place: v4's message", folder_at(BLOCK), [step(PREPARE), warn(f"{BLOCK}: Is a directory")], fails=("file-write-failed", f"Could not write {BLOCK}"))

print("== system --prepare: the softdep file, compared as the block file")
# Prepare's messages when it writes the softdep file and finds everything else in place.
SOFTDEP_REPLACED = [
    step(PREPARE),
    info(IN_PLACE),
    info(SOFTDEP_CREATED),
    info(PARAMS_IN_PLACE),
    info(UP_TO_DATE),
]
for name, data in (
    ("with more line breaks at its end", fakesys.SOFTDEP + "\n\n"),
    ("without its last line break", fakesys.SOFTDEP[:-1]),
):
    scenario(f"its text {name}: in place", put(SOFTDEP, data), NOTHING_TO_DO)
for name, data in (
    ("a line changed", fakesys.SOFTDEP.replace("pre:\n", "post:\n", 1)),
    ("only its softdeps", "softdep nvidia pre:\nsoftdep nvidia_modeset pre:\nsoftdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n"),
    ("v4's block file's text", V4_BLOCK),
):
    scenario(f"a softdep file with {name}: replaced", put(SOFTDEP, data), SOFTDEP_REPLACED, changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a link to its text: in place, as modprobe follows it", then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")), NOTHING_TO_DO)
scenario("a link to another text: the link replaced, never followed (S6)", then(put("/etc/modprobe.d/real", "# mine\n"), link(SOFTDEP, "real")), SOFTDEP_REPLACED, changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a folder in its place: it can't be written", folder_at(SOFTDEP), [step(PREPARE), info(IN_PLACE), warn(f"{SOFTDEP}: Is a directory")], fails=("file-write-failed", f"Could not write {SOFTDEP}"))
scenario("it can't be written: the block file written, as it comes first", then(put(BLOCK, None), put(SOFTDEP, None)), [step(PREPARE), info(CREATED), warn(f"{SOFTDEP}: File too large")], fails=("file-write-failed", f"Could not write {SOFTDEP}"), changes=lambda before: {BLOCK: file_state(V4_BLOCK)}, prefix=size_limit(len(V4_BLOCK)))

print("== system --prepare: the GRUB file, as v4's grep finds the parameters and its sed adds them")
scenario("no GRUB file: v4's message, before anything changes", then(put(BLOCK, None), put(GRUB, None)), [step(PREPARE)], fails=NOT_FOUND)
scenario("a folder in its place: the same", folder_at(GRUB), [step(PREPARE)], fails=NOT_FOUND)
for name, text in (
    ("no GRUB_CMDLINE_LINUX_DEFAULT line", FRESH.replace(BARE_LINE, "")),
    ("the line commented out", FRESH.replace(BARE_LINE, "#" + BARE_LINE)),
    ("the line indented", FRESH.replace(BARE_LINE, "  " + BARE_LINE)),
    ("its value without quotes", FRESH.replace(BARE_LINE, BARE_LINE.replace("'quiet splash udev.log_priority=3'", "quiet"))),
    ("export in front", FRESH.replace(BARE_LINE, "export " + BARE_LINE)),
):
    scenario(f"{name}: v4's message", grub(text), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE)], fails=NO_CMDLINE)
scenario("no such line and no block file: the block file comes first, as in v4", grub(FRESH.replace(BARE_LINE, ""), block=False), [step(PREPARE), info(CREATED), info(SOFTDEP_CREATED)], fails=NO_CMDLINE, changes=lambda before: {BLOCK: file_state(V4_BLOCK), SOFTDEP: file_state(fakesys.SOFTDEP)})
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
    ("two such lines", FRESH + 'GRUB_CMDLINE_LINUX_DEFAULT="nomodeset"\n'),
    ("an empty value", FRESH.replace(BARE_LINE, "GRUB_CMDLINE_LINUX_DEFAULT=''\n")),
    ("the line last, without a line break", FRESH.replace(BARE_LINE, "") + BARE_LINE.rstrip("\n")),
    ("Windows line breaks", FRESH.replace("\n", "\r\n")),
    ("bytes beyond ASCII and control codes", FRESH.encode() + "# Gr\u00fc\u00dfe \x1b[31m\0\n".encode()),
):
    scenario(f"{name}: as v4's sed", grub(text), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("two lines with odd bytes: each as it would read, control codes as '?'", grub(FRESH + "GRUB_CMDLINE_LINUX_DEFAULT='a\x1b[31m b'\r\n"), [step(PREPARE_DRY), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(WOULD_ADD), info(f"Line 6 would read: {FRESH_LINE}"), info(f"Line 22 would read: GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} a?[31m b'?"), info(WOULD_BACK_UP), info("Would update the GRUB menu with update-grub")], plan=True)
scenario("the parameters only in a comment: already in, as for v4's grep -F", grub(FRESH + f"# {PARAMS}\n"), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), *updating()], calls=[UPDATE_GRUB])
scenario("the parameters in GRUB_CMDLINE_LINUX: already in, and in the menu", grub(FRESH.replace('GRUB_CMDLINE_LINUX=""', f'GRUB_CMDLINE_LINUX="{PARAMS}"')), NOTHING_TO_DO)
scenario("a GRUB file only root reads: the new one and the backup keep its permissions", grub(FRESH, 0o600), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))


def through_link(before):
    """Gives what prepare changes when the GRUB file is a link to a file only its group reads.

    The backup and the new GRUB file keep the permissions of the file the link points to, and
    the new file replaces the link, as sed -i does. It is needed for that scenario. It is used
    once.

    Args:
        before: the snapshot before the run, as fakesys.snapshot() gives it.

    Returns:
        A dict {real path: its state}.
    """
    edited = v4_edit("sed", FRESH.encode())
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
scenario("a byte longer: too long to edit (C2)", grub(padded(65537)), [step(PREPARE)], fails=("file-read-failed", f"Could not read {GRUB}: it is longer than 64 KiB"))
# A GRUB file of nearly 64 KiB of empty GRUB_CMDLINE_LINUX_DEFAULT lines: with the parameters
# added to each, it is too long.
EVERY_LINE = "GRUB_CMDLINE_LINUX_DEFAULT=''\n" * (65536 // 30)
for plan, title in ((False, PREPARE), (True, PREPARE_DRY)):
    scenario("every line of 64 KiB such a line: the edit doesn't fit (C2)", grub(EVERY_LINE), [step(title), info(IN_PLACE), info(SOFTDEP_IN_PLACE)], fails=EDIT_FAILED, plan=plan)

print("== system --prepare: the backup")
scenario("an older backup: replaced", then(grub(FRESH), put(BACKUP, "an older backup\n")), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("the backup a link: replaced, never followed (S6)", then(grub(FRESH), put("/etc/default/mine", "mine\n"), link(BACKUP, "mine")), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a folder in the backup's place: v4's message, the GRUB file as it was", then(grub(FRESH), folder_at(BACKUP)), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), warn(f"{BACKUP}: Is a directory")], fails=("backup-failed", f"Could not back up {GRUB}"))
scenario("the new GRUB file can't be written: v4's message, the old one as it was", grub(FRESH), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), warn(f"{GRUB}: File too large")], fails=EDIT_FAILED, changes=lambda before: {BACKUP: before[rel(GRUB)]}, prefix=size_limit(len(FRESH)))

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
scenario("no update-grub: grub-mkconfig, as v4", then(STALE, program("update-grub", installed=False)), MENU_ONLY + updating("grub-mkconfig"), calls=[GRUB_MKCONFIG], changes=rebuilt)
# v4's failure when there's nothing to rebuild the menu with.
NO_TOOL = ("no-grub-tool", "Neither update-grub nor grub-mkconfig found")

# A build without update-grub and without grub-mkconfig.
NO_GRUB_TOOL = then(program("update-grub", installed=False), program("grub-mkconfig", installed=False))
for plan, title in ((False, PREPARE), (True, PREPARE_DRY)):
    scenario("neither: v4's message", then(STALE, NO_GRUB_TOOL), [step(title), *MENU_ONLY[1:]], fails=NO_TOOL, plan=plan)
# What a failing update-grub prints.
GRUB_ERROR = "/usr/bin/grub-probe: error: failed to get canonical path of `/dev/root'."

# A fake update-grub that prints it on stderr and fails.
FAILING_UPDATE = f"echo {shlex.quote(GRUB_ERROR)} >&2; exit 1"
scenario("update-grub fails: its lines, then v4's message", then(STALE, program("update-grub", FAILING_UPDATE)), MENU_ONLY + [info("Updating the GRUB menu with update-grub"), info(GRUB_ERROR)], fails=UPDATE_FAILED, calls=[UPDATE_GRUB])

print("== system --prepare: v4's preflight")
scenario("not root", fresh, [], fails=NOT_ROOT, prefix=AS_USER)
scenario("kernel lockdown, as in v4", then(fresh, lambda system: system.set_lockdown("integrity")), [], fails=LOCKDOWN)

print("== system --restore: as prepare leaves the laptop, as v4 left it, and with v3's or v4's boot service")
# Restore's messages as prepare leaves the laptop.
RESTORED = [
    step(SETUP),
    step(BLOCKS),
    removed(BLOCK),
    removed(SOFTDEP),
    info(REMOVED_PARAMS),
    *updating(),
]

# Restore's messages as v4 left the laptop: no softdep file.
V4_RESTORED = [step(SETUP), step(BLOCKS), removed(BLOCK), info(REMOVED_PARAMS), *updating()]
restore("as prepare leaves it", as_prepare_leaves_it, RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("as v4 left it: nothing said of the softdep file, as for v4's boot service", as_v4_left_it, V4_RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("the softdep file a link: the link removed, never followed", then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")), RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("a folder in the softdep file's place: left, as for v4's boot service", folder_at(SOFTDEP), V4_RESTORED, calls=RESTORE_CALLS, changes=lambda before: {**restored()(before), SOFTDEP: before[rel(SOFTDEP)]})
restore("with v4's boot service", lambda system: system.set_boot_service(), [step(SETUP), removed(RULE), removed(UNIT), *RESTORED[1:]], calls=RESTORE_CALLS, changes=restored(service=True))
restore("the boot service's files links: the links removed, never followed", then(put("/etc/udev/rules.d/real.rules", fakesys.V4_RULE), link(RULE, "real.rules"), put("/etc/systemd/system/real.service", fakesys.V4_UNIT), link(UNIT, "real.service")), [step(SETUP), removed(RULE), removed(UNIT), *RESTORED[1:]], calls=RESTORE_CALLS, changes=restored(service=True))
restore("a dangling link and a folder in their place: left, as v4's [[ -f ]] is false", then(link(RULE, "nowhere"), folder_at(UNIT)), RESTORED, calls=RESTORE_CALLS, changes=restored())
restore("v4's copy in /usr/local/sbin: kept, and said", put(COPY, V4_COPY_TEXT, 0o755), [step(SETUP), info(KEPT), *RESTORED[1:]], calls=RESTORE_CALLS, changes=restored())
restore("nothing to remove: v4's lines, and the menu rebuilt all the same", fresh, [step(SETUP), step(BLOCKS), info(NO_BLOCK), info(NO_PARAMS), *updating()], calls=RESTORE_CALLS)

print("== system --plan restore: what --restore would change, and nothing changed")
# What restore's plan says of systemctl and udevadm.
RELOADS_PLANNED = [
    info("Would run systemctl daemon-reload"),
    info("Would run udevadm control --reload"),
]

# What restore's plan says the GRUB_CMDLINE_LINUX_DEFAULT line would read, without the parameters.
BARE = f"Line 6 would read: {BARE_LINE.rstrip()}"

# Restore's plan as prepare leaves the laptop.
RESTORE_PLAN = [
    step(SETUP_DRY),
    *RELOADS_PLANNED,
    step(BLOCKS_DRY),
    would_remove(BLOCK),
    would_remove(SOFTDEP),
    info(WOULD_REMOVE_PARAMS),
    info(BARE),
    info(WOULD_UPDATE),
]
restore("as prepare leaves it", as_prepare_leaves_it, RESTORE_PLAN, plan=True)
restore("as v4 left it", as_v4_left_it, [*RESTORE_PLAN[:5], *RESTORE_PLAN[6:]], plan=True)
restore("with v4's boot service and its copy", then(lambda system: system.set_boot_service(), put(COPY, V4_COPY_TEXT, 0o755)), [step(SETUP_DRY), would_remove(RULE), would_remove(UNIT), *RELOADS_PLANNED, info(WOULD_KEEP), *RESTORE_PLAN[3:]], plan=True)
restore("nothing to remove: the menu rebuilt all the same", fresh, [step(SETUP_DRY), *RELOADS_PLANNED, step(BLOCKS_DRY), info(NO_BLOCK), info(NO_PARAMS), info(WOULD_UPDATE)], plan=True)
# The GRUB file as prepare leaves it, and a second line with the parameters and odd bytes.
ODD = PREPARED + f"GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} a\x1b[31m b'\r\n"
restore("two lines with the parameters, one with odd bytes: each as v4's awk would leave it", grub(ODD), [*RESTORE_PLAN[:7], *would_read(ODD.encode()), info(WOULD_UPDATE)], plan=True)
restore("neither systemctl nor udevadm: nothing to run", then(program("systemctl", installed=False), program("udevadm", installed=False)), [step(SETUP_DRY), *RESTORE_PLAN[3:]], plan=True)
restore("no GRUB file: v4's message, after the files it would remove", put(GRUB, None), RESTORE_PLAN[:6], fails=NOT_FOUND, plan=True)
restore("no update-grub: grub-mkconfig", program("update-grub", installed=False), [*RESTORE_PLAN[:-1], info("Would update the GRUB menu with grub-mkconfig")], plan=True)
restore("neither update-grub nor grub-mkconfig: v4's message", NO_GRUB_TOOL, RESTORE_PLAN[:-1], fails=NO_TOOL, plan=True)
restore("not root: v4's preflight, as for --restore", as_prepare_leaves_it, [], fails=NOT_ROOT, prefix=AS_USER, plan=True)

print("== system --restore: the parameters, as v4's awk removes them")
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

print("== system --restore: what stops it, with v4's messages")
restore("no GRUB file: after the block file and the softdep file", put(GRUB, None), [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP)], fails=NOT_FOUND, calls=RELOADS, changes=lambda before: {BLOCK: None, SOFTDEP: None})
restore("the block file can't be removed", as_prepare_leaves_it, [step(SETUP), step(BLOCKS), warn(f"{BLOCK}: Device or resource busy")], fails=("file-remove-failed", f"Could not remove {BLOCK}"), calls=RELOADS, prefix=mounted_on_itself(BLOCK))
restore("the softdep file can't be removed", as_prepare_leaves_it, [step(SETUP), step(BLOCKS), removed(BLOCK), warn(f"{SOFTDEP}: Device or resource busy")], fails=("file-remove-failed", f"Could not remove {SOFTDEP}"), calls=RELOADS, changes=lambda before: {BLOCK: None}, prefix=mounted_on_itself(SOFTDEP))
restore("the boot service's rule can't be removed", lambda system: system.set_boot_service(), [step(SETUP), warn(f"{RULE}: Device or resource busy")], fails=("file-remove-failed", f"Could not remove {RULE}"), prefix=mounted_on_itself(RULE))
restore("the new GRUB file can't be written: the old one as it was", as_prepare_leaves_it, [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP), warn(f"{GRUB}: File too large")], fails=EDIT_FAILED, calls=RELOADS, changes=lambda before: {BLOCK: None, SOFTDEP: None}, prefix=size_limit(len(v4_edit("awk", PREPARED.encode())) - 1))
restore("update-grub fails", program("update-grub", FAILING_UPDATE), [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP), info(REMOVED_PARAMS), info("Updating the GRUB menu with update-grub"), info(GRUB_ERROR)], fails=UPDATE_FAILED, calls=RESTORE_CALLS, changes=lambda before: {BLOCK: None, SOFTDEP: None, GRUB: file_state(v4_edit("awk", PREPARED.encode()))})
restore("not root", as_prepare_leaves_it, [], fails=NOT_ROOT, prefix=AS_USER)
restore("kernel lockdown, as in v4", lambda system: system.set_lockdown("confidentiality"), [], fails=LOCKDOWN)

print("== system --restore: systemctl and udevadm, as v4 ran them")
restore("neither installed: as in v4, nothing", then(program("systemctl", installed=False), program("udevadm", installed=False)), RESTORED, calls=[UPDATE_GRUB], changes=restored())
restore("daemon-reload's stdout shows; its stderr and its failure don't, as in v4", program("systemctl", 'echo "a line on stdout"; echo "a line on stderr" >&2; exit 1'), [step(SETUP), info("a line on stdout"), *RESTORED[1:]], calls=RESTORE_CALLS, changes=restored())

print("== H7: the run lock, which system --prepare and --restore take after v4's preflight")
# The failure while another egpuctl holds the run lock: (result code, message).
BUSY = (
    "busy",
    "Another egpuctl link --lock, link --unlock, clock --lock, clock --unlock, system --prepare or system --restore is running. Try again once it has finished.",
)

# The locks taken, as another egpuctl would hold them, until the end of these scenarios.
held = []


def holding(system):
    """Takes the run lock of a fake system, as another egpuctl would hold it.

    The lock stays taken until the end of the run lock's scenarios. It is needed to show that
    prepare and restore wait for nobody, and that their plans take no lock. It is used as a
    build for those scenarios.

    Args:
        system: the FakeSystem whose run lock to take.
    """
    held.append(system.hold_run_lock())


scenario("while another egpuctl holds the lock: busy, before anything", then(fresh, holding), [], fails=BUSY)
scenario("while another egpuctl holds the lock: as ever, as it takes none", then(fresh, holding), FRESH_DRY, plan=True)
restore("while another egpuctl holds the lock: busy, before anything", holding, [], fails=BUSY)
restore("while another egpuctl holds the lock: as ever, as it takes none", holding, RESTORE_PLAN, plan=True)
for holder in held:
    holder.close()

# link --lock started while system --prepare rebuilds the menu, from the fake update-grub, while
# --prepare holds the lock.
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
    _, _, want_journal = expected(FRESH_DONE, True, None, None, PREPARE_DONE)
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
