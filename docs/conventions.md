# Code conventions

These are the rules for writing egpuctl's code and its comments. The helper's sources in `egpuctl/src`, the scripts in `tools/`, `packaging/PKGBUILD`, the C tests in `tests/unit` and `tests/fuzz`, the fake system in `tests/fakesystem`, `tests/testlib.py` and the Python tests, `tests/check_*.py`, follow all of them (under "The tools and the tests"). The tray's own rules for C++ and Qt are in tray.md, under "How it's written".

Most of the rules are checked, as part of `./tools/check.sh`: by the compiler and the analyzers (C1, C3, C5), and by `tools/check_docs.py`. testing.md lists what check_docs.py checks; review covers the rest. An ID such as C2 is a requirement in requirements.md. A new rule goes into this file, or into its topic's file under `docs/conventions/`, in the same commit as the code it changes, and into check_docs.py too when a script can check it.

**The tools and the tests**

The scripts in `tools/` and `packaging/PKGBUILD` follow these rules as far as they fit Python and bash, and so do the tests in `tests/unit` and `tests/fuzz` (step 23), the fake system in `tests/fakesystem` with `tests/testlib.py` (step 24), and the Python tests, `tests/check_*.py` (step 25). What the rules mean for each language is below. `tools/check_docs.py` checks it as it checks the C sources: `./tools/check.sh` runs it on `tools/`, the PKGBUILD, and `tests/` with its folders `unit`, `fuzz` and `fakesystem`.

For both languages:

- `docs/conventions/files.md` and `docs/conventions/lines.md` hold as for C: plain ASCII, no line of code wrapped, comments wrapped at 100 columns. Python's names follow PEP 8: functions, variables and modules lowercase with underscores, classes in CapWords, constants uppercase.
- A script's first comment does what a file block does. In Python it is the docstring; in bash it is the comment after the `#!` line. It starts with a summary of one line, then a blank line, then one paragraph that answers the three questions: what the script does, why it is needed, when it runs. Then come what someone running it needs, such as its usage, its output and its exit codes, and last `Author: Claude Code (Anthropic)` and `Reviewer: Yuriy Dzera`, each on a line of its own. `tools/check_docs.py` and `tools/check.sh` are the models.
- A comment goes on its own line, above what it explains, never at the end of a line of code. Inside a function or a script's body, a `#` comment answers why.

Python (`tools/check_docs.py` is the model):

- Docstrings are in Google style. Every function and method, a nested one too, has a docstring: a summary of one line (the `@brief`), a blank line, one paragraph that answers the three questions (the `@details`), then its sections. `Args:` has an entry `name: text` for each parameter, a method's `self` or `cls` apart, `*args` and `**kwargs` with their stars. `Returns:` is there when the function returns a value, and `Yields:` when it yields; `Raises:` where it helps.
- Every class has a docstring: a summary, a paragraph when the summary isn't enough, and `Attributes:`, with an entry for each name its body assigns and each attribute its methods set on `self`, as every field of a struct has its comment.
- Every name a script assigns at its top level, a constant or a variable, has a `#` comment on the line right above it, as a C constant has its brief.
- No line of code is wrapped: no backslash at a line's end, no line break inside parentheses, brackets or braces. A list, tuple, dict or set can be written as a table instead, as a C struct's initializer is: its opening bracket ends its line, each entry is on a line of its own and ends with a comma, the last one too, and its closing bracket starts a line. A call's arguments, a function's parameters, a subscript and a condition are never a table; they stay on one line. Only a table holds a table: one that goes to a call is a variable first, as a text is, so that the call stays on one line.
- A text of several lines, such as a file a fake system holds, is written as a C text is: string literals in parentheses, the opening one at the end of the line of its name, one line of the text per source line, every one but the last ending with `\n`, and the closing parenthesis at the start of a line, where code can follow it (`) + more`). A text of one line stays on the line of its name. A text is named before it is used: one that goes to a call is a variable first, so that the call stays on one line.
- Python runs isolated, as `python3 -I`, and in the tests and in the tools that run them also with `-B`, so no bytecode lands in the source tree.

bash (`tools/package.sh` is the model):

- Every function has a comment right above it: a summary of one line, a blank line, one paragraph that answers the three questions. A function that reads arguments then has a line `Usage: NAME ARG...`, with optional arguments in brackets, and below it a line for each argument, indented, that starts with its name: the bash form of `@param`.
- No line of code is wrapped: no backslash at a line's end, no line that ends or begins with `&&`, `||` or `|`, no `[[ ]]` test over several lines. An array over several lines is a table, as in Python: its `(` ends its line, each entry is on a line of its own, and its `)` starts a line.
- `packaging/PKGBUILD` is bash without a `#!` line, as makepkg reads it rather than runs it. Its variables are the package's settings, so each has a comment right above it, as in a settings file.

For the tests:

- Every scratch folder a test or a tool makes goes in /tmp (in `$TMPDIR`, where it is set) and is named `egpuctl-…`. It is removed when the test or tool ends. A scratch folder never goes in the current folder, which under CTest is the build folder and by hand can be the project folder (the user's request, Nov 29).
- The C tests follow the C rules above, apart from the clang-tidy checks that `tests/.clang-tidy` turns off, each with its reason.
- A test's case written as one call of a macro, such as `PARSE()` in `tests/unit/test_args.c`, is a row of a table of cases. The fields it names as the macro's arguments stay on the call's line, so that each case is one line. C allows designators inside parentheses only as a macro's arguments, so check_docs.py can tell them from an initializer's.
