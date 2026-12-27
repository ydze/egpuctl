#!/usr/bin/env python3
"""Claude Code's hooks for egpuctl: the shell rules enforced, and what a session loads logged.

Claude Code runs it, as .claude/settings.json sets up, with the event as JSON on stdin. In the
shell mode, before every Bash command, it refuses a command that breaks the rules of
.claude/rules/shell.md: several commands in one call, a variable or a substitution, a loop, a
here-document, a redirect into a file other than /dev/null, or a cd away from the project folder.
In the log mode, it appends a line to build/logs/context.log for every instruction file Claude Code
loads and every file the Read tool reads. It is needed because the user's permission rules match
a command by its text, and a rule read at a session's start slips when the session moves fast,
while a hook sees every command; and because what a session loaded and read shows whether the
brief gives each task what it needs, and no more. It runs on every Bash command, every
instruction file loaded and every Read.

Usage: python3 -I tools/claude_hooks.py shell|log

In the shell mode, it answers a command that breaks a rule with JSON on stdout that makes Claude
Code refuse it, and whose reason, a sentence per rule broken, Claude Code shows Claude; for any
other command it prints nothing. The log mode prints nothing. Both exit with 0, and a wrong mode
with 1. The tool never refuses by its exit code, as 2 would, because Python also exits with 2 when
it can't open the script, which would refuse every command; .claude/settings.json turns any failure
into 1, which Claude Code shows without refusing anything.

Author: Claude Code (Anthropic)
Reviewer: Yuriy Dzera
"""
import json
import re
import shlex
import sys
import time
from pathlib import Path

# The project folder, whatever folder Claude Code starts the tool in.
ROOT = Path(__file__).resolve().parent.parent

# The log of what each session loads and reads, in the build folder, which git leaves out.
LOG = ROOT / "build" / "logs" / "context.log"

# What each rule of .claude/rules/shell.md says when a command breaks it, by the rule's name.
RULES = {
    "chain": "several commands in one call, joined by ;, &&, ||, & or a line break: one command per Bash call, independent ones side by side",
    "variable": "a variable, an assignment or a substitution ($, backquotes): none; logic that needs one goes in a script in the repository",
    "loop": "a loop: logic that needs one goes in a script in the repository, run as one command",
    "heredoc": "a here-document: the Write tool for a file, and one -m per paragraph for a commit",
    "redirect": "a redirect into a file: the Write tool for a scratch file; only 2>&1, >&2 and /dev/null are let through",
    "cd": "a cd: commands run from the project folder and name their files by path, such as git -C",
}

# The character after a $ that makes bash expand it: a name, a digit, a brace, a parenthesis or a
# special parameter; a $ before anything else, such as the end of a grep pattern, stays itself.
EXPANSION = re.compile(r"[A-Za-z0-9_{(@*#?$!-]")

# A redirect that writes no file: a copy of a stream, such as 2>&1, its closing, or /dev/null.
HARMLESS_REDIRECT = re.compile(r">>?\s*(?:&[0-9-]|/dev/null(?![\w./-]))")

# A word that assigns a shell variable, such as NAME=value before a command.
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")

# The words that start a loop in bash.
LOOPS = {"for", "while", "until", "select"}

# The words that end one command and start the next, as shlex splits them.
SEPARATORS = {"|", "||", "&&", ";", "&", "|&", ";;"}


def broken_rules(command):
    """Returns the rules of .claude/rules/shell.md that a Bash command breaks, by name.

    Reads the command as bash does, its quotes and backslashes included, so that a sign the quotes
    make plain text, such as a semicolon in a grep pattern, breaks no rule; then looks at the word
    that starts each command of a pipe. It is needed so that the shell mode refuses the commands the
    rules forbid, and no other. It is used by main() on every Bash command.

    Args:
        command: the command's text, as Claude sent it.

    Returns:
        The names of the rules it breaks, keys of RULES, in RULES' order.
    """
    found = set()
    quote = None
    index = 0
    while index < len(command):
        char = command[index]
        following = command[index + 1:index + 2]
        if quote == "'":
            if char == "'":
                quote = None
        elif char == "\\":
            index += 1
        elif quote == '"':
            if char == '"':
                quote = None
            elif char == "`" or (char == "$" and EXPANSION.match(following)):
                found.add("variable")
        elif char in "'\"":
            quote = char
        elif char in ";\n" or (char in "&|" and following == char):
            found.add("chain")
            if following == char:
                index += 1
        elif char == "&" and command[index - 1:index] != ">" and following != ">":
            found.add("chain")
        elif char == "`" or (char == "$" and EXPANSION.match(following)):
            found.add("variable")
        elif char == "<" and following == "<":
            found.add("heredoc")
            index += 1
        elif char == ">":
            if not HARMLESS_REDIRECT.match(command, index):
                found.add("redirect")
            if following == ">":
                index += 1
        index += 1
    for word, argument in command_words(command):
        if word in LOOPS:
            found.add("loop")
        elif ASSIGNMENT.match(word):
            found.add("variable")
        elif word == "cd" and argument != str(ROOT):
            found.add("cd")
    return [name for name in RULES if name in found]


def command_words(command):
    """Returns the word that starts each command of a Bash command line, with the word after it.

    Splits the line into words as bash does, with shlex, and takes the first word and each word
    after a pipe or another separator. It is needed because a loop, an assignment and a cd show
    in a command's first word alone, as "for" inside a quoted message or a grep pattern is no
    loop. It is used by broken_rules() on every Bash command.

    Args:
        command: the command's text, as Claude sent it.

    Returns:
        A list of (word, argument) pairs, the argument "" where the word is the last; empty when
        the line's quotes don't close, which bash refuses anyway.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return []
    starts = [0, *(index + 1 for index, word in enumerate(words) if word in SEPARATORS)]
    return [(words[start], words[start + 1] if start + 1 < len(words) else "") for start in starts if start < len(words)]


def log_line(event):
    """Returns the line the log mode writes for one event, or None for an event it doesn't log.

    An instruction file loaded gives its path, why it loaded and, for a file loaded on demand,
    the file whose opening loaded it; a Read gives the file's path, with "part" where it asked for
    only some of its lines. Paths in the project folder are written relative to it. It is needed so
    that a session's log shows what entered its context through the brief and the Read tool, apart
    from the skills, which Claude Code loads without either event. It is used by main() in the log
    mode.

    Args:
        event: the event's JSON, as Claude Code sent it, decoded.

    Returns:
        The line, without its line break, or None.
    """
    session = event.get("session_id", "")[:8]
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    if event.get("hook_event_name") == "InstructionsLoaded":
        line = f"{stamp} {session} loaded {event.get('load_reason', '')} {relative(event.get('file_path', ''))}"
        trigger = event.get("trigger_file_path")
        return f"{line} <- {relative(trigger)}" if trigger else line
    if event.get("tool_name") == "Read":
        arguments = event.get("tool_input", {})
        part = " part" if "offset" in arguments or "limit" in arguments else ""
        return f"{stamp} {session} read {relative(arguments.get('file_path', ''))}{part}"
    return None


def relative(path):
    """Returns a path relative to the project folder, or as it is when it lies outside.

    It is needed so that the log stays short and reads the same on any machine. It is used by
    log_line() on every path it writes.

    Args:
        path: an absolute path, as Claude Code gives it.

    Returns:
        The path, as a string.
    """
    try:
        return Path(path).relative_to(ROOT).as_posix()
    except ValueError:
        return path


def main():
    """Runs the hook mode its argument names on the event on stdin.

    In the shell mode, refuses a Bash command that breaks the shell rules, with a sentence per
    rule; in the log mode, appends the event's line to LOG. It is needed so that one tool serves
    both kinds of hook. It runs when Claude Code starts the tool.

    Returns:
        The exit code: 1 for a wrong mode, 0 otherwise.
    """
    mode = sys.argv[1] if len(sys.argv) == 2 else ""
    if mode not in ("shell", "log"):
        print("Usage: python3 -I tools/claude_hooks.py shell|log", file=sys.stderr)
        return 1
    event = json.load(sys.stdin)
    if mode == "shell":
        broken = broken_rules(event.get("tool_input", {}).get("command", ""))
        if broken:
            reason = " ".join(f"Refused by .claude/rules/shell.md: {RULES[name]}." for name in broken)
            answer = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}
            print(json.dumps(answer))
        return 0
    line = log_line(event)
    if line is not None:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
