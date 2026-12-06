#!/usr/bin/env python3
"""Checks egpuctl's C sources against the rules for comments and line wrapping.

The rules are in docs/build.md, under Code conventions and Documentation comments. This tool checks
that they are kept: that every file, function, type, constant, macro, field and enumerator has its
Doxygen comment, that every function's block has its parts, and that comments and code are laid
out as the rules say. clang checks the comments' Doxygen itself, in the analyze build. A finding
here is something a review would otherwise have to catch by eye.

It is needed because the rules cover hundreds of items across every source, and a rule kept only
by care is soon broken. It runs as one of the checks of ./tools/check.sh, so a step is done only
when they hold; it can also be run on its own, on the folders or files given.

Usage: tools/check_docs.py PATH...   (each PATH a folder of .c and .h files, or one such file)

Prints one line per finding, "FILE:LINE: warning: TEXT", then a last line that sums up. Exits
with 0 when there are no findings, 1 when there are, 2 on wrong usage.

Author: Claude Code (Anthropic). Reviewer: Yuriy Dzera.
"""

import re
import sys
from pathlib import Path

AUTHOR = "@author Claude Code (Anthropic)"
REVIEWER = "Yuriy Dzera"
COMMENT_COLUMNS = 100
BRIEF_LINES = 3

# Endings and beginnings of a line of code that show it was wrapped: an expression goes on.
WRAPPED_ENDINGS = ("&&", "||", "?", "=", "+", "|", "<<", ">>", "->")
WRAPPED_BEGINNINGS = ("&&", "||", "?", ":", "=", "|")


def mask(text):
    """Returns the text with comments and literals blanked, and the comments.

    Every character of a comment, a string literal or a character literal becomes a space, apart
    from line breaks, so positions and line numbers stay as they were and the code can be searched
    without being misled by what a comment or a text says. Each comment is returned as a tuple
    (start, end, text), with end just past it.
    """
    out = list(text)
    comments = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("//", i):
            end = text.find("\n", i)
            end = n if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
        elif text[i] in "\"'":
            quote = text[i]
            j = i + 1
            while j < n and text[j] != quote:
                j += 2 if text[j] == "\\" else 1
            for k in range(i + 1, min(j, n)):
                if out[k] != "\n":
                    out[k] = " "
            i = j + 1
            continue
        else:
            i += 1
            continue
        comments.append((i, end, text[i:end]))
        for k in range(i, end):
            if out[k] != "\n":
                out[k] = " "
        i = end
    return "".join(out), comments


def block_lines(comment):
    """Returns the lines of a /** */ block's text, without the delimiters and the leading " * "."""
    body = comment[3:-2] if comment.endswith("*/") else comment[3:]
    lines = []
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("*"):
            line = line[1:].strip()
        lines.append(line)
    return lines


def paragraphs(comment):
    """Returns a /** */ block's paragraphs, each a list of its lines.

    A @code or @verbatim block belongs whole to the paragraph it starts in, its blank lines too.
    """
    result = []
    current = []
    literal_end = None
    for line in block_lines(comment):
        if literal_end is not None:
            current.append(line)
            if line.startswith(literal_end):
                literal_end = None
        elif line:
            current.append(line)
            if line.startswith(("@code", "@verbatim")):
                literal_end = "@endcode" if line.startswith("@code") else "@endverbatim"
        elif current:
            result.append(current)
            current = []
    if current:
        result.append(current)
    return result


def parameter_names(parameters):
    """Returns the names of the parameters in a function's parameter list, "..." included."""
    parameters = parameters.strip()
    if parameters in ("", "void"):
        return []
    parts = []
    part = ""
    depth = 0
    for c in parameters:
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(part)
            part = ""
        else:
            part += c
    parts.append(part)
    names = []
    for part in parts:
        part = part.strip()
        if part == "...":
            names.append(part)
            continue
        pointer = re.search(r"\(\s*\*\s*(\w+)\s*\)", part)
        if pointer:
            names.append(pointer.group(1))
            continue
        name = re.search(r"(\w+)\s*$", re.sub(r"\[.*\]", "", part).strip())
        if name:
            names.append(name.group(1))
    return names


class SourceFile:
    """One C source or header, and the findings in it."""

    def __init__(self, path, public_names):
        """Reads the file at path; public_names holds the functions and variables the headers declare."""
        self.path = path
        self.text = path.read_text(encoding="utf-8", errors="replace")
        self.code, self.comments = mask(self.text)
        self.lines = self.text.split("\n")
        self.code_lines = self.code.split("\n")
        self.public_names = public_names
        self.findings = []
        self.groups = []

    def report(self, line, what):
        """Records a finding at a line, counted from 1."""
        self.findings.append((line, f"{self.path}:{line}: warning: {what}"))

    def line_of(self, position):
        """Returns the line, counted from 1, that holds a position in the text."""
        return self.text.count("\n", 0, position) + 1

    def check(self):
        """Runs every check on the file and returns its findings, in the order of their lines."""
        self.check_characters()
        self.check_file_block()
        self.check_comment_layout()
        self.check_blocks()
        self.check_groups()
        self.check_wrapped_code()
        self.check_initializers()
        self.check_items()
        return [text for _, text in sorted(self.findings, key=lambda finding: finding[0])]

    def check_characters(self):
        """Code, comments and texts are plain ASCII."""
        for number, line in enumerate(self.lines, 1):
            if any(ord(c) > 127 for c in line):
                self.report(number, "a character outside ASCII")

    def check_file_block(self):
        """The file starts with its block, which has every part the rules ask for."""
        if not self.comments or self.comments[0][0] != 0 or not self.comments[0][2].startswith("/**"):
            self.report(1, "the file doesn't start with a /** */ block")
            return
        block = self.comments[0][2]
        for needed in (f"@file {self.path.name}", "@brief", "@details", AUTHOR):
            if needed not in block:
                self.report(1, f"the file block has no '{needed}'")
        if not re.search(r"@par Reviewer\s*\n\s*\*\s*" + REVIEWER, block):
            self.report(1, f"the file block has no '@par Reviewer' with '{REVIEWER}' below it")

    def check_comment_layout(self):
        """A comment stands on lines of its own, and wraps at COMMENT_COLUMNS."""
        for start, end, _ in self.comments:
            first = self.line_of(start)
            last = self.line_of(end - 1)
            line_start = self.text.rfind("\n", 0, start) + 1
            if self.code[line_start:start].strip():
                self.report(first, "a comment at the end of a line of code")
            line_end = self.text.find("\n", end)
            line_end = len(self.text) if line_end < 0 else line_end
            if self.code[end:line_end].strip():
                self.report(last, "code after a comment on its line")
            for number in range(first, last + 1):
                if len(self.lines[number - 1]) > COMMENT_COLUMNS:
                    self.report(number, f"a comment line over {COMMENT_COLUMNS} columns")

    def check_blocks(self):
        """Each block with a @brief keeps the brief short and every paragraph under a tag."""
        for start, _, comment in self.comments:
            if not comment.startswith("/**") or "@brief" not in comment:
                continue
            line = self.line_of(start)
            for paragraph in paragraphs(comment):
                if not paragraph[0].startswith("@"):
                    self.report(line, f"a paragraph under no tag: '{paragraph[0][:40]}'")
                for i, text in enumerate(paragraph):
                    if text.startswith("@brief"):
                        length = 1
                        while i + length < len(paragraph) and not paragraph[i + length].startswith("@"):
                            length += 1
                        if length > BRIEF_LINES:
                            self.report(line, f"a @brief over {BRIEF_LINES} lines")

    def check_groups(self):
        """Each /** @{ */ follows a /** @name */ block and has its /** @} */."""
        opened = None
        for index, (start, end, comment) in enumerate(self.comments):
            if "@{" in comment:
                before = self.comments[index - 1] if index > 0 else None
                if before is None or "@name" not in before[2] or self.line_of(before[1]) + 1 != self.line_of(start):
                    self.report(self.line_of(start), "a /** @{ */ without a /** @name */ block right above it")
                if opened is not None:
                    self.report(self.line_of(start), "a group opened inside another")
                opened = end
            elif "@}" in comment:
                if opened is None:
                    self.report(self.line_of(start), "a /** @} */ with no group open")
                else:
                    self.groups.append((opened, start))
                    opened = None
        if opened is not None:
            self.report(self.line_of(opened), "a group that is never closed")

    def preprocessor_lines(self):
        """Returns the numbers of the lines that belong to preprocessor directives."""
        numbers = set()
        continued = False
        for number, line in enumerate(self.code_lines, 1):
            if continued or line.lstrip().startswith("#"):
                numbers.add(number)
                continued = line.rstrip().endswith("\\")
        return numbers

    def check_wrapped_code(self):
        """A line of code is never wrapped: no statement goes on to the next line midway."""
        directives = self.preprocessor_lines()
        depth = 0
        for number, line in enumerate(self.code_lines, 1):
            if number in directives:
                continue
            code = line.strip()
            if not code:
                continue
            depth_before = depth
            depth += line.count("(") - line.count(")")
            if depth > 0 and depth_before == 0:
                self.report(number, "a line of code wrapped inside parentheses")
            elif depth_before == 0 and code.endswith(WRAPPED_ENDINGS):
                if not (code.endswith("=") and self.check_text_after(number)):
                    self.report(number, "a line of code that goes on to the next one")
            if depth_before == 0 and code.startswith(WRAPPED_BEGINNINGS) and not code.startswith("::"):
                self.report(number, "a line of code that goes on from the one before")
            if re.fullmatch(r"\[\[.*\]\]", code):
                self.report(number, "an attribute on a line of its own")
        self.check_wrapped_braces(directives)
        self.check_wrapped_texts()

    def check_text_after(self, number):
        """Checks the text that starts after a line ending with '='; False if no text follows.

        A text over several lines starts on the line after its name, as a macro's does, with one
        output line per line: every line but the last ends with a string literal that ends in a
        line break. A text of one output line stays on the line of its name.
        """
        lines = []
        for line in self.lines[number:]:
            if not line.strip().startswith('"'):
                break
            lines.append(line.rstrip())
            if self.code_lines[number + len(lines) - 1].rstrip().endswith(";"):
                break
        if not lines:
            return False
        if len(lines) < 2:
            self.report(number, "a text of one output line wrapped: join it with its name")
        for offset, line in enumerate(lines[:-1], 1):
            if not re.search(r'\\n"$', line):
                self.report(number + offset, "a line of a text wrapped midway: one output line per line")
        return True

    def check_wrapped_texts(self):
        """A macro over several lines is a text with one output line per line.

        Its first line holds only "#define NAME", and every line after it but the last ends with a
        string literal that ends in a line break: a line that ends elsewhere was wrapped midway,
        and a text of one output line stays on the line of its #define.
        """
        number = 0
        while number < len(self.lines):
            first = number
            while number < len(self.lines) and self.code_lines[number].rstrip().endswith("\\"):
                number += 1
            if number > first:
                if not re.fullmatch(r"\s*#\s*define\s+\w+\s*\\", self.lines[first].rstrip()):
                    self.report(first + 1, "a macro over several lines whose first line holds more than its name")
                elif number - first < 2:
                    self.report(first + 1, "a text of one output line wrapped: join it with its #define")
                for middle in range(first + 1, number):
                    if not re.search(r'\\n"\s*\\$', self.lines[middle].rstrip()):
                        self.report(middle + 1, "a line of a text wrapped midway: one output line per line")
            number += 1

    def check_wrapped_braces(self, directives):
        """A brace with code after it on its line closes on that line too.

        A block, a type's body or a struct's initializer opens with a brace at the end of its line;
        a list of plain values that starts after its brace, such as a program's arguments, is one
        line of code, and one that goes on to the next line was wrapped.
        """
        opened = []
        for number, line in enumerate(self.code_lines, 1):
            if number in directives:
                continue
            for column, c in enumerate(line):
                if c == "{":
                    opened.append((number, line[column + 1:].strip() != ""))
                elif c == "}" and opened:
                    start, code_after = opened.pop()
                    if code_after and start != number:
                        self.report(start, "a line of code wrapped inside braces")

    def check_initializers(self):
        """A struct's initializer names its fields, one per line.

        A field's designator, such as ".name =", starts a line of its own, in an initializer, a
        compound literal or a row of a table alike: one that follows a brace or another field on
        its line shows a struct initialized on one line. A struct initialized by position can't be
        told from a list of plain values without its type, so that one is left to the review.
        """
        directives = self.preprocessor_lines()
        for number, line in enumerate(self.code_lines, 1):
            if number not in directives and re.search(r"[{,]\s*\.\w+\s*=", line):
                self.report(number, "a struct initialized on one line: one field per line")

    def in_group(self, position):
        """Whether a position lies inside a member group."""
        return any(start <= position < end for start, end in self.groups)

    def block_above(self, position):
        """Returns the /** */ block that ends on the line right above a position, or None."""
        line_start = self.text.rfind("\n", 0, position) + 1
        for _, end, comment in reversed(self.comments):
            if end > position:
                continue
            between = self.text[end:line_start]
            if between.strip() == "" and between.count("\n") <= 1 and comment.startswith("/**"):
                return comment
            return None
        return None

    def items(self):
        """Yields the file-scope items as (position, kind, text, body_start, body_end).

        kind is "directive" for a preprocessor directive, "declaration" for one that ends with a
        semicolon, "function" for a function definition, "type" for a struct, union or enum
        definition (with a variable of that type or without), and "initialized" for a variable
        with a braced initializer. body_start and body_end are the braces of a type's body.
        """
        code = self.code
        n = len(code)
        i = 0
        start = None
        while i < n:
            c = code[i]
            if start is None:
                if c.isspace():
                    i += 1
                    continue
                if c == "#":
                    end = i
                    while True:
                        end = code.find("\n", end)
                        end = n if end < 0 else end
                        if code[end - 1:end] != "\\" or end == n:
                            break
                        end += 1
                    yield i, "directive", code[i:end], None, None
                    i = end
                    continue
                start = i
            if c == ";":
                yield start, "declaration", code[start:i], None, None
                start = None
            elif c == "{":
                depth = 0
                j = i
                while j < n:
                    if code[j] == "{":
                        depth += 1
                    elif code[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                head = code[start:i]
                semicolon = code.find(";", j)
                semicolon = n if semicolon < 0 else semicolon
                if "=" in head:
                    yield start, "initialized", head, None, None
                    i = semicolon
                elif re.search(r"\b(struct|union|enum)\b", head) and ")" not in head:
                    yield start, "type", head + code[j + 1:semicolon], i, j
                    i = semicolon
                else:
                    yield start, "function", head, None, None
                    i = j
                start = None
            i += 1

    def check_items(self):
        """Every file-scope item has the comment the rules ask for."""
        for position, kind, text, body_start, body_end in self.items():
            flat = " ".join(text.split())
            if kind == "directive":
                name = re.match(r"#\s*define\s+(\w+)", flat)
                if name and not re.fullmatch(r"EGPUCTL_\w+_H", name.group(1)):
                    self.need_block(position, f"the macro {name.group(1)}")
            elif flat.startswith("static_assert"):
                continue
            elif kind == "function":
                self.check_function(position, flat, definition=True)
            elif kind == "declaration" and self.declares_function(flat):
                self.check_function(position, flat, definition=False)
            elif kind == "type":
                self.need_block(position, f"the type '{flat[:50]}'")
                self.check_members(body_start, body_end, re.search(r"\benum\b", flat) is not None)
            elif not self.defines_public_variable(flat):
                self.need_block(position, f"'{flat[:60]}'")

    def defines_public_variable(self, flat):
        """Whether an item defines a variable that a header declares extern, and documents."""
        name = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*(?:=|;|$)", flat)
        head = flat.split("=")[0]
        return name is not None and not re.search(r"\b(static|extern)\b", head) and name.group(1) in self.public_names

    @staticmethod
    def declares_function(flat):
        """Whether a file-scope declaration declares a function, not a variable or a type.

        A function's name is followed by its parameter list; a pointer to a function has a '*'
        right after the first parenthesis, and a variable's initializer an '=' before it.
        """
        flat = re.sub(r"\[\[.*?\]\]", "", flat).strip()
        if "(" not in flat or flat.startswith("typedef"):
            return False
        before, after = flat.split("(", 1)
        return "=" not in before and not after.lstrip().startswith("*")

    def need_block(self, position, what):
        """Returns the block above an item, and reports the item if it has none."""
        if self.in_group(position):
            return None
        block = self.block_above(position)
        if block is None:
            self.report(self.line_of(position), f"no /** */ block for {what}")
        return block

    def check_members(self, body_start, body_end, is_enum):
        """Every field or enumerator of a type's body has a /** */ comment above it."""
        separator = "," if is_enum else ";"
        depth = 0
        start = None
        for i in range(body_start + 1, body_end):
            c = self.code[i]
            if start is None and not c.isspace() and c != separator:
                start = i
            if c in "{(":
                depth += 1
            elif c in "})":
                depth -= 1
            elif c == separator and depth == 0 and start is not None:
                self.check_member(start)
                start = None
        if start is not None:
            self.check_member(start)

    def check_member(self, position):
        """Reports a field or enumerator without a /** */ comment above it."""
        if not self.in_group(position) and self.block_above(position) is None:
            line_end = self.code.find("\n", position)
            name = self.code[position:line_end if line_end >= 0 else len(self.code)].strip()
            self.report(self.line_of(position), f"no /** */ comment for the member '{name}'")

    def check_function(self, position, flat, definition):
        """A function has its block, with a @param for each parameter and its result.

        A public function's definition needs none: its block is in its header, where it is
        declared.
        """
        returns_nothing = "noreturn" in flat
        flat = re.sub(r"\[\[.*?\]\]", "", flat).strip()
        found = re.search(r"(\w+)\s*\((.*)\)\s*$", flat) or re.search(r"(\w+)\s*\((.*)\)", flat)
        if not found:
            self.report(self.line_of(position), f"a function that can't be read: '{flat[:60]}'")
            return
        name, parameters = found.group(1), found.group(2)
        head = flat[:found.start(1)].strip()
        if definition and not re.search(r"\bstatic\b", head) and name in self.public_names:
            return
        block = self.need_block(position, f"the function {name}()")
        if block is None:
            return
        line = self.line_of(position)
        for needed in ("@brief", "@details"):
            if needed not in block:
                self.report(line, f"{name}(): no {needed}")
        for parameter in parameter_names(parameters):
            if not re.search(r"@param(\[[a-z, ]+\])?\s+" + re.escape(parameter) + r"(?![\w.])", block):
                self.report(line, f"{name}(): no @param for {parameter}")
        if re.search(r"\bvoid$", head) and not head.endswith("*"):
            returns_nothing = True
        if not returns_nothing and "@return" not in block and "@retval" not in block:
            self.report(line, f"{name}(): no @return or @retval")


def public_names(folders):
    """Returns the names of the functions and extern variables the headers in the folders declare."""
    names = set()
    for folder in folders:
        for header in folder.glob("*.h"):
            code, _ = mask(header.read_text(encoding="utf-8", errors="replace"))
            names.update(re.findall(r"(\w+)\s*\(", code))
            names.update(re.findall(r"\bextern\b[^;(]*?(\w+)\s*(?:\[[^\]]*\])?\s*;", code))
    return names


def main(arguments):
    """Checks the files and folders given and prints the findings; returns the exit code."""
    if not arguments:
        print("usage: tools/check_docs.py PATH...", file=sys.stderr)
        return 2
    files = []
    for argument in arguments:
        path = Path(argument)
        if path.is_dir():
            files += sorted(path.glob("*.[ch]"))
        elif path.is_file():
            files.append(path)
        else:
            print(f"check_docs.py: {argument}: no such file or folder", file=sys.stderr)
            return 2
    public = public_names({f.parent for f in files})
    findings = []
    for path in files:
        findings += SourceFile(path, public).check()
    for finding in findings:
        print(finding)
    with_findings = len({f.split(":")[0] for f in findings})
    if findings:
        print(f"{len(findings)} finding(s) in {with_findings} of {len(files)} files")
    else:
        print(f"{len(files)} files, no findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
