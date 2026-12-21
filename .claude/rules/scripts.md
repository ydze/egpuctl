---
paths:
  - "**/*.{py,sh}"
  - "packaging/PKGBUILD"
---

# Python and bash

How the scripts are written: the tools in `tools/`, `packaging/PKGBUILD`, and the tests' scripts in `tests/` and its folders.
They follow the rules of `.claude/rules/` as far as those fit Python and bash; this file says what they mean there.

## For both

- Files and lines: `.claude/rules/files.md` and `.claude/rules/lines.md` hold as for C.
- First comment: a script's first comment does what a C file's block does; in Python it is the docstring, in bash the comment after the `#!` line.
- It starts with a summary of one line, then a blank line, then one paragraph that answers the three questions of `.claude/rules/comments.md`: what the script does, why it is needed, when it runs.
- Then comes what someone running it needs, such as its usage, its output and its exit codes, and last `Author: Claude Code (Anthropic)` and `Reviewer: Yuriy Dzera`, each on a line of its own.
- The models: `tools/check_docs.py` and `tools/check.sh`.

## Python

`tools/check_docs.py` is the model.

- Names: PEP 8; functions, variables and modules lowercase with underscores, classes in CapWords, constants uppercase.
- Docstrings: Google style.
- Every function and method, a nested one too, has a docstring: a summary of one line (the `@brief`), a blank line, one paragraph that answers the three questions (the `@details`), then its sections.
- `Args:` has an entry `name: text` for each parameter, a method's `self` or `cls` apart, `*args` and `**kwargs` with their stars.
- `Returns:` is there when the function returns a value, and `Yields:` when it yields; `Raises:` where it helps.
- Every class has a docstring: a summary, a paragraph when the summary isn't enough, and `Attributes:`, with an entry for each name its body assigns and each attribute its methods set on `self`, as every field of a struct has its comment.
- Every name a script assigns at its top level, a constant or a variable, has a `#` comment on the line right above it, as a C constant has its brief.
- Lines: no line of code is wrapped: no backslash at a line's end, no line break inside parentheses, brackets or braces.
- Tables: a list, tuple, dict or set can be written as a table instead, as a C struct's initializer is: its opening bracket ends its line, each entry is on a line of its own and ends with a comma, the last one too, and its closing bracket starts a line.
- A call's arguments, a function's parameters, a subscript and a condition are never a table; they stay on one line.
- Only a table holds a table: one that goes to a call is a variable first, as a text is, so that the call stays on one line.
- Texts: a text of several lines, such as a file a fake system holds, is written as a C text is: string literals in parentheses, the opening one at the end of the line of its name, one line of the text per source line, every one but the last ending with `\n`, and the closing parenthesis at the start of a line, where code can follow it (`) + more`).
- A text of one line stays on the line of its name.
- A text is named before it is used: one that goes to a call is a variable first, so that the call stays on one line.
- Running: isolated, as `python3 -I`, and in the tests and in the tools that run them also with `-B`, so no bytecode lands in the source tree.

## bash

`tools/package.sh` is the model.

- Every function has a comment right above it: a summary of one line, a blank line, one paragraph that answers the three questions.
- A function that reads arguments then has a line `Usage: NAME ARG...`, with optional arguments in brackets, and below it a line for each argument, indented, that starts with its name: the bash form of `@param`.
- Lines: no line of code is wrapped: no backslash at a line's end, no line that ends or begins with `&&`, `||` or `|`, no `[[ ]]` test over several lines.
- Arrays: one over several lines is a table, as in Python: its `(` ends its line, each entry is on a line of its own, and its `)` starts a line.
- `packaging/PKGBUILD` is bash without a `#!` line, as makepkg reads it rather than runs it.
- Its variables are the package's settings, so each has a comment right above it, as in a settings file (`.claude/rules/settings-files.md`).
