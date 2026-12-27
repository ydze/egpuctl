"""Checks the egpuctl package as pacman will install it: its files, their modes and its metadata.

It reads the package file tools/package.sh made, and runs the program in it: its version, and
the hardening test on it. It is needed because the package is what runs as root on the user's
machine: makepkg's build, strip and packing must leave every file root's and every protection in
place (S1), and the package must hold nothing more than the program and its documents. It runs
from tools/package.sh, after makepkg has made the package.

S1: every file and folder in it is root's, and nothing is writable by anyone else, setuid or
setgid: /usr/bin/egpuctl and the folders 0755, the documents 0644. It holds exactly the program,
README.md in /usr/share/doc/egpuctl and the license in /usr/share/licenses/egpuctl, beside
makepkg's own .BUILDINFO, .MTREE and .PKGINFO: no test and none of the design files in docs/.

What pacman learns from it (.PKGINFO): its name, version, architecture, license and
dependencies; no file to keep as a configuration file (backup), as it has none, and no install
script (.INSTALL), so installing it runs nothing.

The version: the program in it gives its own, such as 1.0.0-dev, and the package's version is
that without the dash, then how many commits there are and the last one's hash, as the PKGBUILD's
pkgver() makes it: 1.0.0dev.r21.g1a2b3c4.

S1, S2, S4, S5 and S7 again: the hardening test runs on the program in the package, which makepkg
has stripped; the PKGBUILD's check() ran it on the same build before the strip.

Usage: check_package.py PACKAGE COMPILE_COMMANDS

PACKAGE is the package file, and COMPILE_COMMANDS the compile_commands.json of the build it was
made from. It prints one line per check, then a last line that sums up. Exits with 0 when every
check passed, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile

# The folder this file is in, tests/.
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# testlib is in tests/, which the line above puts on the path.
from testlib import fail, finish, ok, run

# The package file, and the compile_commands.json of its build, as tools/package.sh gives them.
package, compile_commands = (os.path.abspath(path) for path in sys.argv[1:3])
# testlib.run() and the hardening test make their scratch folders here.
os.chdir(os.path.dirname(package))

# The kinds of entry the package holds, as CONTENTS names them.
FOLDER, FILE = "folder", "file"

# What the package must hold besides makepkg's own files: each path, its kind and its mode.
CONTENTS = {
    "usr": (FOLDER, 0o755),
    "usr/bin": (FOLDER, 0o755),
    "usr/bin/egpuctl": (FILE, 0o755),
    "usr/share": (FOLDER, 0o755),
    "usr/share/doc": (FOLDER, 0o755),
    "usr/share/doc/egpuctl": (FOLDER, 0o755),
    "usr/share/doc/egpuctl/README.md": (FILE, 0o644),
    "usr/share/licenses": (FOLDER, 0o755),
    "usr/share/licenses/egpuctl": (FOLDER, 0o755),
    "usr/share/licenses/egpuctl/LICENSE": (FILE, 0o644),
}

# makepkg's own files in the package, which pacman reads and doesn't install.
METADATA = {".BUILDINFO", ".MTREE", ".PKGINFO"}

# The dependencies, as the PKGBUILD lists them; written out here too, so that a change made in one
# place alone fails the check.
DEPENDS = ["glibc", "pciutils", "coreutils", "kmod", "systemd", "nvidia-utils", "grub"]

# The optional dependencies, as the PKGBUILD lists them, with what each is for.
OPTDEPENDS = ["update-grub: system --prepare and --restore rebuild the GRUB menu with it, else grub-mkconfig"]

# The package's version, as pkgver() makes it, and its release: the program's version without its
# dash, how many commits there are, the last one's hash, then the release.
PKGVER = re.compile(r"(\d+\.\d+\.\d+)([a-z0-9]*)\.r(\d+)\.g([0-9a-f]{7,})-([1-9]\d*)")

with tarfile.open(package, "r:zst") as archive:
    # Every entry of the package, by its path.
    members = {member.name.rstrip("/"): member for member in archive.getmembers()}
    pkginfo = program = None
    if ".PKGINFO" in members and members[".PKGINFO"].isfile():
        pkginfo = archive.extractfile(members[".PKGINFO"]).read().decode("utf-8")
    if "usr/bin/egpuctl" in members and members["usr/bin/egpuctl"].isfile():
        program = archive.extractfile(members["usr/bin/egpuctl"]).read()


# ---- S1: what the package holds, whose it is, and its modes

# The paths the package holds.
names = set(members)

# The paths it must hold.
want = set(CONTENTS) | METADATA
if names == want:
    ok(f"exactly the program, its documents and its license, {len(CONTENTS)} entries, and makepkg's .BUILDINFO, .MTREE and .PKGINFO; no .INSTALL")
else:
    detail = (
        f"not in it: {sorted(want - names)}\n"
        f"in it, unexpected: {sorted(names - want)}"
    )
    fail("what the package holds", detail)

# The entries that aren't root:root.
not_root = sorted(name for name, member in members.items() if member.uid != 0 or member.gid != 0 or member.uname not in ("", "root") or member.gname not in ("", "root"))
if not not_root:
    ok(f"all {len(members)} entries are root's, root:root (S1)")
else:
    fail("all entries root's (S1)", f"not root:root: {not_root}")

# What is wrong with the entries' modes and kinds, one line each.
problems = []
for name, member in sorted(members.items()):
    mode = stat.S_IMODE(member.mode)
    if mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX | stat.S_IWGRP | stat.S_IWOTH):
        problems.append(f"{name}: mode {mode:04o}, setuid, setgid, sticky or writable by others")
    if name in CONTENTS:
        kind, want_mode = CONTENTS[name]
        got_kind = FOLDER if member.isdir() else FILE if member.isfile() else member.type
        if (got_kind, mode) != (kind, want_mode):
            problems.append(f"{name}: a {got_kind}, mode {mode:04o}; want a {kind}, mode {want_mode:04o}")
if not problems:
    ok("/usr/bin/egpuctl 0755 and writable only by root, the documents 0644, the folders 0755; nothing setuid, setgid or writable by others (S1)")
else:
    fail("modes (S1)", "\n".join(problems))


# ---- What pacman learns from .PKGINFO

# What .PKGINFO says: each key's values, in order.
info = {}
for line in (pkginfo or "").splitlines():
    if line and not line.startswith("#"):
        key, _, value = line.partition(" = ")
        info.setdefault(key, []).append(value)

for key, want_values in (
    ("pkgname", ["egpuctl"]),
    ("arch", ["x86_64"]),
    ("license", ["MIT"]),
    ("depend", DEPENDS),
    ("optdepend", OPTDEPENDS),
    ("backup", []),
):
    got = info.get(key, [])
    if got == want_values:
        ok(f".PKGINFO {key}: {', '.join(got) if got else 'none'}")
    else:
        fail(f".PKGINFO {key}", f"got  {got}\nwant {want_values}")

# The package's version and release, as .PKGINFO gives them: a list, which must hold one.
pkgver = info.get("pkgver", [""])

# The version's parts, as PKGVER matches them, or None if it doesn't.
version = PKGVER.fullmatch(pkgver[0]) if len(pkgver) == 1 else None
if version:
    ok(f".PKGINFO pkgver: {pkgver[0]}, the program's version, the number of commits, the last one's hash and the package's release")
else:
    fail(".PKGINFO pkgver", f"got {pkgver}, want one such as 1.0.0dev.r21.g1a2b3c4-1")


# ---- The program in the package: its own version, and the hardening test

with tempfile.TemporaryDirectory(prefix="egpuctl-") as tmp:
    egpuctl = os.path.join(tmp, "egpuctl")
    if program is not None:
        with open(egpuctl, "wb") as f:
            f.write(program)
        os.chmod(egpuctl, 0o755)

    if program is None:
        fail("the program's version", "the package has no usr/bin/egpuctl")
    else:
        rc, out, err, journal, calls = run([egpuctl, "version", "--json"])
        result = json.loads(out) if rc == 0 and out.count(b"\n") == 1 else {}
        got = result.get("version")
        want_version = None
        if version:
            base, suffix = version.group(1), version.group(2)
            want_version = base + (f"-{suffix}" if suffix else "")
        if got is not None and got == want_version and not err and not journal and not calls:
            ok(f"the program gives its version as {got} (interface {result.get('interface')}), which the package's version starts with, without the dash")
        else:
            fail("the program's version", f"egpuctl version --json: exit {rc}, stdout {out!r}, stderr {err!r}, journal {journal}, calls {calls}\nwant version {want_version}")

    if program is None:
        fail("the hardening test on the program in the package", "no usr/bin/egpuctl")
    else:
        hardening = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "check_hardening.py"), egpuctl, compile_commands], capture_output=True, text=True, check=False)
        checks = sum(line.startswith("  ok ") for line in hardening.stdout.splitlines())
        if hardening.returncode == 0:
            ok(f"the hardening test on the program in the package, stripped: {checks} checks (S1, S2, S4, S5, S7)")
        else:
            fail("the hardening test on the program in the package", hardening.stdout + hardening.stderr)

finish()
