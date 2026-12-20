#!/usr/bin/env python3
"""Lists the identifiers that have left the brief, CLAUDE.md and docs/, since a git revision.

It reads the brief at the revision and in the working tree, takes from the old text every span
of code, requirement ID, path, file name, number with a unit, hex value, file mode and date, and
prints each one the new text no longer holds, with the file and line it came from. It is needed
because the restructure of the docs (docs/restructure.md) moves and shortens much of their text,
and a fact lost on the way would go unseen: every identifier it prints must be on the step's
drop list, with its reason. It runs in every step of the restructure, before the step is shown
for review.

Usage: python3 -I tools/docs_moved.py [REVISION]

REVISION is the git revision to compare with, HEAD when left out: the brief before the step.
docs/restructure.md, the plan of the restructure, is left out on both sides. It prints one line
per identifier gone, FILE:LINE: IDENTIFIER, then a last line that sums up. Exits with 0 when
none is gone, 1 when some are, and 2 on wrong usage or a revision git can't read.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import re
import subprocess
import sys
from pathlib import Path

# The project folder, which holds CLAUDE.md and docs/, whatever folder the tool starts in.
ROOT = Path(__file__).resolve().parent.parent

# The plan of the restructure: it changes in every step and goes at the end, so it isn't part of
# the brief.
PLAN = "docs/restructure.md"

# A span of code, `like this`, whose text is an identifier as it stands.
CODE_SPAN = re.compile(r"`([^`]+)`")

# The kinds of identifier taken from the text outside the spans of code.
PATTERNS = [
    # A requirement ID, such as S7 or H1.
    re.compile(r"\b[SHRCT][1-9]\b"),
    # A path: names joined by slashes, such as /etc/modprobe.d or tests/expected/.
    re.compile(r"(?:~|\.\.?)?/?[\w.-]+(?:/[\w.-]+)+/?"),
    # A file's name, known by its extension, such as sysfs.c or egpuctl-block.conf.
    re.compile(r"\b[\w.-]+\.(?:md|c|h|py|sh|conf|json|cfg|txt|svg|desktop|notifyrc|csv|log)\b"),
    # A number with its unit, such as 8.4 s, 64 KiB, 16 GT/s or 100 columns.
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:(?:ms|s|KiB|KB|MiB|MB|GiB|GB|GT/s|MHz|W|columns|seconds|bytes)\b|%)"),
    # A PCIe generation, such as Gen 4.
    re.compile(r"\bGen \d\b"),
    # A hex value, such as 0x10de.
    re.compile(r"\b0x[0-9a-fA-F]+\b"),
    # A file mode, or another value of four octal digits, such as 0755.
    re.compile(r"\b0[0-7]{3}\b"),
    # A date, such as Nov 28.
    re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}\b"),
]

# The characters that make a word in a block of code an identifier: a path, an option, an address
# or a register's notation, such as 02:00.0 or CAP_EXP+30.w=0024:002f.
MARKS = "/.:=+-_"


def identifiers(text):
    """Yields each identifier of a text of the brief, with the number of its line.

    Takes from the text what a fact can't be told without: every span of code, and every match of
    PATTERNS outside them; in a block of code, also every word that holds one of MARKS. It is
    needed because the wording around these changes as the brief is shortened and rewrapped,
    while they stay as they are wherever the fact goes, so they can be looked for in the new text.
    It is used on every file of the brief at the revision.

    Args:
        text: the file's text.

    Yields:
        A tuple of the line's number, counted from 1, and the identifier.
    """
    fenced = False
    for number, line in enumerate(text.split("\n"), start=1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            for word in line.split():
                # Punctuation around a word in a comment isn't part of it.
                word = word.strip("(),;").rstrip(".:")
                if len(word) > 2 and any(mark in word for mark in MARKS):
                    yield number, word
        for span in CODE_SPAN.findall(line):
            yield number, span
        prose = CODE_SPAN.sub(" ", line)
        for pattern in PATTERNS:
            for match in pattern.finditer(prose):
                # A path or a file name can end a sentence, whose full stop isn't part of it.
                yield number, match.group().rstrip(".-")


def old_brief(revision):
    """Returns the files of the brief at a git revision, each with its text.

    Reads CLAUDE.md and every Markdown file under docs/ as git holds them at the revision, apart
    from PLAN. It is needed because the brief before a step is what the step's new text is
    compared with, and git holds it whatever the working tree now has. It is used once per run.

    Args:
        revision: the git revision, such as HEAD.

    Returns:
        A dict of each file's path, relative to ROOT, and its text, or None when git can't read
        the revision, after saying why on stderr.
    """
    listing = subprocess.run(["git", "ls-tree", "-r", "--name-only", revision, "--", "CLAUDE.md", "docs"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False)
    if listing.returncode != 0:
        print(f"docs_moved.py: {listing.stderr.strip()}", file=sys.stderr)
        return None
    brief = {}
    for path in listing.stdout.split():
        if path.endswith(".md") and path != PLAN:
            brief[path] = subprocess.run(["git", "show", f"{revision}:{path}"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return brief


def new_brief():
    """Returns the text of the brief in the working tree, all of its files as one text.

    Reads CLAUDE.md and every Markdown file under docs/ and its folders, apart from PLAN, whether
    git tracks it yet or not. It is needed because a step's new files are in the working tree
    until it is committed, and an identifier counts as kept wherever in the brief it now is. It
    is used once per run.

    Returns:
        The texts of the files, joined by line breaks.
    """
    paths = [ROOT / "CLAUDE.md", *sorted((ROOT / "docs").rglob("*.md"))]
    return "\n".join(path.read_text(encoding="utf-8") for path in paths if path.is_file() and path != ROOT / PLAN)


def main(arguments):
    """Prints the identifiers gone from the brief since the revision, and sums them up.

    Compares the brief at the revision with the brief in the working tree, and prints each
    identifier of the old one that the new one no longer holds, once, at the first file and line
    it was in. It is needed so that a step of the restructure shows every fact it may have lost,
    for the step's drop list. It runs when the tool is started.

    Args:
        arguments: the command line's arguments, the tool's name apart.

    Returns:
        The exit code: 0 when no identifier is gone, 1 when some are, 2 on wrong usage or a
        revision git can't read.
    """
    if len(arguments) > 1:
        print("usage: tools/docs_moved.py [REVISION]", file=sys.stderr)
        return 2
    revision = arguments[0] if arguments else "HEAD"
    old = old_brief(revision)
    if old is None:
        return 2
    new = new_brief()
    gone = []
    seen = set()
    for path, text in sorted(old.items()):
        for number, identifier in identifiers(text):
            if identifier in seen:
                continue
            seen.add(identifier)
            if identifier not in new:
                gone.append(f"{path}:{number}: {identifier}")
    for line in gone:
        print(line)
    if gone:
        print(f"{len(gone)} identifier(s) gone from the brief since {revision}")
    else:
        print(f"No identifier gone from the brief since {revision}")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
