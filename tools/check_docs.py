#!/usr/bin/env python3
"""Checks egpuctl's sources against the rules for comments and the layout of lines.

It reads C sources and headers, Python scripts and bash scripts, and reports every place that
breaks the rules of docs/conventions.md: a file, function, class, type, constant, macro, field,
enumerator or setting without its comment, a comment without the parts the rules ask for, a comment
at the end of a line of code or over 100 columns, a character outside ASCII, a name of the script
egpuctl replaced, and a line of code wrapped. It is needed because the rules cover hundreds of
items across every source, and a rule kept only by care is soon broken: a finding here is one a
review would otherwise have to catch by eye. It runs as the first of the checks of
./tools/check.sh, so a step is done only when the rules hold; it can also be run on its own, on the
folders or files given.

What the rules ask of each language is in conventions.md: Doxygen blocks in C, Google-style
docstrings in Python, a comment above each function in bash. This tool checks that each comment
is there and has its parts; clang checks the Doxygen in the analyze build (-Wdocumentation), and
review checks what the comments say.

Usage: tools/check_docs.py PATH...

Each PATH is a folder, whose files are checked but not its subfolders, or a file: C (.c, .h),
Python (.py) or bash (.sh, and a PKGBUILD). It prints one line per finding, as
"FILE:LINE: warning: TEXT", then a last line that sums up. Exits with 0 when there are no
findings, 1 when there are, 2 on wrong usage.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""

import ast
import io
import keyword
import re
import sys
import tokenize
from pathlib import Path

# The author every file names: after "@author" in a C file's block, after "Author:" in a script's
# first comment.
AUTHOR = "Claude Code (Anthropic)"

# The reviewer every file names: below "@par Reviewer" in a C file's block, after "Reviewer:" in a
# script's first comment.
REVIEWER = "Yuriy Dzera"

# The width comments wrap at. A line of code has no limit, as it is never wrapped.
COMMENT_COLUMNS = 100

# The most lines a C block's @brief may take.
BRIEF_LINES = 3

# Endings of a line of C that show it was wrapped: the expression goes on to the next line.
C_WRAPPED_ENDINGS = ("&&", "||", "?", "=", "+", "|", "<<", ">>", "->")

# Beginnings of a line of C that show it was wrapped: it goes on from the line before.
C_WRAPPED_BEGINNINGS = ("&&", "||", "?", ":", "=", "|")

# The sections a docstring or a comment has after its paragraph, each starting with its name and
# a colon: Google style's, bash's Usage, and a file's Author and Reviewer.
SECTIONS = ("Args", "Attributes", "Returns", "Yields", "Raises", "Usage", "Author", "Reviewer")

# Python's tokens that aren't code: line breaks, comments and indentation.
PYTHON_NOT_CODE = (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING)

# Python's tokens that end a string literal: a plain one, and since Python 3.12 an f-string, whose
# parts are tokens of their own.
PYTHON_STRING_ENDS = (tokenize.STRING, tokenize.FSTRING_END)

# The operators that join two commands in bash: a line that ends or begins with one was wrapped.
BASH_OPERATORS = ("&&", "||", "|")

# The characters after which a '#' in bash code starts a comment, as it then starts a word.
BASH_WORD_BREAKS = " \t\n;&|()"

# The version of the script egpuctl replaced, as a word or a part of a name, in either case. Its
# digit is in brackets so that this file doesn't name it too.
OLD_VERSION = re.compile(r"(?<![a-z0-9])v[4](?![0-9])", re.IGNORECASE)

# The name of the script egpuctl replaced, apart from the block file's name, egpu-linklock.conf,
# which the laptop's file has. An l is in brackets so that this file doesn't name it too.
OLD_NAME = re.compile(r"egpu-link[l]ock(?!\.conf)")


def blank(out, start, end, filler):
    """Blanks part of a copy of a text, keeping its line breaks.

    Every character from start to end, apart from line breaks, becomes the filler, so positions
    and line numbers stay as they were. It is needed so that a check can search the code without
    being misled by what a comment or a string says. It is used by mask() and scan_bash() on each
    comment, literal and string they find.

    Args:
        out: the copy, a list of characters, changed in place.
        start: the first position to blank.
        end: the position just past the last one.
        filler: the character that takes the place of each one.
    """
    for k in range(start, min(end, len(out))):
        if out[k] != "\n":
            out[k] = filler


def mask(text):
    """Blanks the comments and literals of a C source, and returns its comments apart.

    Every character of a comment, a string literal or a character literal becomes a space, apart
    from line breaks, so positions and line numbers stay as they were. It is needed so that the
    checks can search the code without being misled by what a comment or a text says. It is used
    on every C file before it is checked, and on every header whose public names are collected.

    Args:
        text: the whole file, as read.

    Returns:
        A tuple (code, comments): the text with its comments and literals blanked, and each
        comment as a tuple (start, end, text), end just past it.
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
            blank(out, i + 1, min(j, n), " ")
            i = j + 1
            continue
        else:
            i += 1
            continue
        comments.append((i, end, text[i:end]))
        blank(out, i, end, " ")
        i = end
    return "".join(out), comments


def block_lines(comment):
    """Returns the lines of a C /** */ block's text, without its delimiters and leading " * ".

    Each line is stripped, so a block's tags and paragraphs can be read without the decoration
    around them. It is needed by every check of a block's parts. It is used by paragraphs() on
    every block with a @brief.

    Args:
        comment: the block, from its "/**" to its "*/".

    Returns:
        The block's lines, in order, a blank one as an empty string.
    """
    body = comment[3:-2] if comment.endswith("*/") else comment[3:]
    lines = []
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("*"):
            line = line[1:].strip()
        lines.append(line)
    return lines


def paragraphs(comment):
    """Returns a C /** */ block's paragraphs, each a list of its lines.

    Paragraphs are split at blank lines, but a @code or @verbatim block belongs whole to the
    paragraph it starts in, its blank lines too. It is needed to check that every paragraph of a
    block starts with a tag, and that its @brief is short. It is used on every block with a
    @brief.

    Args:
        comment: the block, from its "/**" to its "*/".

    Returns:
        The paragraphs in order, each a list of its lines.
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
    """Returns the names of the parameters in a C function's parameter list.

    A pointer to a function gives the name inside its parentheses, an array its name without the
    brackets, and a variadic function "..." as a name of its own; "void" and an empty list give
    none. It is needed so that a function's block can be checked for a @param per parameter. It
    is used on every function that has a block.

    Args:
        parameters: the text between the parentheses of the declaration, comments blanked.

    Returns:
        The names, in the order of the parameters.
    """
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


def starts_section(line):
    """Tells whether a line of a docstring or a comment starts one of SECTIONS.

    A section starts with its name and a colon at the start of the line, as "Args:" or
    "Usage: report NAME". It is needed to tell the paragraph after a summary from the sections
    that follow it. It is used on the third line of every docstring and every bash function's
    comment, and on each line while a docstring's sections are read.

    Args:
        line: the line, without its comment mark and its indentation.

    Returns:
        True if the line starts a section.
    """
    name, colon, _ = line.partition(":")
    return colon != "" and name in SECTIONS


def docstring_sections(lines):
    """Returns the sections of a Google-style docstring, and the names each one lists.

    A section starts at a line that holds only its name and a colon, such as "Args:", and its
    entries are the lines below it indented by four spaces, each "name: text"; a longer text goes
    on, indented by eight. It is needed to check that Args: names every parameter and Attributes:
    every attribute, and that Returns: and Yields: are there when they should be. It is used on
    every docstring of a function or a class.

    Args:
        lines: the docstring's lines, cleaned of its indentation, as ast.get_docstring() gives it.

    Returns:
        A dict from each section's name to the names of its entries, in order; a section without
        named entries, such as Returns:, maps to an empty list.
    """
    sections = {}
    current = None
    for line in lines:
        header = re.fullmatch(r"(\w+):", line)
        if header and header.group(1) in SECTIONS:
            current = sections.setdefault(header.group(1), [])
        elif current is not None:
            entry = re.match(r" {4}(\*{0,2}\w+)(?: \([^)]*\))?:(?: |$)", line)
            if entry:
                current.append(entry.group(1))
            elif line and not line.startswith(" "):
                current = None
    return sections


def returned(function):
    """Tells whether a Python function returns a value, and whether it yields.

    Only the function's own body counts: a function, a class or a lambda defined inside it
    returns for itself. A bare "return" and "return None" return nothing. It is needed so that a
    docstring has Returns: or Yields: exactly when the function gives something back. It is used
    on every function that has a docstring.

    Args:
        function: the function's node in the syntax tree.

    Returns:
        A tuple (returns, yields) of two booleans.
    """
    returns = False
    yields = False
    nodes = list(ast.iter_child_nodes(function))
    while nodes:
        node = nodes.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Return) and node.value is not None and not (isinstance(node.value, ast.Constant) and node.value.value is None):
            returns = True
        elif isinstance(node, (ast.Yield, ast.YieldFrom)):
            yields = True
        nodes.extend(ast.iter_child_nodes(node))
    return returns, yields


def assigned_names(target):
    """Returns the names and attributes an assignment's target assigns to.

    A tuple or a list of targets, and a starred one, are taken apart; a subscript assigns to an
    item, not a name, and gives nothing. It is needed to find the names a module or a class
    defines, and the attributes a method sets on its object. It is used on every assignment at a
    module's or a class's top level, and on every assignment in a method.

    Args:
        target: the target's node in the syntax tree.

    Returns:
        The ast.Name and ast.Attribute nodes assigned to, in order.
    """
    if isinstance(target, (ast.Tuple, ast.List)):
        return [node for element in target.elts for node in assigned_names(element)]
    if isinstance(target, ast.Starred):
        return assigned_names(target.value)
    if isinstance(target, (ast.Name, ast.Attribute)):
        return [target]
    return []


def assignment_targets(statement):
    """Returns the targets of an assignment statement, or none for another statement.

    Python has three: "a = b = 1" with its targets, "a: int = 1" and "a += 1" with one each. It
    is needed so that every kind of assignment is read alike. It is used on every statement of a
    module's or a class's top level, and on every node of a method.

    Args:
        statement: the statement's node in the syntax tree.

    Returns:
        The targets' nodes, or an empty list if the statement isn't an assignment.
    """
    if isinstance(statement, ast.Assign):
        return statement.targets
    if isinstance(statement, (ast.AnnAssign, ast.AugAssign)):
        return [statement.target]
    return []


def is_static(function):
    """Tells whether a method is a static method, which has no self or cls.

    It is needed because a method's first parameter is its object or its class, which its
    docstring doesn't list, unless the method is static. It is used on every method.

    Args:
        function: the method's node in the syntax tree.

    Returns:
        True if the method is decorated with @staticmethod.
    """
    return any(isinstance(decorator, ast.Name) and decorator.id == "staticmethod" for decorator in function.decorator_list)


def class_attributes(cls):
    """Returns the names of a Python class's attributes.

    They are the names its body assigns, and the attributes its methods assign on their object,
    through their first parameter. It is needed so that the class's docstring can be checked for
    an Attributes: entry for each, as every field of a C struct has its comment. It is used on
    every class.

    Args:
        cls: the class's node in the syntax tree.

    Returns:
        The names, each once, in the order they are first assigned.
    """
    names = []
    for statement in cls.body:
        for target in assignment_targets(statement):
            names += [node.id for node in assigned_names(target) if isinstance(node, ast.Name)]
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_static(statement):
            parameters = statement.args.posonlyargs + statement.args.args
            if not parameters:
                continue
            self_name = parameters[0].arg
            for node in ast.walk(statement):
                for target in assignment_targets(node):
                    names += [name.attr for name in assigned_names(target) if isinstance(name, ast.Attribute) and isinstance(name.value, ast.Name) and name.value.id == self_name]
    return list(dict.fromkeys(names))


def scan_bash(text):
    """Takes a bash script apart into its code, its comments and the lines it joins.

    Comments, the text inside quotes and here-documents are blanked in a copy of the script, so
    the checks can read its code without being misled by what a comment or a string says. A
    second copy keeps the text inside double quotes and unquoted here-documents, where bash still
    expands $1 and $@. Both keep every line break, so positions and line numbers stay as they
    were. It is needed because Python's library has no parser for bash, and a '#', a '|' or a
    parenthesis means something else inside quotes. It is used on every bash script before it is
    checked.

    Args:
        text: the whole script, as read.

    Returns:
        A tuple (code, expansions, comments, joined): the script with its comments, quoted text
        and here-documents blanked; the script with only its comments, single-quoted text and
        quoted here-documents blanked; each comment as a tuple (start, end), end just past it;
        and the numbers of the lines that end with a backslash, joined to the next.
    """
    code = list(text)
    expansions = list(text)
    comments = []
    joined = []
    # Each context is [kind, closer, depth]: "code" or "dquote", the character that ends it (None
    # for the script itself), and how many parentheses are open in it.
    contexts = [["code", None, 0]]
    heredocs = []
    n = len(text)
    i = 0
    while i < n:
        c = text[i]
        kind, closer, depth = contexts[-1]
        if c == "\n":
            i += 1
            # A here-document starts on the line after its <<, and ends at its word alone on a line.
            while heredocs and kind == "code":
                word, strip_tabs, quoted = heredocs.pop(0)
                while i < n:
                    end = text.find("\n", i)
                    end = n if end < 0 else end
                    line = text[i:end]
                    blank(code, i, end, " ")
                    if quoted or line.strip() == word:
                        blank(expansions, i, end, " ")
                    i = end + 1
                    if (line.lstrip("\t") if strip_tabs else line) == word:
                        break
            continue
        if c == "\\":
            if text.startswith("\n", i + 1):
                joined.append(text.count("\n", 0, i) + 1)
            elif kind == "dquote":
                blank(code, i, i + 2, "_")
            else:
                blank(code, i + 1, i + 2, "_")
            i += 2
            continue
        if kind == "dquote":
            if c == '"':
                contexts.pop()
                i += 1
            elif text.startswith("$(", i):
                contexts.append(["code", ")", 0])
                i += 2
            elif text.startswith("${", i):
                contexts.append(["code", "}", 0])
                i += 2
            elif c == "`":
                contexts.append(["code", "`", 0])
                i += 1
            else:
                blank(code, i, i + 1, "_")
                i += 1
            continue
        if closer is not None and c == closer and depth == 0:
            contexts.pop()
            i += 1
        elif c == "#" and (i == 0 or text[i - 1] in BASH_WORD_BREAKS):
            end = text.find("\n", i)
            end = n if end < 0 else end
            comments.append((i, end))
            blank(code, i, end, " ")
            blank(expansions, i, end, " ")
            i = end
        elif c == "'":
            j = i + 1
            ansi = i > 0 and text[i - 1] == "$"
            while j < n and text[j] != "'":
                j += 2 if ansi and text[j] == "\\" else 1
            blank(code, i + 1, j, "_")
            blank(expansions, i + 1, j, " ")
            i = j + 1
        elif c == '"':
            contexts.append(["dquote", '"', 0])
            i += 1
        elif text.startswith("$(", i):
            contexts.append(["code", ")", 0])
            i += 2
        elif text.startswith("${", i):
            contexts.append(["code", "}", 0])
            i += 2
        elif c == "`":
            contexts.append(["code", "`", 0])
            i += 1
        elif c == "(":
            contexts[-1][2] += 1
            i += 1
        elif c == ")":
            contexts[-1][2] = max(0, depth - 1)
            i += 1
        elif text.startswith("<<", i) and not text.startswith("<<<", i) and depth == 0:
            heredoc = re.match(r"<<(-?)\s*(['\"]?)([\w.-]+)\2", text[i:])
            if heredoc:
                heredocs.append((heredoc.group(3), heredoc.group(1) == "-", heredoc.group(2) != ""))
                i += heredoc.end()
            else:
                i += 2
        else:
            i += 1
    return "".join(code), "".join(expansions), comments, joined


class Source:
    """One source file, and the findings in it.

    It holds what every language's checks share: the file's text and lines, the findings, and
    the checks of characters, comment widths, summaries and authors. CSource, PythonSource and
    BashSource add the rules of their languages. One is made for each file given, then checked
    once.

    Attributes:
        path: the file's path, as given or as found in a folder given.
        text: the whole file.
        lines: the file's lines, without their line breaks.
        findings: each finding so far, as a tuple (line, text).
    """

    def __init__(self, path):
        """Reads the file.

        It is read as UTF-8, with any byte that isn't valid UTF-8 replaced, so a file with other
        bytes is still checked, and check_characters() reports them. It is needed before any
        check can run. It runs once for each file given.

        Args:
            path: the file's path.
        """
        self.path = path
        self.text = path.read_text(encoding="utf-8", errors="replace")
        self.lines = self.text.split("\n")
        self.findings = []

    def report(self, line, what):
        """Records a finding at a line of the file.

        The finding names the file and the line as a compiler's warning does, so the terminal and
        VS Code link to the place. It is needed so that every check reports the same way. It is
        used by every check, once for each place that breaks a rule.

        Args:
            line: the line's number, counted from 1.
            what: what is wrong there.
        """
        self.findings.append((line, f"{self.path}:{line}: warning: {what}"))

    def line_of(self, position):
        """Returns the number of the line that holds a position in the text.

        It is needed because the checks that read the whole text find positions, and a finding
        names a line. It is used by the C and bash checks on every position they report.

        Args:
            position: the position in the text.

        Returns:
            The line's number, counted from 1.
        """
        return self.text.count("\n", 0, position) + 1

    def line_start(self, number):
        """Returns the position where a line of the text starts.

        It is needed because the checks that go line by line find a line, and the text is
        searched from a position. It is used by the bash checks on every function's first line.

        Args:
            number: the line's number, counted from 1.

        Returns:
            The position of the line's first character.
        """
        return sum(len(line) + 1 for line in self.lines[:number - 1])

    def check(self):
        """Runs every check on the file and returns its findings.

        The check shared by every language runs first, then the language's own (check_rules()).
        It is needed so that main() can check any file the same way. It runs once for each file.

        Returns:
            The findings' texts, in the order of their lines.
        """
        self.check_characters()
        self.check_rules()
        return [text for _, text in sorted(self.findings, key=lambda finding: finding[0])]

    def check_rules(self):
        """Runs the checks of the file's language, which each subclass defines.

        It is needed so that check() can run them without knowing the language. It runs once,
        from check().
        """
        raise NotImplementedError

    def check_characters(self):
        """Reports every line with a character outside ASCII.

        Code, comments and texts are plain ASCII (conventions.md, Files), so they look the same
        in every editor and terminal, and in the journal. It runs on every file.
        """
        for number, line in enumerate(self.lines, 1):
            if any(ord(c) > 127 for c in line):
                self.report(number, "a character outside ASCII")

    def check_old_names(self, comments):
        """Reports every place that names the script egpuctl replaced.

        Its version is refused on every line, in code, texts and comments alike; its name only in
        comments, the block file's name apart. A text may hold the name: the block file's text
        does, as prepare writes it byte for byte as the laptop's file has it. It is needed
        because egpuctl is the base, and a comment that gives that script as the reason hides the
        real one, as a name after it says nothing of the code (the user's request, Dec 8). It
        is used by each language's checks, with the comments they found.

        Args:
            comments: each comment, a Python docstring among them, as a tuple (line, text): the
                number of the line it starts on, counted from 1, and its text.
        """
        for number, line in enumerate(self.lines, 1):
            for match in OLD_VERSION.finditer(line):
                self.report(number, f"'{match.group()}' names the script egpuctl replaced: give the real reason, or a name of the code's own")
        for first, text in comments:
            for match in OLD_NAME.finditer(text):
                self.report(first + text.count("\n", 0, match.start()), f"'{match.group()}' names the script egpuctl replaced: give the real reason; only the block file's name may stay")

    def check_comment_width(self, numbers):
        """Reports each of the lines given that is over COMMENT_COLUMNS wide.

        Comments wrap at 100 columns (conventions.md, Lines), so they read without scrolling in
        the editor and in a review. It is used by each language's checks on the lines its
        comments take.

        Args:
            numbers: the numbers of the lines to check, counted from 1.
        """
        for number in numbers:
            if len(self.lines[number - 1]) > COMMENT_COLUMNS:
                self.report(number, f"a comment line over {COMMENT_COLUMNS} columns")

    def check_summary(self, lines, line, what, details=True):
        """Checks the summary at the start of a docstring or a script's comment, and its paragraph.

        The text starts with a summary of one line, then a blank line, then a paragraph that
        says what the code does, why it is needed and when it is used, as a C block's @brief and
        @details do (conventions.md, What a comment says). A class needs the paragraph only when
        its summary isn't enough. It is used on every docstring of a Python file, on every
        comment above a bash function, and on each script's first comment.

        Args:
            lines: the text's lines, without the comment marks and the indentation.
            line: the line to report a finding at, counted from 1.
            what: what the text documents, as the finding names it.
            details: whether the paragraph after the summary is needed.
        """
        if not lines or not lines[0].strip():
            self.report(line, f"{what}: no summary on the first line")
        elif len(lines) > 1 and lines[1].strip():
            self.report(line, f"{what}: a summary over one line: one line, then a blank line")
        elif details and (len(lines) < 3 or not lines[2].strip() or starts_section(lines[2])):
            self.report(line, f"{what}: no paragraph after the summary that says what, why and when")

    def check_author(self, lines, line):
        """Checks that a script's first comment names its author and its reviewer.

        Each is on a line of its own, "Author: ..." and "Reviewer: ...", as a C file's block has
        @author and @par Reviewer (conventions.md, The tools and the tests). It is needed so that
        every file says who wrote it and who reviewed it. It is used on the first comment of
        every Python and bash file.

        Args:
            lines: the comment's lines, without the comment marks and the indentation.
            line: the line to report a finding at, counted from 1.
        """
        stripped = [text.strip() for text in lines]
        for needed in (f"Author: {AUTHOR}", f"Reviewer: {REVIEWER}"):
            if needed not in stripped:
                self.report(line, f"the file's first comment has no line '{needed}'")


class CSource(Source):
    """A C source or header, and the checks of the rules for C.

    Its comments and literals are blanked in a copy of its text (mask()), so the checks can read
    its code without being misled by what a comment or a text says; then every file-scope item is
    found and checked for its Doxygen comment. One is made for each .c and .h file given.

    Attributes:
        code: the text with its comments and literals blanked.
        comments: each comment, as a tuple (start, end, text), end just past it.
        code_lines: the lines of code.
        public_names: the functions and variables the headers declare.
        groups: each member group, as a tuple (start, end) of the positions it spans.
    """

    def __init__(self, path, public_names):
        """Reads the file, and blanks its comments and literals in a copy.

        It is needed before the C checks can run, as they read the copy. It runs once for each C
        file given.

        Args:
            path: the file's path.
            public_names: the functions and variables the headers in the files' folders declare,
                whose definitions need no block of their own.
        """
        super().__init__(path)
        self.code, self.comments = mask(self.text)
        self.code_lines = self.code.split("\n")
        self.public_names = public_names
        self.groups = []

    def check_rules(self):
        """Runs the C checks on the file.

        The file block first, then the names of the replaced script, the comments' layout and
        the blocks' parts, the member groups, the lines of code, and last each file-scope item's
        comment. It is needed so that the checks run in an order where each has what it needs:
        the items' check needs the groups. It runs once, from check().
        """
        self.check_file_block()
        self.check_old_names([(self.line_of(start), text) for start, _, text in self.comments])
        self.check_comment_layout()
        self.check_blocks()
        self.check_groups()
        self.check_wrapped_code()
        self.check_initializers()
        self.check_items()

    def check_file_block(self):
        """Checks that the file starts with its block, and that the block has every part.

        The block is a /** */ comment at the very start, with @file and the file's name, @brief,
        @details, the author, and @par Reviewer with the reviewer on the line below it
        (conventions.md, Documentation comments). It is needed so that every file says what it
        is for, and who wrote and reviewed it. It runs on every C file.
        """
        if not self.comments or self.comments[0][0] != 0 or not self.comments[0][2].startswith("/**"):
            self.report(1, "the file doesn't start with a /** */ block")
            return
        block = self.comments[0][2]
        for needed in (f"@file {self.path.name}", "@brief", "@details", f"@author {AUTHOR}"):
            if needed not in block:
                self.report(1, f"the file block has no '{needed}'")
        if not re.search(r"@par Reviewer\s*\n\s*\*\s*" + REVIEWER, block):
            self.report(1, f"the file block has no '@par Reviewer' with '{REVIEWER}' below it")

    def check_comment_layout(self):
        """Checks that each comment stands on lines of its own, and wraps at COMMENT_COLUMNS.

        A comment goes above what it explains, never at the end of a line of code, and no code
        follows it on its last line (conventions.md, Documentation comments). It is needed so
        that every comment reads as a whole, and the code beside it stays plain. It runs on
        every C file.
        """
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
            self.check_comment_width(range(first, last + 1))

    def check_blocks(self):
        """Checks that each block keeps its @brief short, and every paragraph under a tag.

        A @brief takes at most BRIEF_LINES lines, and each paragraph of a block starts with a
        tag, such as @details or @param. It is needed so that a brief stays short in clangd's
        hover, and every part of a block says what it is. It runs on every block with a @brief,
        in every C file.
        """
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
        """Checks that each member group opens right below its @name block, and is closed.

        A /** @{ */ follows a /** @name */ block on the line right above it, groups don't nest,
        and each has its /** @} */. The groups found are kept for check_items(), as an item
        inside one needs no block of its own. It is needed so that a group's @name block
        documents all of its items. It runs on every C file, before check_items().
        """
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
        """Returns the numbers of the lines that belong to preprocessor directives.

        A directive goes on over the lines its backslashes join. It is needed because a
        directive's lines follow other rules than code: a macro's text has one output line per
        line. It is used by the checks of wrapped lines and of initializers, which leave
        directives out.

        Returns:
            A set of line numbers, counted from 1.
        """
        numbers = set()
        continued = False
        for number, line in enumerate(self.code_lines, 1):
            if continued or line.lstrip().startswith("#"):
                numbers.add(number)
                continued = line.rstrip().endswith("\\")
        return numbers

    def check_wrapped_code(self):
        """Checks that no line of code is wrapped.

        A line break inside parentheses, a line that ends with an operator or begins with one,
        an attribute on a line of its own, a list of plain values that goes on past its line,
        and a text split midway all show a line wrapped (conventions.md, Lines). It is needed
        because a line of code stays one line however long it runs, so its end is never hidden
        on the next. It runs on every C file; the texts of its macros are checked apart.
        """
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
            elif depth_before == 0 and code.endswith(C_WRAPPED_ENDINGS):
                if not (code.endswith("=") and self.check_text_after(number)):
                    self.report(number, "a line of code that goes on to the next one")
            if depth_before == 0 and code.startswith(C_WRAPPED_BEGINNINGS) and not code.startswith("::"):
                self.report(number, "a line of code that goes on from the one before")
            if re.fullmatch(r"\[\[.*\]\]", code):
                self.report(number, "an attribute on a line of its own")
        self.check_wrapped_braces(directives)
        self.check_wrapped_texts()

    def check_text_after(self, number):
        """Checks a text that starts on the line after one ending with '='.

        A text over several lines starts on the line after its name, with one output line per
        line: every line but the last ends with a string literal that ends in a line break. A
        text of one output line stays on the line of its name. It is needed so that a long text
        reads in the source as it will be shown. It is used by check_wrapped_code() on each line
        that ends with '='.

        Args:
            number: the number of the line that ends with '=', counted from 1.

        Returns:
            True if a text follows, and has been checked; False if none does, so the line was
            wrapped.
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
        """Checks that a macro over several lines is a text with one output line per line.

        Its first line holds only "#define NAME", and every line after it but the last ends with
        a string literal that ends in a line break: a line that ends elsewhere was wrapped
        midway, and a text of one output line stays on the line of its #define. It is needed so
        that each text in texts.h reads in the source as egpuctl shows it. It is used by
        check_wrapped_code() on every C file.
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
        """Checks that a brace with code after it on its line closes on that line too.

        A block, a type's body or a struct's initializer opens with a brace at the end of its
        line; a list of plain values that starts after its brace, such as a program's arguments,
        is one line of code, and one that goes on to the next line was wrapped. It is needed
        because a list of plain values stays on one line (conventions.md, Lines). It is used by
        check_wrapped_code() on every C file.

        Args:
            directives: the numbers of the lines of preprocessor directives, which it leaves out.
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
        """Checks that a struct's initializer names its fields, one per line.

        A field's designator, such as ".name =", starts a line of its own, in an initializer, a
        compound literal or a row of a table alike: one that follows a brace or another field on
        its line shows a struct initialized on one line. Designators in a macro call's
        arguments, which C allows inside parentheses only there, are a test's case written as a
        row, and stay on the call's line. A struct initialized by position can't be told from a
        list of plain values without its type, so that one is left to the review. It is needed
        so that each field can be read, and commented, on its own. It runs on every C file.
        """
        directives = self.preprocessor_lines()
        for number, line in enumerate(self.code_lines, 1):
            if number in directives:
                continue
            for match in re.finditer(r"[{,]\s*\.\w+\s*=", line):
                if self.innermost_bracket(line[:match.start() + 1]) != "(":
                    self.report(number, "a struct initialized on one line: one field per line")
                    break

    @staticmethod
    def innermost_bracket(code):
        """Returns the innermost bracket that is still open at the end of a piece of code.

        It is needed to tell a designator in a macro call's arguments from one in an
        initializer. It is used by check_initializers() on the part of a line before each
        designator.

        Args:
            code: the code, its comments and literals blanked.

        Returns:
            '(', '[' or '{'; or None if every bracket is closed.
        """
        opened = []
        for c in code:
            if c in "([{":
                opened.append(c)
            elif c in ")]}" and opened:
                opened.pop()
        return opened[-1] if opened else None

    def in_group(self, position):
        """Tells whether a position lies inside a member group.

        An item inside a group shares the group's @name block, so it needs none of its own. It
        is needed so that such an item isn't reported. It is used by the checks of items and
        members.

        Args:
            position: the position in the text.

        Returns:
            True if the position is inside a group.
        """
        return any(start <= position < end for start, end in self.groups)

    def block_above(self, position):
        """Returns the /** */ block that ends on the line right above a position.

        A comment counts only when it is a /** */ block, and nothing but white space, with at
        most one line break, lies between it and the item. It is needed to find each item's
        Doxygen comment. It is used on every file-scope item, field and enumerator.

        Args:
            position: the position where the item starts.

        Returns:
            The block's text, or None if there is none.
        """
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
        """Yields the file-scope items of the file, one by one.

        Each is a preprocessor directive, a declaration that ends with a semicolon, a function
        definition, a struct, union or enum definition (with a variable of that type or without),
        or a variable with a braced initializer. It is needed because each kind of item needs
        another comment. It is used by check_items().

        Yields:
            A tuple (position, kind, text, body_start, body_end): where the item starts;
            "directive", "declaration", "function", "type" or "initialized"; its text up to its
            body; and the positions of a type's braces, None for the other kinds.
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
        """Checks that every file-scope item has the comment the rules ask for.

        A macro has its block, an include guard apart; a function its block with its parts; a
        type its block, and each field or enumerator its line; a constant or a variable its
        block, unless a header declares it, where its block is. A static_assert needs none. It
        is needed so that nothing in a file goes unexplained (conventions.md, Documentation
        comments). It runs on every C file, last, as it needs the member groups.
        """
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
        """Tells whether an item defines a variable that a header declares extern.

        Such a variable's block is on its extern declaration in the header, so its definition
        needs none. It is needed so that the definition isn't reported. It is used by
        check_items() on every constant and variable.

        Args:
            flat: the item's text, on one line.

        Returns:
            True if the item defines a public variable.
        """
        name = re.search(r"(\w+)\s*(?:\[[^\]]*\])?\s*(?:=|;|$)", flat)
        head = flat.split("=")[0]
        return name is not None and not re.search(r"\b(static|extern)\b", head) and name.group(1) in self.public_names

    @staticmethod
    def declares_function(flat):
        """Tells whether a file-scope declaration declares a function.

        A function's name is followed by its parameter list; a pointer to a function has a '*'
        right after the first parenthesis, and a variable's initializer an '=' before it. It is
        needed because a function's declaration needs a full block, and a variable's a brief. It
        is used by check_items() on every declaration.

        Args:
            flat: the declaration's text, on one line.

        Returns:
            True if it declares a function.
        """
        flat = re.sub(r"\[\[.*?\]\]", "", flat).strip()
        if "(" not in flat or flat.startswith("typedef"):
            return False
        before, after = flat.split("(", 1)
        return "=" not in before and not after.lstrip().startswith("*")

    def need_block(self, position, what):
        """Returns the block above an item, and reports the item if it has none.

        An item inside a member group needs none. It is needed so that every check reports a
        missing block the same way. It is used on every item that needs a block.

        Args:
            position: where the item starts.
            what: the item, as the finding names it.

        Returns:
            The block's text, or None if the item has none or is in a group.
        """
        if self.in_group(position):
            return None
        block = self.block_above(position)
        if block is None:
            self.report(self.line_of(position), f"no /** */ block for {what}")
        return block

    def check_members(self, body_start, body_end, is_enum):
        """Checks that every field or enumerator of a type's body has its comment.

        Fields end with semicolons and enumerators with commas; a nested body or parameter list
        is skipped over. It is needed because every field and enumerator has a /** */ line above
        it (conventions.md, Documentation comments). It is used by check_items() on every type.

        Args:
            body_start: the position of the body's opening brace.
            body_end: the position of its closing brace.
            is_enum: whether the type is an enum.
        """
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
        """Reports a field or enumerator without a /** */ comment above it.

        A member inside a member group needs none. It is needed so that the finding names the
        member itself, as it reads in the source. It is used by check_members() on each member.

        Args:
            position: where the member starts.
        """
        if not self.in_group(position) and self.block_above(position) is None:
            line_end = self.code.find("\n", position)
            name = self.code[position:line_end if line_end >= 0 else len(self.code)].strip()
            self.report(self.line_of(position), f"no /** */ comment for the member '{name}'")

    def check_function(self, position, flat, definition):
        """Checks that a function has its block, with a @param for each parameter and its result.

        The block has @brief and @details, a @param for each parameter, and @return or @retval
        unless the function returns nothing (void, or [[noreturn]]). A public function's
        definition needs none, nor does a .c file that declares it again, as replay.c declares
        LLVMFuzzerInitialize() weak: its block is in its header. It is needed so that a caller
        knows from the block alone what the function takes and gives. It is used by
        check_items() on every function's declaration and definition.

        Args:
            position: where the function's declaration or definition starts.
            flat: its text up to its body, on one line.
            definition: whether it is a definition, with a body.
        """
        returns_nothing = "noreturn" in flat
        flat = re.sub(r"\[\[.*?\]\]", "", flat).strip()
        found = re.search(r"(\w+)\s*\((.*)\)\s*$", flat) or re.search(r"(\w+)\s*\((.*)\)", flat)
        if not found:
            self.report(self.line_of(position), f"a function that can't be read: '{flat[:60]}'")
            return
        name, parameters = found.group(1), found.group(2)
        head = flat[:found.start(1)].strip()
        if (definition or self.path.suffix == ".c") and not re.search(r"\bstatic\b", head) and name in self.public_names:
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


class PythonSource(Source):
    """A Python script, and the checks of the rules for Python.

    Its tokens and its syntax tree come from Python's own tokenize and ast, so comments, strings
    and brackets are found exactly as Python finds them. One is made for each .py file given.

    Attributes:
        tokens: the script's tokens, from tokenize.
        tree: the script's syntax tree, from ast; None until the script has been parsed.
        comment_lines: the numbers of the lines that hold a comment and nothing else.
    """

    def __init__(self, path):
        """Reads the file; check_rules() parses it.

        It is needed before the Python checks can run. It runs once for each Python file given.

        Args:
            path: the file's path.
        """
        super().__init__(path)
        self.tokens = []
        self.tree = None
        self.comment_lines = set()

    def check_rules(self):
        """Parses the script, then runs the Python checks on it.

        A script Python can't parse is reported, and checked no further. It is needed so that
        each check has the tokens and the tree it reads. It runs once, from check().
        """
        try:
            self.tree = ast.parse(self.text, filename=str(self.path))
            self.tokens = list(tokenize.generate_tokens(io.StringIO(self.text).readline))
        except (SyntaxError, tokenize.TokenError) as error:
            self.report(getattr(error, "lineno", None) or 1, f"the file can't be read as Python: {error}")
            return
        for token in self.tokens:
            if token.type == tokenize.COMMENT and not self.lines[token.start[0] - 1][:token.start[1]].strip():
                self.comment_lines.add(token.start[0])
        self.check_old_names(self.comment_texts())
        self.check_module_docstring()
        self.check_definitions()
        self.check_module_names()
        self.check_comments()
        self.check_wrapped_lines()

    def comment_texts(self):
        """Returns the script's comments and docstrings, each with the line it starts on.

        A docstring is a comment by the rules (conventions.md, The tools and the tests), though
        Python takes it for a string; its text is taken from the script's lines, quotes and all,
        so a line found in it is the line in the file. It is needed so that the check of the
        replaced script's name reads what the comments say, and not the texts. It is used once,
        from check_rules().

        Returns:
            A list of tuples (line, text): the number of the line the comment or docstring starts
            on, counted from 1, and its text.
        """
        found = [(token.start[0], token.string) for token in self.tokens if token.type == tokenize.COMMENT]
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    found.append((first.lineno, "\n".join(self.lines[first.lineno - 1:first.end_lineno])))
        return found

    def check_module_docstring(self):
        """Checks that the script starts with its docstring, and that it has every part.

        The docstring has a summary, a paragraph that says what the script does, why it is
        needed and when it runs, and the author and the reviewer on lines of their own
        (conventions.md, The tools and the tests). It is needed so that every script says what
        it is for, and who wrote and reviewed it. It runs on every Python file.
        """
        docstring = ast.get_docstring(self.tree)
        if docstring is None:
            self.report(1, "the file doesn't start with a docstring")
            return
        line = self.tree.body[0].lineno
        lines = docstring.split("\n")
        self.check_summary(lines, line, "the file's docstring")
        self.check_author(lines, line)

    def check_definitions(self):
        """Checks every class, function and method, wherever it is defined.

        A function defined inside another, or a method, is checked as any function is. It is
        needed so that no definition is missed, at any depth. It runs on every Python file.
        """
        for parent in ast.walk(self.tree):
            for node in ast.iter_child_nodes(parent):
                if isinstance(node, ast.ClassDef):
                    self.check_class(node)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.check_function(node, isinstance(parent, ast.ClassDef))

    def check_function(self, node, method):
        """Checks that a function has its docstring, with its Args: and its result.

        The docstring has a summary and a paragraph that says what, why and when; under Args:
        an entry for each parameter, a method's self or cls apart, and no other; Returns: when
        the function returns a value, Yields: when it yields one, and neither otherwise. It is
        needed so that a caller knows from the docstring alone what the function takes and
        gives, as a C function's block says it. It is used by check_definitions() on every
        function and method.

        Args:
            node: the function's node in the syntax tree.
            method: whether the function is a method, defined in a class's body.
        """
        what = f"{node.name}()"
        docstring = ast.get_docstring(node)
        if docstring is None:
            self.report(node.lineno, f"{what}: no docstring")
            return
        lines = docstring.split("\n")
        self.check_summary(lines, node.lineno, what)
        sections = docstring_sections(lines)
        parameters = [argument.arg for argument in node.args.posonlyargs + node.args.args]
        if method and not is_static(node):
            parameters = parameters[1:]
        parameters += [argument.arg for argument in node.args.kwonlyargs]
        if node.args.vararg is not None:
            parameters.append("*" + node.args.vararg.arg)
        if node.args.kwarg is not None:
            parameters.append("**" + node.args.kwarg.arg)
        self.check_entries(node.lineno, what, "Args", parameters, sections)
        returns, yields = returned(node)
        if yields and "Yields" not in sections:
            self.report(node.lineno, f"{what}: it yields, but its docstring has no Yields:")
        elif returns and not yields and "Returns" not in sections:
            self.report(node.lineno, f"{what}: it returns a value, but its docstring has no Returns:")
        elif not returns and "Returns" in sections:
            self.report(node.lineno, f"{what}: its docstring has Returns:, but it returns nothing")

    def check_class(self, node):
        """Checks that a class has its docstring, with an Attributes: entry for each attribute.

        The docstring has a summary, and a paragraph when the summary isn't enough; under
        Attributes: an entry for each name its body assigns and each attribute its methods set
        on their object, and no other. It is needed so that every attribute is explained, as
        every field of a C struct is. It is used by check_definitions() on every class.

        Args:
            node: the class's node in the syntax tree.
        """
        what = f"the class {node.name}"
        docstring = ast.get_docstring(node)
        if docstring is None:
            self.report(node.lineno, f"{what}: no docstring")
            return
        lines = docstring.split("\n")
        self.check_summary(lines, node.lineno, what, details=False)
        self.check_entries(node.lineno, what, "Attributes", class_attributes(node), docstring_sections(lines))

    def check_entries(self, line, what, section, names, sections):
        """Checks that a docstring's section lists exactly the names given.

        Each name needs its entry, and an entry that names something else is out of date. It is
        needed for Args: and Attributes:, which must match the code they document. It is used
        on every function's and every class's docstring.

        Args:
            line: the line to report a finding at, counted from 1.
            what: the function or class, as the finding names it.
            section: the section's name, "Args" or "Attributes".
            names: the names it must list.
            sections: the docstring's sections, as docstring_sections() gives them.
        """
        documented = sections.get(section, [])
        for name in names:
            if name not in documented:
                self.report(line, f"{what}: no entry for {name} under {section}:")
        for name in documented:
            if name not in names:
                self.report(line, f"{what}: {section}: lists {name}, which it doesn't have")

    def check_module_names(self):
        """Checks that every name the script assigns at its top level has a comment right above it.

        A constant or a variable of the module is explained where it is defined, as a C
        constant has its brief (conventions.md, The tools and the tests). It is needed so that
        no value goes unexplained. It runs on every Python file.
        """
        for statement in self.tree.body:
            targets = assignment_targets(statement)
            if targets and statement.lineno - 1 not in self.comment_lines:
                names = ", ".join(ast.unparse(target) for target in targets)
                self.report(statement.lineno, f"no comment right above {names}")

    def check_comments(self):
        """Checks that each comment stands on a line of its own, and wraps at COMMENT_COLUMNS.

        A comment goes above what it explains, never at the end of a line of code; comments and
        docstrings wrap at 100 columns (conventions.md, Lines). It is needed so that every
        comment reads as a whole, and the code beside it stays plain. It runs on every Python
        file.
        """
        for token in self.tokens:
            if token.type == tokenize.COMMENT and token.start[0] not in self.comment_lines:
                self.report(token.start[0], "a comment at the end of a line of code")
        numbers = set(self.comment_lines)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None:
                numbers.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
        self.check_comment_width(sorted(numbers))

    def check_wrapped_lines(self):
        """Checks that no line of code is wrapped, apart from a table or a text of several lines.

        A backslash at the end of a line, and a line break inside parentheses, brackets or
        braces, show a line of code wrapped. One exception is a list, tuple, dict or set written
        as a table, as a C struct's initializer or a table of rows is: its opening bracket ends
        its line, each entry is on a line of its own and ends with a comma, and its closing
        bracket starts a line. A call's arguments, a function's parameters, a subscript and a
        condition are never a table. The other is a text of several lines, as a C text is: its
        opening parenthesis ends its line, each line holds a string literal, and every one but
        the last ends with a line break, and its closing parenthesis starts a line. It is needed
        because a line of code stays one line however long it runs, so its end is never hidden
        on the next (conventions.md, Lines). It runs on every Python file.
        """
        brackets = []
        last = None
        previous = None
        for index, token in enumerate(self.tokens):
            row = token.start[0]
            # Two tokens on different lines, with no line break token between: a backslash.
            if previous is not None and row > previous.end[0] and previous.type not in (tokenize.NL, tokenize.NEWLINE):
                self.report(previous.end[0], "a line of code joined to the next by a backslash")
            previous = token
            # The token after an opening bracket tells whether it starts a table: a line break.
            if brackets and brackets[-1]["table"] is None and token.type != tokenize.COMMENT:
                brackets[-1]["table"] = token.type == tokenize.NL and not brackets[-1]["call"]
                # A table or a text inside a call's arguments, or inside other brackets that
                # aren't a table, spreads them over its lines.
                if brackets[-1]["table"] and len(brackets) > 1 and not brackets[-2]["table"]:
                    brackets[-2]["reported"] = True
                    self.report(row, "a table or a text inside a call's arguments or other brackets: it is named first, so that they stay on one line")
            if token.type == tokenize.OP and token.string in "([{":
                call = token.string != "{" and last is not None and (last.string in (")", "]") or (last.type == tokenize.NAME and not keyword.iskeyword(last.string)))
                brackets.append({"token": token, "call": call, "table": None, "text": None, "unended": [], "reported": False})
            elif token.type == tokenize.OP and token.string in ")]}" and brackets:
                opened = brackets.pop()
                if opened["text"] and self.lines[row - 1][:token.start[1]].strip():
                    self.report(row, "a text's closing bracket after its last line: on a line of its own")
                elif opened["table"] and self.lines[row - 1][:token.start[1]].strip():
                    self.report(row, "a table's closing bracket after an entry: on a line of its own")
                elif opened["table"] and not opened["text"] and last is not opened["token"] and last.string != ",":
                    self.report(last.end[0], "a table's last entry without a comma after it")
                # The text's last line needs no line break at its end.
                for unended in opened["unended"]:
                    if unended != last.end[0]:
                        self.report(unended, "a line of a text that doesn't end with a line break: one line of the text per line")
            elif token.type == tokenize.NL and brackets:
                opened = brackets[-1]
                # The first entry's line tells a text from a table: a string literal at its end.
                if opened["table"] and opened["text"] is None and last is not opened["token"]:
                    opened["text"] = opened["token"].string == "(" and last.type in PYTHON_STRING_ENDS
                if opened["text"] and last.type not in PYTHON_STRING_ENDS:
                    self.report(row, "a line of code wrapped inside brackets: a text has one string literal per line")
                elif opened["text"] and not self.lines[last.end[0] - 1][:last.end[1]].endswith(("\\n\"", "\\n'")):
                    opened["unended"].append(last.end[0])
                elif opened["table"] and not opened["text"] and last is not opened["token"] and last.string != ",":
                    self.report(row, "a line of code wrapped inside brackets: a table has one entry per line, each ending with a comma")
                elif not opened["table"] and not opened["reported"]:
                    opened["reported"] = True
                    self.report(row, "a line of code wrapped inside brackets")
            elif token.type == tokenize.OP and token.string == "," and brackets and brackets[-1]["table"]:
                if self.tokens[index + 1].type not in (tokenize.NL, tokenize.COMMENT):
                    self.report(row, "two entries on one line of a table: one entry per line")
            if token.type not in PYTHON_NOT_CODE:
                last = token


class BashSource(Source):
    """A bash script, and the checks of the rules for bash.

    Python's library has no parser for bash, so scan_bash() takes the script apart: its code
    with comments and quoted text blanked, and its comments. A PKGBUILD is bash too; its
    variables are the settings makepkg reads, so each has a comment above it, as in a settings
    file. One is made for each .sh file and each PKGBUILD given.

    Attributes:
        code: the script with its comments, quoted text and here-documents blanked.
        expansions: the script with only the text bash doesn't expand blanked.
        comments: each comment, as a tuple (start, end), end just past it.
        joined: the numbers of the lines that end with a backslash, joined to the next.
        code_lines: the lines of code.
        comment_lines: the numbers of the lines that hold a comment and nothing else.
        function_lines: the numbers of the lines inside the functions' bodies.
        settings: whether the script is a PKGBUILD, whose variables need a comment each.
    """

    def __init__(self, path):
        """Reads the script and takes it apart.

        It is needed before the bash checks can run. It runs once for each bash file given.

        Args:
            path: the file's path.
        """
        super().__init__(path)
        self.code, self.expansions, self.comments, self.joined = scan_bash(self.text)
        self.code_lines = self.code.split("\n")
        self.comment_lines = {self.line_of(start) for start, _ in self.comments if not self.code[self.text.rfind("\n", 0, start) + 1:start].strip()}
        self.function_lines = set()
        self.settings = path.name == "PKGBUILD"

    def check_rules(self):
        """Runs the bash checks on the script.

        The functions are checked before the settings, as the settings are the variables
        outside the functions' bodies. It is needed so that each check has what it reads. It
        runs once, from check().
        """
        self.check_first_comment()
        self.check_old_names([(self.line_of(start), self.text[start:end]) for start, end in self.comments])
        self.check_comments()
        self.check_wrapped_lines()
        self.check_functions()
        if self.settings:
            self.check_settings()

    def check_first_comment(self):
        """Checks that the script starts with its comment, and that it has every part.

        The comment follows the #! line, if there is one: a summary, a paragraph that says what
        the script does, why it is needed and when it runs, and the author and the reviewer on
        lines of their own (conventions.md, The tools and the tests). It is needed so that every
        script says what it is for, and who wrote and reviewed it. It runs on every bash file.
        """
        first = 1 if self.lines[0].startswith("#!") else 0
        lines = []
        for line in self.lines[first:]:
            if not line.startswith("#"):
                break
            lines.append(re.sub(r"^# ?", "", line))
        if not lines:
            self.report(first + 1, "the file doesn't start with a comment")
            return
        self.check_summary(lines, first + 1, "the file's first comment")
        self.check_author(lines, first + 1)

    def check_comments(self):
        """Checks that each comment stands on a line of its own, and wraps at COMMENT_COLUMNS.

        A comment goes above what it explains, never at the end of a line of code
        (conventions.md, The tools and the tests). It is needed so that every comment reads as a
        whole, and the code beside it stays plain. It runs on every bash file.
        """
        numbers = set()
        for start, _ in self.comments:
            number = self.line_of(start)
            numbers.add(number)
            if number not in self.comment_lines:
                self.report(number, "a comment at the end of a line of code")
        self.check_comment_width(sorted(numbers))

    def check_wrapped_lines(self):
        """Checks that no line of code is wrapped, apart from a list of one entry per line.

        A backslash at the end of a line, a line that ends or begins with &&, || or |, and a
        [[ ]] test over several lines show a line wrapped. An array over several lines is a
        table: its "(" ends its line, each entry is on a line of its own, and its ")" starts a
        line. It is needed because a command stays one line however long it runs, so its end is
        never hidden on the next (conventions.md, Lines). It runs on every bash file.
        """
        for number in self.joined:
            self.report(number, "a line of code joined to the next by a backslash")
        for number, line in enumerate(self.code_lines, 1):
            code = line.strip()
            if code.endswith(BASH_OPERATORS):
                self.report(number, "a line of code that goes on to the next one")
            if code.startswith(BASH_OPERATORS):
                self.report(number, "a line of code that goes on from the one before")
            if code.count("[[") != code.count("]]"):
                self.report(number, "a [[ ]] test wrapped: on one line")
        for array in re.finditer(r"(?:^|[\s;])[A-Za-z_]\w*\+?=\(", self.code, re.MULTILINE):
            start = array.end() - 1
            end = self.matching_parenthesis(start)
            first = self.line_of(start)
            last = self.line_of(end)
            if first == last:
                continue
            after_opening = self.code[start + 1:self.code.find("\n", start)]
            before_closing = self.code[self.code.rfind("\n", 0, end) + 1:end]
            if after_opening.strip() or before_closing.strip():
                self.report(first, "a list wrapped: on one line, or one entry per line")
                continue
            for number in range(first + 1, last):
                if len(self.code_lines[number - 1].split()) > 1:
                    self.report(number, "two entries on one line of a list: one entry per line")

    def matching_parenthesis(self, start):
        """Returns the position of the parenthesis that closes the one at a position.

        The code has its quoted text blanked, so only the script's own parentheses count. It is
        needed to find where an array ends. It is used on every array.

        Args:
            start: the position of the opening parenthesis.

        Returns:
            The position of the closing one, or the end of the script if there is none.
        """
        depth = 0
        for i in range(start, len(self.code)):
            if self.code[i] == "(":
                depth += 1
            elif self.code[i] == ")":
                depth -= 1
                if depth == 0:
                    return i
        return len(self.code)

    def comment_above(self, number):
        """Returns the comment on the lines right above a line.

        The comment is the run of lines that hold a comment and nothing else, ending on the line
        right above. It is needed to find the comment of each function and setting. It is used
        on every function, and on every setting of a PKGBUILD.

        Args:
            number: the line's number, counted from 1.

        Returns:
            The comment's lines, without their "#" and the space after it; empty if there is
            none.
        """
        lines = []
        above = number - 1
        while above in self.comment_lines:
            lines.insert(0, re.sub(r"^\s*# ?", "", self.lines[above - 1]))
            above -= 1
        return lines

    def check_functions(self):
        """Checks that every function has its comment, with a Usage: line if it takes arguments.

        The comment has a summary and a paragraph that says what, why and when; a function that
        reads $1, $@ or the like also has "Usage: NAME ARG...", with an argument for each it
        reads, and below it a line for each, indented, that starts with the argument's name. The
        lines of each function's body are kept, for check_settings(). It is needed so that a
        caller knows from the comment alone what the function takes and does, as a C
        function's block says it. It runs on every bash file.
        """
        for number, line in enumerate(self.code_lines, 1):
            definition = re.match(r"\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)\s*\{?\s*$", line) or re.match(r"\s*function\s+([A-Za-z_][\w-]*)\s*\{?\s*$", line)
            if not definition:
                continue
            name = definition.group(1)
            opening = self.code.find("{", self.line_start(number))
            if opening < 0:
                self.report(number, f"{name}(): a function without a body")
                continue
            closing = self.matching_brace(opening)
            self.function_lines.update(range(number, self.line_of(closing) + 1))
            lines = self.comment_above(number)
            if not lines:
                self.report(number, f"{name}(): no comment above it")
                continue
            self.check_summary(lines, number, f"{name}()")
            body = self.expansions[opening:closing]
            highest = max((int(argument) for argument in re.findall(r"\$\{?([1-9][0-9]*)", body)), default=0)
            variadic = re.search(r"\$[@*#](?!\w)|\$\{[@*#]\}|\$\{[@*]:|\bshift\b", body) is not None
            self.check_usage(number, name, lines, highest, variadic)

    def matching_brace(self, start):
        """Returns the position of the brace that closes the one at a position.

        The code has its quoted text blanked, and every ${ has its }, so only the script's own
        braces count. It is needed to find where a function's body ends. It is used on every
        function.

        Args:
            start: the position of the opening brace.

        Returns:
            The position of the closing one, or the end of the script if there is none.
        """
        depth = 0
        for i in range(start, len(self.code)):
            if self.code[i] == "{":
                depth += 1
            elif self.code[i] == "}":
                depth -= 1
                if depth == 0:
                    return i
        return len(self.code)

    def check_usage(self, number, name, lines, highest, variadic):
        """Checks a function's Usage: line, and the line for each argument below it.

        A function that reads arguments has "Usage: NAME ARG...", whose ARGs, brackets and
        "..." aside, are at least as many as the highest $N it reads; each has a line of its own
        below, indented, that starts with its name. A function that reads none has no Usage:
        line with arguments. It is needed so that a caller knows what to pass, as a C function's
        @param says it. It is used by check_functions() on every function with a comment.

        Args:
            number: the number of the function's line, counted from 1.
            name: the function's name.
            lines: its comment's lines, without the comment marks.
            highest: the highest $N its body reads, 0 for none.
            variadic: whether it reads $@, $*, $# or shifts its arguments.
        """
        usage = next((index for index, line in enumerate(lines) if line.startswith("Usage:")), None)
        if usage is None:
            if highest or variadic:
                self.report(number, f"{name}(): it takes arguments, but its comment has no 'Usage: {name} ARG...'")
            return
        words = lines[usage].split()[1:]
        if not words or words[0] != name:
            self.report(number, f"{name}(): its Usage: line doesn't start with its name")
            return
        arguments = [word.strip("[].") for word in words[1:] if word.strip("[].")]
        if len(arguments) < highest:
            self.report(number, f"{name}(): it reads ${highest}, but its Usage: names {len(arguments)} argument(s)")
        if arguments and not (highest or variadic):
            self.report(number, f"{name}(): its Usage: names arguments, but it reads none")
        for argument in arguments:
            if not any(re.match(r"\s+" + re.escape(argument) + r"(\s|$)", line) for line in lines[usage + 1:]):
                self.report(number, f"{name}(): no line for {argument} below its Usage:")

    def check_settings(self):
        """Checks that every setting of a PKGBUILD has a comment right above it.

        A setting is a variable the PKGBUILD sets outside its functions, which makepkg reads, so
        each is explained as a setting in a settings file is (conventions.md, Comments in the
        build's settings files).
        It is needed so that no setting goes unexplained. It runs on every PKGBUILD, after
        check_functions().
        """
        for number, line in enumerate(self.code_lines, 1):
            setting = re.match(r"([A-Za-z_]\w*)\+?=", line)
            if setting and number not in self.function_lines and number - 1 not in self.comment_lines:
                self.report(number, f"no comment right above the setting {setting.group(1)}")


# The class that checks each kind of file, by its name's suffix; a PKGBUILD, which has none, is
# bash.
LANGUAGES = {
    ".c": CSource,
    ".h": CSource,
    ".py": PythonSource,
    ".sh": BashSource,
}


def language(path):
    """Returns the class that checks a file, by its name.

    It is needed so that a folder's files can be told apart, and each checked by its own rules.
    It is used on every file given, and on every file in a folder given.

    Args:
        path: the file's path.

    Returns:
        CSource, PythonSource or BashSource, or None for a file of no language checked here.
    """
    if path.name == "PKGBUILD":
        return BashSource
    return LANGUAGES.get(path.suffix)


def public_names(folders):
    """Returns the names of the functions and extern variables the headers in the folders declare.

    A function or a variable a header declares is public, and its block is in that header, so
    its definition in a .c file needs none. It is needed so that such definitions aren't
    reported. It is used once, on the folders of the C files given, before they are checked.

    Args:
        folders: the folders whose headers are read.

    Returns:
        A set of names.
    """
    names = set()
    for folder in folders:
        for header in folder.glob("*.h"):
            code, _ = mask(header.read_text(encoding="utf-8", errors="replace"))
            names.update(re.findall(r"(\w+)\s*\(", code))
            names.update(re.findall(r"\bextern\b[^;(]*?(\w+)\s*(?:\[[^\]]*\])?\s*;", code))
    return names


def main(arguments):
    """Checks the files and folders given, and prints the findings.

    A folder gives its files of every language checked here, sorted by name, but not its
    subfolders. It is needed as the tool's entry point. It runs once, when the tool is started.

    Args:
        arguments: the command line's arguments, the tool's name apart.

    Returns:
        The exit code: 0 with no findings, 1 with findings, 2 on wrong usage.
    """
    if not arguments:
        print("usage: tools/check_docs.py PATH...", file=sys.stderr)
        return 2
    files = []
    for argument in arguments:
        path = Path(argument)
        if path.is_dir():
            files += sorted(child for child in path.iterdir() if child.is_file() and language(child) is not None)
        elif path.is_file() and language(path) is not None:
            files.append(path)
        elif path.is_file():
            print(f"check_docs.py: {argument}: not a C, Python or bash file", file=sys.stderr)
            return 2
        else:
            print(f"check_docs.py: {argument}: no such file or folder", file=sys.stderr)
            return 2
    public = public_names({path.parent for path in files if language(path) is CSource})
    findings = []
    for path in files:
        kind = language(path)
        source = CSource(path, public) if kind is CSource else kind(path)
        findings += source.check()
    for finding in findings:
        print(finding)
    with_findings = len({finding.split(":")[0] for finding in findings})
    if findings:
        print(f"{len(findings)} finding(s) in {with_findings} of {len(files)} files")
    else:
        print(f"{len(files)} files, no findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
