"""check_blocks.py EGPUCTL V4: egpuctl prepare and undo on fake systems, as v4's cmd_prepare()
and cmd_uninstall() do them.

Each scenario builds a fake system and runs prepare on it, on the terminal and with --json, each
on a fresh one, or undo. It compares stdout, stderr, the journal, the programs called and every
file in the folders prepare and undo change (/etc/default, /etc/modprobe.d, /etc/systemd/system,
/etc/udev/rules.d, /usr/local/sbin and /boot, with their permissions) with what v4 does, apart
from the changes under Feature parity in docs/DESIGN.md. What the GRUB file must become comes
from v4's own sed and awk, taken from V4 and run on a scratch copy of the file; the block
file's text and the kernel parameters are compared with V4's too. Since step 17 prepare also
writes the softdep file, which undo removes; the fake systems here start as prepare leaves the
laptop now, with both files, unless a scenario says otherwise, as for this laptop as v4 left it.

The failures come from the system, as they would on the laptop: a folder in the way of a file,
a file bind-mounted onto itself, which can't be removed (EBUSY), and a file size limit
(RLIMIT_FSIZE, with SIGXFSZ ignored), past which a write fails (EFBIG). Then the run lock (H7):
prepare and undo stop with busy while another egpuctl holds it, before anything else, and a run
started while prepare goes on does too; prepare's dry run takes none. Last, R2: prepare
finishes when nobody reads what it prints.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testlib import SYNC, check_json_lines, fail, finish, ok, result, run  # noqa: E402
import fakesys  # noqa: E402
from fakesys import PARAMS, V4_BLOCK  # noqa: E402

egpuctl, v4 = sys.argv[1], sys.argv[2]

BLOCK = "/etc/modprobe.d/egpu-linklock.conf"
SOFTDEP = "/etc/modprobe.d/egpuctl-softdep.conf"
GRUB = "/etc/default/grub"
BACKUP = "/etc/default/grub.egpu-backup"
MENU = "/boot/grub/grub.cfg"
RULE = "/etc/udev/rules.d/99-egpu-linklock.rules"
UNIT = "/etc/systemd/system/egpu-linklock.service"
COPY = "/usr/local/sbin/egpu-linklock"

# The programs prepare and undo run
UPDATE_GRUB = ("update-grub", [])
GRUB_MKCONFIG = ("grub-mkconfig", ["-o", MENU])
RELOADS = [("systemctl", ["daemon-reload"]), ("udevadm", ["control", "--reload"])]
UNDO_CALLS = RELOADS + [UPDATE_GRUB]

# What they say: v4's words, and new ones where egpuctl does something v4 didn't
PREPARE = "Blocking automatic loading of the NVIDIA driver"
PREPARE_DRY = PREPARE + " (dry run)"
IN_PLACE = f"Block for apps / nvidia-modprobe: already in place ({BLOCK})"
SOFTDEP_IN_PLACE = f"Block for modules with a softdep: already in place ({SOFTDEP})"
PARAMS_IN_PLACE = f"Boot parameters: already in {GRUB}"
UP_TO_DATE = "GRUB menu already up to date"
CREATED = f"Created {BLOCK}"
SOFTDEP_CREATED = f"Created {SOFTDEP}"
SOFTDEP_WOULD_CREATE = f"Would create {SOFTDEP}"
ADDED = f"Added to the kernel command line: {PARAMS}"
BACKED_UP = f"Backup of the old file: {BACKUP}"
WOULD_CREATE = f"Would create {BLOCK}"
WOULD_ADD = f"Would add to the kernel command line: {PARAMS}"
WOULD_BACK_UP = f"Would back up the old file as {BACKUP}"
PREPARE_DONE = "Done. Reboot now."
PREPARE_CLOSING = ("== Done. Reboot now. After the reboot the eGPU stays unused until you run:\n"
                   "       sudo egpuctl run 4 none")
DRY_DONE = "Dry run: nothing was changed."
DRY_CLOSING = "== " + DRY_DONE
SETUP = "Removing the automatic setup"
BLOCKS = "Removing the driver-autoload blocks"
REMOVED_PARAMS = f"Removed from the kernel command line: {PARAMS}"
NO_BLOCK = f"{BLOCK} is not there; nothing to remove"
NO_PARAMS = f"The boot parameters are not in {GRUB}; nothing to remove"
KEPT = (f"Kept {COPY}, which egpu-linklock installed: delete it by hand once you no longer "
        "need it")
UNDO_DONE = "Done. Reboot to return to the normal setup."
UNDO_CLOSING = ("== Done. Reboot to return to the normal setup. Note: without the link lock, "
                "the NVIDIA\n   driver loads at boot as before, and rendering on the eGPU will "
                "reset the laptop again.")
NOT_FOUND = ("grub-file-missing", f"{GRUB} not found")
NO_CMDLINE = ("no-grub-cmdline", f"No GRUB_CMDLINE_LINUX_DEFAULT line in {GRUB}")
EDIT_FAILED = ("file-write-failed", f"Editing {GRUB} failed")
UPDATE_FAILED = ("grub-update-failed", "Updating GRUB failed")
NOT_ROOT = ("not-root", "Please run with sudo.")
LOCKDOWN = ("lockdown", "Kernel lockdown is on (usually because of Secure Boot), which blocks "
            "PCI register writes.")

# The GRUB file before and after v4's prepare, and its GRUB_CMDLINE_LINUX_DEFAULT line before
FRESH = fakesys.grub_file(params=False)
PREPARED = fakesys.grub_file()
BARE_LINE = "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash udev.log_priority=3'\n"

# Runs egpuctl as a user other than root, inside the test's namespace
AS_USER = ("/usr/bin/unshare", "--map-user=1000", "--map-group=1000")


def size_limit(size):
    """Runs egpuctl so that a file it writes can't grow past SIZE bytes: a write past that
    fails with EFBIG, as SIGXFSZ is ignored"""
    return ("/usr/bin/bash", "-c", 'trap "" XFSZ; exec /usr/bin/prlimit --fsize="$0" "$@"',
            str(size))


def mounted_on_itself(path):
    """Runs egpuctl with the file at PATH bind-mounted onto itself, so it can't be removed"""
    return ("/usr/bin/bash", "-c", 'mount --bind "$0" "$0" && exec "$@"', path)


# ---- v4 itself: its texts, and its sed and awk on the GRUB file

script = open(v4, encoding="utf-8").read()


def from_v4(pattern):
    match = re.search(pattern, script, re.M | re.S)
    return match.group(1) if match else ""


V4_MODCONF = from_v4(r'^MODCONF_TEXT="(.*?)(?<!\\)"$').replace('\\"', '"')
V4_PARAMS = from_v4(r'^PARAMS="([^"]*)"')
# The sed command of apply_blocks() as bash passes it: \" is ", \\ is \, $PARAMS its value
V4_SED = (from_v4(r'sed -i -E "(s/.*?)" "\$GRUB_FILE"').replace('\\"', '"')
          .replace("\\\\", "\\").replace("$PARAMS", PARAMS))
V4_AWK = from_v4(r"awk -v p=\"\$PARAMS\" '(.*?)' \"\$GRUB_FILE\"")


def v4_edit(tool, data):
    """What v4's sed (prepare) or awk (undo) makes of a GRUB file of DATA, bytes"""
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
        path = os.path.join(tmp, "grub")
        with open(path, "wb") as f:
            f.write(data)
        command = (["sed", "-E", V4_SED, path] if tool == "sed"
                   else ["awk", "-v", f"p={PARAMS}", V4_AWK, path])
        return subprocess.run(command, capture_output=True, check=True,
                              env={"LC_ALL": "C", "PATH": "/usr/bin"}).stdout


# ---- what egpuctl prints and logs, as output.c does it

def step(title):
    return ("step", title)


def info(text):
    return ("info", text)


def warn(text):
    return ("warn", text)


def removed(path):
    return info(f"Removed {path}")


def updating(program="update-grub"):
    """grub_update_menu(): what it says, then the fake's lines"""
    return [info(f"Updating the GRUB menu with {program}"), *map(info, fakesys.UPDATE_LINES)]


def line(event, **members):
    return json.dumps({"v": 1, "event": event, **members}, separators=(",", ":")) + "\n"


def expected(events, json_mode, fails, closing, done):
    """What egpuctl prints and logs for EVENTS, then its closing text and result, or the
    failure FAILS: (stdout, stderr, journal)"""
    out, err, journal = [], [], []
    for kind, text in events:
        if kind == "step":
            out.append(line("step", n=0, total=0, title=text) if json_mode else f"\n== {text}\n")
            journal.append(f"egpuctl user.notice == {text}")
        elif kind == "info":
            out.append(line("info", text=text) if json_mode else f"  {text}\n")
            journal.append(f"egpuctl user.notice {text}")
        else:
            (out if json_mode else err).append(line("warn", text=text) if json_mode
                                               else f"  [!] {text}\n")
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
    return path.lstrip("/")


def file_state(data, mode=0o644):
    return ("file", mode, data.encode() if isinstance(data, str) else data)


def show(state):
    if state is None:
        return "nothing"
    if state[0] == "file":
        return f"a file, {state[1]:o}, {state[2]!r:.300}"
    if state[0] == "link":
        return f"a link to {state[1]}"
    return f"{state[0]}, {state[1]:o}"


def differences(want, got):
    problems = []
    for path in sorted(set(want) | set(got)):
        if want.get(path) != got.get(path):
            problems.append(f"{path}: got  {show(got.get(path))}")
            problems.append(f"{path}: want {show(want.get(path))}")
    return problems


def scenario(name, build, events, fails=None, calls=(), changes=None, command="prepare",
             args=(), prefix=()):
    """Runs COMMAND with ARGS on a fake system that BUILD makes: prepare on the terminal and
    with --json, each on a fresh system, undo on the terminal. Expects EVENTS, then the closing
    text and the result, or the failure FAILS: (result code, message). The programs called are
    CALLS, then the journal's sync after a failure. CHANGES(before), with BEFORE the snapshot
    before the run, gives what changes: real path -> its state, or None for nothing there.
    PREFIX goes before egpuctl's own command."""
    if command == "undo":
        closing, done = UNDO_CLOSING, UNDO_DONE
    elif "--dry-run" in args:
        closing, done = DRY_CLOSING, DRY_DONE
    else:
        closing, done = PREPARE_CLOSING, PREPARE_DONE
    for json_mode in ((False, True) if command == "prepare" else (False,)):
        with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
            system = fakesys.FakeSystem(os.path.join(folder, "root"))
            system.set_softdep_file(fakesys.SOFTDEP)   # as prepare leaves it since step 17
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
            label = f"{command} {name}{', --json' if json_mode else ''}"
            rc, out, err, journal, got_calls = run(
                [*prefix, egpuctl, command, *args] + (["--json"] if json_mode else []),
                system.root)
            problems = []
            for what, got, want in (("exit", rc, 1 if fails else 0), ("stdout", out, want_out),
                                    ("stderr", err, want_err), ("journal", journal, want_journal),
                                    ("calls", got_calls, want_calls)):
                if got != want:
                    problems.append(f"{what}: got  {got!r:.600}")
                    problems.append(f"{what}: want {want!r:.600}")
            problems += differences(want_files, system.snapshot())
            if problems:
                fail(label, "\n".join(problems))
            else:
                ok(f"{label}: exit {rc}, output, journal, calls and files exact")


def undo(name, build, events, **kwargs):
    scenario(name, build, events, command="undo", **kwargs)


def grub_of(before):
    """The GRUB file's permissions and bytes in a snapshot"""
    _, mode, data = before[rel(GRUB)]
    return mode, data


def prepared(block=True, softdep=None, params=True, menu=True):
    """What prepare changes: the block file written (BLOCK), the softdep file written (SOFTDEP,
    by default as BLOCK), the parameters added after a backup (PARAMS) and the menu rebuilt
    (MENU)"""
    def changes(before):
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


def undone(block=True, params=True, service=False):
    """What undo changes: the boot service removed (SERVICE), the block file and the softdep
    file removed (BLOCK), the parameters removed (PARAMS), and the menu rebuilt"""
    def changes(before):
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
    pass


def as_v4_left_it(system):
    """Without the softdep file, which v4 never wrote"""
    system.set_softdep_file(None)


def grub(text, mode=0o644, block=True):
    """The GRUB file with TEXT and permissions MODE, the menu built from it; neither the block
    file nor the softdep file unless BLOCK"""
    def build(system):
        if not block:
            system.set_block_file(None)
            system.set_softdep_file(None)
        system.set_file(GRUB, text, mode)
        system.rebuild_menu()
    return build


fresh = grub(FRESH, block=False)   # before any prepare: no block, no parameters


def then(*builds):
    def build(system):
        for each in builds:
            each(system)
    return build


def put(path, data, mode=0o644):
    return lambda system: system.set_file(path, data, mode)


def link(path, target):
    return lambda system: system.set_link(path, target)


def folder_at(path):
    return lambda system: system.set_folder(path)


def program(name, script=None, installed=True):
    return lambda system: system.add_program(name, script, installed)


# ---- the scenarios

print("== v4's texts, from v4 itself: the block file, the kernel parameters, its sed and awk")
for what, good in (("its MODCONF_TEXT is the fake block file's, with printf's line break",
                    V4_MODCONF + "\n" == V4_BLOCK),
                   ("its PARAMS are the parameters egpuctl uses", V4_PARAMS == PARAMS),
                   ("its sed command and its awk program found",
                    V4_SED.startswith("s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\\1modprobe")
                    and "index($0, p \" \")" in V4_AWK)):
    if good:
        ok(what)
    else:
        fail(what)

print("== prepare: this laptop as prepare leaves it, as v4 left it, and a fresh one")
ALL_IN_PLACE = [info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE), info(UP_TO_DATE)]
NOTHING_TO_DO = [step(PREPARE), *ALL_IN_PLACE]
FRESH_DONE = [step(PREPARE), info(CREATED), info(SOFTDEP_CREATED), info(ADDED), info(BACKED_UP),
              *updating()]
FRESH_LINE = f"GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} quiet splash udev.log_priority=3'"
FRESH_DRY = [step(PREPARE_DRY), info(WOULD_CREATE), info(SOFTDEP_WOULD_CREATE), info(WOULD_ADD),
             info(f"Line 6 would read: {FRESH_LINE}"), info(WOULD_BACK_UP),
             info("Would update the GRUB menu with update-grub")]
scenario("as prepare leaves it: all in place", as_prepare_leaves_it, NOTHING_TO_DO)
scenario("as prepare leaves it, --dry-run", as_prepare_leaves_it,
         [step(PREPARE_DRY), *ALL_IN_PLACE], args=("--dry-run",))
scenario("as v4 left it: the softdep file added (since step 17)", as_v4_left_it,
         [step(PREPARE), info(IN_PLACE), info(SOFTDEP_CREATED), info(PARAMS_IN_PLACE),
          info(UP_TO_DATE)],
         changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("as v4 left it, --dry-run", as_v4_left_it,
         [step(PREPARE_DRY), info(IN_PLACE), info(SOFTDEP_WOULD_CREATE), info(PARAMS_IN_PLACE),
          info(UP_TO_DATE)], args=("--dry-run",))
scenario("a fresh laptop", fresh, FRESH_DONE, calls=[UPDATE_GRUB], changes=prepared())
scenario("a fresh laptop, --dry-run: what would change", fresh, FRESH_DRY, args=("--dry-run",))
for args in (["--json"], ["--dry-run", "--json"]):
    with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
        system = fakesys.FakeSystem(os.path.join(folder, "root"))
        fresh(system)
        check_json_lines(f"prepare {' '.join(args)}",
                         run([egpuctl, "prepare", *args], system.root)[1])

print("== prepare's backup keeps the times, as cp -a; prepare again changes nothing; undo then")
print("   gives back the GRUB file byte for byte")
TIMES = (1_000_000_000_000_000_500, 1_200_000_000_000_000_250)   # access, modification
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    with open(system.path(GRUB), "rb") as f:
        original = f.read()
    os.utime(system.path(GRUB), ns=TIMES)
    rc = run([egpuctl, "prepare"], system.root)[0]
    st = os.stat(system.path(BACKUP))
    if rc == 0 and (st.st_atime_ns, st.st_mtime_ns) == TIMES:
        ok("the backup has the old file's access and modification times")
    else:
        fail("the backup's times", f"exit {rc}, times {(st.st_atime_ns, st.st_mtime_ns)}")
    got = run([egpuctl, "prepare"], system.root)
    want = (0, *expected(NOTHING_TO_DO, False, None, PREPARE_CLOSING, PREPARE_DONE), [])
    if tuple(got) == want:
        ok("prepare again: everything in place, no program run")
    else:
        fail("prepare again", f"got  {got!r:.600}\nwant {want!r:.600}")
    rc = run([egpuctl, "undo"], system.root)[0]
    with open(system.path(GRUB), "rb") as f:
        back = f.read()
    if rc == 0 and back == original and not os.path.lexists(system.path(BLOCK)) \
            and not os.path.lexists(system.path(SOFTDEP)):
        ok("undo after prepare: the GRUB file as it was, the block file and the softdep file "
           "gone")
    else:
        fail("undo after prepare", f"exit {rc}, the GRUB file {back!r:.300}")

print("== prepare: the block file, as v4 compares it with its text")
REPLACED = [step(PREPARE), info(CREATED), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE),
            info(UP_TO_DATE)]
for name, data in (("with more line breaks at its end", V4_BLOCK + "\n\n"),
                   ("without its last line break", V4_BLOCK[:-1]),
                   ("with a NUL byte, which bash's $(<) dropped",
                    V4_BLOCK.replace("install nvidia /", "install nvidia\0 /").encode())):
    scenario(f"v4's text {name}: in place", put(BLOCK, data), NOTHING_TO_DO)
for name, data in (("a line changed", V4_BLOCK.replace("# Makes", "# makes")),
                   ("Windows line breaks", V4_BLOCK.replace("\n", "\r\n")),
                   ("its first line missing", V4_BLOCK.split("\n", 1)[1]),
                   ("nothing", "")):
    scenario(f"a block file with {name}: replaced", put(BLOCK, data), REPLACED,
             changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("no block file", put(BLOCK, None), REPLACED,
         changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a link to v4's text: in place, as v4's [[ -f ]] follows it",
         then(put("/etc/modprobe.d/real", V4_BLOCK), link(BLOCK, "real")), NOTHING_TO_DO)
scenario("a link to another text: the link replaced, never followed (S6)",
         then(put("/etc/modprobe.d/real", "# mine\n"), link(BLOCK, "real")), REPLACED,
         changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a dangling link: replaced", link(BLOCK, "nowhere"), REPLACED,
         changes=lambda before: {BLOCK: file_state(V4_BLOCK)})
scenario("a folder in its place: v4's message", folder_at(BLOCK),
         [step(PREPARE), warn(f"{BLOCK}: Is a directory")],
         fails=("file-write-failed", f"Could not write {BLOCK}"))

print("== prepare: the softdep file (since step 17), compared as the block file")
SOFTDEP_REPLACED = [step(PREPARE), info(IN_PLACE), info(SOFTDEP_CREATED), info(PARAMS_IN_PLACE),
                    info(UP_TO_DATE)]
for name, data in (("with more line breaks at its end", fakesys.SOFTDEP + "\n\n"),
                   ("without its last line break", fakesys.SOFTDEP[:-1])):
    scenario(f"its text {name}: in place", put(SOFTDEP, data), NOTHING_TO_DO)
for name, data in (("a line changed", fakesys.SOFTDEP.replace("pre:\n", "post:\n", 1)),
                   ("only its softdeps", "softdep nvidia pre:\nsoftdep nvidia_modeset pre:\n"
                                         "softdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n"),
                   ("v4's block file's text", V4_BLOCK)):
    scenario(f"a softdep file with {name}: replaced", put(SOFTDEP, data), SOFTDEP_REPLACED,
             changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a link to its text: in place, as modprobe follows it",
         then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")),
         NOTHING_TO_DO)
scenario("a link to another text: the link replaced, never followed (S6)",
         then(put("/etc/modprobe.d/real", "# mine\n"), link(SOFTDEP, "real")), SOFTDEP_REPLACED,
         changes=lambda before: {SOFTDEP: file_state(fakesys.SOFTDEP)})
scenario("a folder in its place: it can't be written", folder_at(SOFTDEP),
         [step(PREPARE), info(IN_PLACE), warn(f"{SOFTDEP}: Is a directory")],
         fails=("file-write-failed", f"Could not write {SOFTDEP}"))
scenario("it can't be written: the block file written, as it comes first",
         then(put(BLOCK, None), put(SOFTDEP, None)),
         [step(PREPARE), info(CREATED), warn(f"{SOFTDEP}: File too large")],
         fails=("file-write-failed", f"Could not write {SOFTDEP}"),
         changes=lambda before: {BLOCK: file_state(V4_BLOCK)},
         prefix=size_limit(len(V4_BLOCK)))

print("== prepare: the GRUB file, as v4's grep finds the parameters and its sed adds them")
scenario("no GRUB file: v4's message, before anything changes",
         then(put(BLOCK, None), put(GRUB, None)), [step(PREPARE)], fails=NOT_FOUND)
scenario("a folder in its place: the same", folder_at(GRUB), [step(PREPARE)], fails=NOT_FOUND)
for name, text in (("no GRUB_CMDLINE_LINUX_DEFAULT line", FRESH.replace(BARE_LINE, "")),
                   ("the line commented out", FRESH.replace(BARE_LINE, "#" + BARE_LINE)),
                   ("the line indented", FRESH.replace(BARE_LINE, "  " + BARE_LINE)),
                   ("its value without quotes", FRESH.replace(BARE_LINE, BARE_LINE.replace(
                       "'quiet splash udev.log_priority=3'", "quiet"))),
                   ("export in front", FRESH.replace(BARE_LINE, "export " + BARE_LINE))):
    scenario(f"{name}: v4's message", grub(text),
             [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE)], fails=NO_CMDLINE)
scenario("no such line and no block file: the block file comes first, as in v4",
         grub(FRESH.replace(BARE_LINE, ""), block=False),
         [step(PREPARE), info(CREATED), info(SOFTDEP_CREATED)], fails=NO_CMDLINE,
         changes=lambda before: {BLOCK: file_state(V4_BLOCK),
                                 SOFTDEP: file_state(fakesys.SOFTDEP)})
ADDED_ONLY = [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(ADDED),
              info(BACKED_UP), *updating()]
for name, text in (("double quotes", FRESH.replace(BARE_LINE, BARE_LINE.replace("'", '"'))),
                   ("two such lines", FRESH + 'GRUB_CMDLINE_LINUX_DEFAULT="nomodeset"\n'),
                   ("an empty value", FRESH.replace(BARE_LINE, "GRUB_CMDLINE_LINUX_DEFAULT=''\n")),
                   ("the line last, without a line break",
                    FRESH.replace(BARE_LINE, "") + BARE_LINE.rstrip("\n")),
                   ("Windows line breaks", FRESH.replace("\n", "\r\n")),
                   ("bytes beyond ASCII and control codes",
                    FRESH.encode() + "# Grüße \x1b[31m\0\n".encode())):
    scenario(f"{name}: as v4's sed", grub(text), ADDED_ONLY, calls=[UPDATE_GRUB],
             changes=prepared(block=False))
scenario("two lines with odd bytes, --dry-run: each as it would read, control codes as '?'",
         grub(FRESH + "GRUB_CMDLINE_LINUX_DEFAULT='a\x1b[31m b'\r\n"),
         [step(PREPARE_DRY), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(WOULD_ADD),
          info(f"Line 6 would read: {FRESH_LINE}"),
          info(f"Line 22 would read: GRUB_CMDLINE_LINUX_DEFAULT='{PARAMS} a?[31m b'?"),
          info(WOULD_BACK_UP), info("Would update the GRUB menu with update-grub")],
         args=("--dry-run",))
scenario("the parameters only in a comment: already in, as for v4's grep -F",
         grub(FRESH + f"# {PARAMS}\n"),
         [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE),
          *updating()],
         calls=[UPDATE_GRUB])
scenario("the parameters in GRUB_CMDLINE_LINUX: already in, and in the menu",
         grub(FRESH.replace('GRUB_CMDLINE_LINUX=""', f'GRUB_CMDLINE_LINUX="{PARAMS}"')),
         NOTHING_TO_DO)
scenario("a GRUB file only root reads: the new one and the backup keep its permissions",
         grub(FRESH, 0o600), ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a link to the GRUB file: read through it, then replaced by the new file, as sed -i",
         then(put("/etc/default/grub.real", FRESH, 0o640), link(GRUB, "grub.real"),
              lambda system: system.rebuild_menu()),
         ADDED_ONLY, calls=[UPDATE_GRUB],
         changes=lambda before: {
             BACKUP: file_state(FRESH, 0o640),
             GRUB: file_state(v4_edit("sed", FRESH.encode()), 0o640),
             MENU: file_state(fakesys.menu(v4_edit("sed", FRESH.encode())), 0o600)})
PADDING = "# " + "x" * 77 + "\n"


def padded(size):
    """FRESH, then comment lines and a last one without a line break: SIZE bytes in all"""
    pad = size - len(FRESH)
    return FRESH + PADDING * (pad // len(PADDING)) + "#" * (pad % len(PADDING))


scenario("64 KiB, the longest it reads whole", grub(padded(65536)), ADDED_ONLY,
         calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a byte longer: too long to edit (C2)", grub(padded(65537)), [step(PREPARE)],
         fails=("file-read-failed", f"Could not read {GRUB}: it is longer than 64 KiB"))
EVERY_LINE = "GRUB_CMDLINE_LINUX_DEFAULT=''\n" * (65536 // 30)
for args, title in (((), PREPARE), (("--dry-run",), PREPARE_DRY)):
    scenario(f"every line of 64 KiB such a line: the edit doesn't fit (C2) {' '.join(args)}",
             grub(EVERY_LINE), [step(title), info(IN_PLACE), info(SOFTDEP_IN_PLACE)],
             fails=EDIT_FAILED, args=args)

print("== prepare: the backup")
scenario("an older backup: replaced", then(grub(FRESH), put(BACKUP, "an older backup\n")),
         ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("the backup a link: replaced, never followed (S6)",
         then(grub(FRESH), put("/etc/default/mine", "mine\n"), link(BACKUP, "mine")),
         ADDED_ONLY, calls=[UPDATE_GRUB], changes=prepared(block=False))
scenario("a folder in the backup's place: v4's message, the GRUB file as it was",
         then(grub(FRESH), folder_at(BACKUP)),
         [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), warn(f"{BACKUP}: Is a directory")],
         fails=("backup-failed", f"Could not back up {GRUB}"))
scenario("the new GRUB file can't be written: v4's message, the old one as it was",
         grub(FRESH), [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE),
                       warn(f"{GRUB}: File too large")],
         fails=EDIT_FAILED, changes=lambda before: {BACKUP: before[rel(GRUB)]},
         prefix=size_limit(len(FRESH)))

print("== prepare: the GRUB menu, rebuilt only if it lacks the parameters")
STALE = put(MENU, fakesys.menu(FRESH), 0o600)   # a menu built before the parameters were added
MENU_ONLY = [step(PREPARE), info(IN_PLACE), info(SOFTDEP_IN_PLACE), info(PARAMS_IN_PLACE)]


def rebuilt(before):
    """The menu rebuilt from the GRUB file as v4 left it"""
    return {MENU: file_state(fakesys.menu(PREPARED), 0o600)}
scenario("no menu: built", put(MENU, None), MENU_ONLY + updating(), calls=[UPDATE_GRUB],
         changes=rebuilt)
scenario("a menu without the parameters: rebuilt", STALE, MENU_ONLY + updating(),
         calls=[UPDATE_GRUB], changes=rebuilt)
scenario("a link to a menu with them: up to date",
         then(put("/boot/grub/real.cfg", fakesys.menu(PREPARED), 0o600),
              link(MENU, "real.cfg")), NOTHING_TO_DO)
scenario("the parameters only past 64 KiB of it: up to date, however long it is",
         put(MENU, "#" * 100000 + f"\nlinux /boot/vmlinuz {PARAMS}\n", 0o600), NOTHING_TO_DO)
scenario("no update-grub: grub-mkconfig, as v4",
         then(STALE, program("update-grub", installed=False)),
         MENU_ONLY + updating("grub-mkconfig"), calls=[GRUB_MKCONFIG], changes=rebuilt)
for args, title in (((), PREPARE), (("--dry-run",), PREPARE_DRY)):
    scenario(f"neither: v4's message {' '.join(args)}",
             then(STALE, program("update-grub", installed=False),
                  program("grub-mkconfig", installed=False)),
             [step(title), *MENU_ONLY[1:]],
             fails=("no-grub-tool", "Neither update-grub nor grub-mkconfig found"), args=args)
GRUB_ERROR = "/usr/bin/grub-probe: error: failed to get canonical path of `/dev/root'."
FAILING_UPDATE = f"echo {shlex.quote(GRUB_ERROR)} >&2; exit 1"
scenario("update-grub fails: its lines, then v4's message",
         then(STALE, program("update-grub", FAILING_UPDATE)),
         MENU_ONLY + [info("Updating the GRUB menu with update-grub"), info(GRUB_ERROR)],
         fails=UPDATE_FAILED, calls=[UPDATE_GRUB])

print("== prepare: v4's preflight")
scenario("not root", fresh, [], fails=NOT_ROOT, prefix=AS_USER)
scenario("kernel lockdown, as in v4", then(fresh, lambda system: system.set_lockdown("integrity")),
         [], fails=LOCKDOWN)

print("== undo: as prepare leaves the laptop, as v4 left it, and with v3's or v4's boot service")
UNDO = [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP), info(REMOVED_PARAMS),
        *updating()]
V4_UNDO = [step(SETUP), step(BLOCKS), removed(BLOCK), info(REMOVED_PARAMS), *updating()]
undo("as prepare leaves it", as_prepare_leaves_it, UNDO, calls=UNDO_CALLS, changes=undone())
undo("as v4 left it: nothing said of the softdep file, as for v4's boot service", as_v4_left_it,
     V4_UNDO, calls=UNDO_CALLS, changes=undone())
undo("the softdep file a link: the link removed, never followed",
     then(put("/etc/modprobe.d/real", fakesys.SOFTDEP), link(SOFTDEP, "real")), UNDO,
     calls=UNDO_CALLS, changes=undone())
undo("a folder in the softdep file's place: left, as for v4's boot service", folder_at(SOFTDEP),
     V4_UNDO, calls=UNDO_CALLS,
     changes=lambda before: {**undone()(before), SOFTDEP: before[rel(SOFTDEP)]})
undo("with v4's boot service", lambda system: system.set_boot_service(),
     [step(SETUP), removed(RULE), removed(UNIT), *UNDO[1:]], calls=UNDO_CALLS,
     changes=undone(service=True))
undo("the boot service's files links: the links removed, never followed",
     then(put("/etc/udev/rules.d/real.rules", fakesys.V4_RULE), link(RULE, "real.rules"),
          put("/etc/systemd/system/real.service", fakesys.V4_UNIT), link(UNIT, "real.service")),
     [step(SETUP), removed(RULE), removed(UNIT), *UNDO[1:]], calls=UNDO_CALLS,
     changes=undone(service=True))
undo("a dangling link and a folder in their place: left, as v4's [[ -f ]] is false",
     then(link(RULE, "nowhere"), folder_at(UNIT)), UNDO, calls=UNDO_CALLS, changes=undone())
undo("v4's copy in /usr/local/sbin: kept, and said (settled in step 10)",
     put(COPY, "#!/usr/bin/env bash\n# egpu-linklock v4\n", 0o755),
     [step(SETUP), info(KEPT), *UNDO[1:]], calls=UNDO_CALLS, changes=undone())
undo("nothing to remove: v4's lines, and the menu rebuilt all the same", fresh,
     [step(SETUP), step(BLOCKS), info(NO_BLOCK), info(NO_PARAMS), *updating()],
     calls=UNDO_CALLS)

print("== undo: the parameters, as v4's awk removes them")
for name, text, mode in (
        ("at the end of the value",
         FRESH.replace("udev.log_priority=3'", f"udev.log_priority=3 {PARAMS}'"), 0o644),
        ("twice in it", PREPARED.replace(PARAMS, f"{PARAMS} {PARAMS}"), 0o644),
        ("in a comment too", PREPARED + f"# {PARAMS}\n", 0o644),
        ("in the last line, without a line break: awk adds one",
         FRESH.replace(BARE_LINE, "") + BARE_LINE.replace("'q", f"'{PARAMS} q").rstrip("\n"),
         0o644),
        ("with Windows line breaks", PREPARED.replace("\n", "\r\n"), 0o644),
        ("in double quotes", PREPARED.replace("'", '"'), 0o644),
        ("in a GRUB file only root reads: it keeps its permissions", PREPARED, 0o600)):
    undo(f"the parameters {name}", grub(text, mode), UNDO, calls=UNDO_CALLS, changes=undone())

print("== undo: what stops it, with v4's messages")
undo("no GRUB file: after the block file and the softdep file", put(GRUB, None),
     [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP)],
     fails=NOT_FOUND, calls=RELOADS, changes=lambda before: {BLOCK: None, SOFTDEP: None})
undo("the block file can't be removed", as_prepare_leaves_it,
     [step(SETUP), step(BLOCKS), warn(f"{BLOCK}: Device or resource busy")],
     fails=("file-remove-failed", f"Could not remove {BLOCK}"), calls=RELOADS,
     prefix=mounted_on_itself(BLOCK))
undo("the softdep file can't be removed", as_prepare_leaves_it,
     [step(SETUP), step(BLOCKS), removed(BLOCK), warn(f"{SOFTDEP}: Device or resource busy")],
     fails=("file-remove-failed", f"Could not remove {SOFTDEP}"), calls=RELOADS,
     changes=lambda before: {BLOCK: None}, prefix=mounted_on_itself(SOFTDEP))
undo("the boot service's rule can't be removed", lambda system: system.set_boot_service(),
     [step(SETUP), warn(f"{RULE}: Device or resource busy")],
     fails=("file-remove-failed", f"Could not remove {RULE}"), prefix=mounted_on_itself(RULE))
undo("the new GRUB file can't be written: the old one as it was", as_prepare_leaves_it,
     [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP), warn(f"{GRUB}: File too large")],
     fails=EDIT_FAILED, calls=RELOADS, changes=lambda before: {BLOCK: None, SOFTDEP: None},
     prefix=size_limit(len(v4_edit("awk", PREPARED.encode())) - 1))
undo("update-grub fails", program("update-grub", FAILING_UPDATE),
     [step(SETUP), step(BLOCKS), removed(BLOCK), removed(SOFTDEP), info(REMOVED_PARAMS),
      info("Updating the GRUB menu with update-grub"), info(GRUB_ERROR)],
     fails=UPDATE_FAILED, calls=UNDO_CALLS,
     changes=lambda before: {BLOCK: None, SOFTDEP: None,
                             GRUB: file_state(v4_edit("awk", PREPARED.encode()))})
undo("not root", as_prepare_leaves_it, [], fails=NOT_ROOT, prefix=AS_USER)
undo("kernel lockdown, as in v4", lambda system: system.set_lockdown("confidentiality"), [],
     fails=LOCKDOWN)

print("== undo: systemctl and udevadm, as v4 ran them")
undo("neither installed: as in v4, nothing",
     then(program("systemctl", installed=False), program("udevadm", installed=False)), UNDO,
     calls=[UPDATE_GRUB], changes=undone())
undo("daemon-reload's stdout shows; its stderr and its failure don't, as in v4",
     program("systemctl", 'echo "a line on stdout"; echo "a line on stderr" >&2; exit 1'),
     [step(SETUP), info("a line on stdout"), *UNDO[1:]], calls=UNDO_CALLS, changes=undone())

print("== H7: the run lock, which prepare and undo take after v4's preflight")
BUSY = ("busy", "Another egpuctl run, prepare or undo is running. Try again once it has finished.")
held = []   # the locks taken, as another egpuctl would hold them, until the end of these


def holding(system):
    """The system as it is, with its run lock held"""
    held.append(system.hold_run_lock())


scenario("while another egpuctl holds the lock: busy, before anything", then(fresh, holding),
         [], fails=BUSY)
scenario("--dry-run while another egpuctl holds the lock: as ever, as it takes none",
         then(fresh, holding), FRESH_DRY, args=("--dry-run",))
undo("while another egpuctl holds the lock: busy, before anything", holding, [], fails=BUSY)
for holder in held:
    holder.close()

# A run started while prepare rebuilds the menu, from the fake update-grub, while prepare holds
# the lock
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    system.add_program("update-grub", fakesys.GRUB_REBUILD
                       + f'{shlex.quote(egpuctl)} run 4 none --json > "$call/run" 2>&1\n'
                       + 'echo "exit $?" >> "$call/run"\n')
    rc = run([egpuctl, "prepare"], system.root)[0]
    with open(os.path.join(system.root, "calls", "0", "run"), "rb") as f:
        inner = f.read()
if (rc, inner) == (0, result(False, *BUSY) + b"exit 1\n"):
    ok("a run started while prepare goes on: busy; prepare goes on")
else:
    fail("a run during prepare", f"prepare's exit {rc}, the run printed {inner!r}")

print("== R2: nobody reads stdout; prepare still finishes, logs everything and exits with 0")
with tempfile.TemporaryDirectory(prefix="egpuctl-") as folder:
    system = fakesys.FakeSystem(os.path.join(folder, "root"))
    fresh(system)
    _, _, want_journal = expected(FRESH_DONE, True, None, None, PREPARE_DONE)
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        rc, _, err, journal, calls = run([egpuctl, "prepare", "--json"], system.root,
                                         stdout=write_end)
    finally:
        os.close(write_end)
    if (rc, err, journal, calls) == (0, b"", want_journal, [UPDATE_GRUB]) \
            and os.path.exists(system.path(BLOCK)):
        ok("prepare --json into a closed pipe: exit 0, the whole journal, the files written")
    else:
        fail("prepare --json into a closed pipe",
             f"exit {rc}, stderr {err!r:.200}, journal {journal}, calls {calls}")

finish()
