#!/usr/bin/env python3
"""Checks CLAUDE.md and docs/ against the rules of docs/conventions/docs.md a program can check.

It checks that every file under docs/ is in the map, docs/index.md, and that every file the map
lists exists; that no file but the map is larger than 8 KB; that no text says "since step N" or
"until step N"; that every path into the repository a file cites exists; and that no sentence is
in two places. It is needed because these rules keep the brief cheap to read, current and free
of duplicates, and they slip easily when text moves between files. It runs as part of
./tools/check.sh, so a step can't be called done while the brief breaks one of them.

The old files, which the restructure (docs/restructure.md) moves into small ones, are in OLD:
they are checked only for the map and for the paths they cite, and a step that deletes one takes
it out of OLD. The restructure's plan, PLAN, names files still to come, so its paths aren't
checked.

Usage: python3 -I tools/check_brief.py

Prints one line per finding, FILE:LINE: TEXT, then a last line that sums up. Exits with 0 when
there is no finding, 1 otherwise.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import re
import sys
from pathlib import Path

# The project folder, which holds CLAUDE.md and docs/, whatever folder the tool starts in.
ROOT = Path(__file__).resolve().parent.parent

# The map of the brief, which lists every other file under docs/, a row each: it grows with them, so
# it has no size limit, and stays one file.
MAP = "docs/index.md"

# The plan of the restructure, whose paths name files still to come.
PLAN = "docs/restructure.md"

# The old files, exempt from the size, history and sentence rules until the restructure moves them.
OLD = {
    "docs/build.md",
    "docs/commands.md",
    "docs/decisions.md",
    "docs/helper.md",
    "docs/interface.md",
    "docs/laptop.md",
    "docs/requirements.md",
    "docs/restructure.md",
    "docs/testing.md",
    "docs/tray.md",
}

# The largest a file of the brief may be, in bytes: above it the file is split.
MAX_SIZE = 8192

# A file the map lists, in the first column of one of its table's rows.
MAP_ROW = re.compile(r"^\| `(docs/[^`]+)` \|")

# Words that date a text by a development step, which is history and belongs in git.
HISTORY = re.compile(r"\b(?:since|until) step \d+", re.IGNORECASE)

# A path into the repository, under one of its top folders, not part of a longer path or of a git
# revision such as step-20:docs/DESIGN.md.
REPO_PATH = re.compile(r"(?<![\w/.:~-])(?:docs|egpuctl|tests|tools|packaging)/[\w./*-]*")

# A list item's marker, which isn't part of the sentence after it.
LIST_MARKER = re.compile(r"^(?:[-*]|\d+\.)\s+")

# The shortest line the sentence rule compares: shorter ones, such as headings' words, repeat
# without repeating a fact.
MIN_SENTENCE = 40


def brief_files():
    """Returns the files of the brief, each as its path relative to ROOT.

    Lists CLAUDE.md and every Markdown file under docs/ and its folders. It is needed because
    every rule is checked on these files, and the map rule on those under docs/. It is used once
    per run.

    Returns:
        The paths, sorted, as strings such as docs/index.md.
    """
    paths = [ROOT / "CLAUDE.md", *sorted((ROOT / "docs").rglob("*.md"))]
    return [path.relative_to(ROOT).as_posix() for path in paths if path.is_file()]


def check_map(files):
    """Returns the findings on the map: files it misses, files it lists that don't exist.

    Compares the paths in the first column of the map's table with the files under docs/, the
    map itself apart. It is needed because a session finds a file through the map alone, so a
    file the map misses is never read, and a file it lists that is gone sends a session to
    nothing. It is used once per run.

    Args:
        files: the brief's files, as brief_files() gives them.

    Returns:
        The findings, each as FILE:LINE: TEXT.
    """
    findings = []
    listed = {}
    for number, line in enumerate((ROOT / MAP).read_text(encoding="utf-8").split("\n"), start=1):
        row = MAP_ROW.match(line)
        if row:
            listed[row.group(1)] = number
    for path in files:
        if path.startswith("docs/") and path != MAP and path not in listed:
            findings.append(f"{path}:1: not in {MAP}")
    for path, number in listed.items():
        if path not in files:
            findings.append(f"{MAP}:{number}: lists {path}, which doesn't exist")
    for path in sorted(OLD):
        if path not in files:
            findings.append(f"tools/check_brief.py:1: OLD lists {path}, which doesn't exist")
    return findings


def check_file(path, text):
    """Returns the findings on one file: its size, the history in it, the paths it cites.

    Checks the file's size, unless it is in OLD or is the map, its history words, unless it is in
    OLD, and every path into the repository it cites, unless it is PLAN. It is needed so that
    each file stays small enough to read whole, says only what is true now, and sends no reader
    to a file that has moved or gone. It is used on every file of the brief.

    Args:
        path: the file's path, relative to ROOT.
        text: the file's text.

    Returns:
        The findings, each as FILE:LINE: TEXT.
    """
    findings = []
    size = len(text.encode("utf-8"))
    if path not in OLD and path != MAP and size > MAX_SIZE:
        findings.append(f"{path}:1: {size} bytes, more than {MAX_SIZE}: split it")
    for number, line in enumerate(text.split("\n"), start=1):
        if path not in OLD:
            for words in HISTORY.findall(line):
                findings.append(f"{path}:{number}: history: '{words}'")
        for match in REPO_PATH.finditer(line):
            # A path ends where its sentence or its folder's slash does, and a pattern with a
            # star names files by a rule, not a file.
            cited = match.group().rstrip(".-/")
            if path != PLAN and "*" not in cited and not (ROOT / cited).exists():
                findings.append(f"{path}:{number}: cites {cited}, which doesn't exist")
    return findings


def check_sentences(texts):
    """Returns the findings on sentences that are in two places, outside the old files.

    Compares every line of the files outside OLD, as one sentence per line makes each line a
    sentence or a table's row, once its list marker is taken off; lines shorter than
    MIN_SENTENCE are left out. It is needed because each fact is in one place, so that a change
    to it can't leave a stale copy behind. It is used once per run.

    Args:
        texts: a dict of each file's path, relative to ROOT, and its text.

    Returns:
        The findings, each as FILE:LINE: TEXT, at every place after the first.
    """
    findings = []
    first = {}
    for path, text in texts.items():
        if path in OLD:
            continue
        for number, line in enumerate(text.split("\n"), start=1):
            sentence = LIST_MARKER.sub("", line.strip())
            if len(sentence) < MIN_SENTENCE or sentence.startswith("#") or sentence.startswith("| ---"):
                continue
            if sentence in first:
                findings.append(f"{path}:{number}: the same as {first[sentence]}")
            else:
                first[sentence] = f"{path}:{number}"
    return findings


def main():
    """Prints every finding on the brief, and sums them up.

    Runs every check on the brief's files and prints the findings, then how many there are, or
    that there are none. It is needed so that ./tools/check.sh gets one result for the brief. It
    runs when the tool is started.

    Returns:
        The exit code: 0 with no findings, 1 with findings.
    """
    files = brief_files()
    texts = {path: (ROOT / path).read_text(encoding="utf-8") for path in files}
    findings = check_map(files)
    for path, text in texts.items():
        findings += check_file(path, text)
    findings += check_sentences(texts)
    for finding in findings:
        print(finding)
    if findings:
        print(f"{len(findings)} finding(s) in {len(files)} files")
    else:
        print(f"{len(files)} files, no findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
