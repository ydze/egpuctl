# Code conventions

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

These are the rules for writing egpuctl's code and its comments. The helper's sources in `egpuctl/src`, the scripts in `tools/`, `packaging/PKGBUILD`, the C tests in `tests/unit` and `tests/fuzz`, the fake system in `tests/fakesystem`, `tests/testlib.py` and the Python tests, `tests/check_*.py`, follow all of them (under "The tools and the tests"). The tray's own rules for C++ and Qt are in tray.md, under "How it's written".

Most of the rules are checked, as part of `./tools/check.sh`: by the compiler and the analyzers (C1, C3, C5), by clang's `-Wdocumentation` on the Doxygen comments, and by `tools/check_docs.py`. testing.md lists what check_docs.py checks; review covers the rest. An ID such as C2 is a requirement in requirements.md. A new rule goes into this file in the same commit as the code it changes, and into check_docs.py too when a script can check it.

**Files**

- Indent with spaces, four per level, or two in JSON and Markdown. Lines end with LF and have no trailing spaces, and every file ends with a line break (the user's `.editorconfig`).
- Code, comments and texts are plain ASCII. The one exception is the bullet egpuctl prints, U+2022 (`TXT_OUTPUT_BULLET`), which the sources write as `\u2022`, so they stay plain ASCII too.
- Headers declare and `.c` files define. Anything used in one file only is `static`.
- A header's include guard is named after the file: `EGPUCTL_SYSFS_H` for `sysfs.h`.
- A `.c` file includes its own header first. Then come the C library's and the system's headers, then other libraries' (`<pci/pci.h>`), then egpuctl's own. Each group is sorted, with a blank line between groups.

**Names**

- Functions, variables, types and fields are lowercase with underscores (`sysfs_read()`, `enum sysfs_status`). Macros, constants and enumerators are uppercase (`SYSFS_PATH_SIZE`, `SYSFS_OK`).
- A header's public names start with its file's name, `sysfs_` in `sysfs.h`, so a call shows where its function lives. A few don't, such as `unlock_command()` in `run.h`, the `clock_record_` names in `record.h` and `EXIT_` in `exit_codes.h`. A `static` name needs no prefix.
- There are no typedefs: a type is written with its `struct`, `enum` or `union`.
- Texts are named `TXT_…` (under Texts).

**C**

- The code is C23, strict ISO (`-std=c2x`), without GNU extensions. glibc's own functions, such as `memmem()`, come through `_GNU_SOURCE`. Warnings are errors in the dev, sanitize, analyze and fuzz builds. They are not errors in the package's build, so a newer compiler can't break the install (C1).
- A file-scope constant used in one file is `static constexpr`. C23 already gives a `constexpr` internal linkage, but clang-tidy's misc-use-internal-linkage asks for `static`, and that check is worth keeping.
- Every function that can fail is `[[nodiscard]]` and returns a result (C3). An attribute goes on the same line as the declaration it applies to, never on a line of its own.
- No VLAs and no recursion. Buffers have a fixed size, and a truncated string is an error (C2).
- Register offsets and masks are named constants in `pcie_regs.h`, each with its name from the PCIe specification (C4).
- Every file is opened with `O_CLOEXEC`, so no program egpuctl starts inherits it (S4). clang-tidy's `android-cloexec-*` checks this.
- No test hooks: the program has no test code, reads no environment variable and puts no fake root in front of its paths. The tests mount their fakes over the real paths instead (testing.md), so the build the user runs is the build that's tested (S2, S5).
- Writes to stdout and stderr ignore their result on purpose, cast to `(void)`. The journal keeps the record, and a run must finish even when nothing reads its output (R2).
- The body of every `if`, `for` and `while` is in braces, even when it is one line. A function's opening brace goes on a line of its own; every other opening brace ends its line, as in `} else {`.
- The code passes GCC's analyzer, clang-tidy and the sanitizers cleanly (C5). `.clang-tidy` lists the checks, with the reason for each one left out (build.md, under CMakePresets.json).

**Texts** (C6, S2)

- Every text egpuctl shows is a `#define` string literal in `texts.h`, used by its name; the code never spells out a message itself. Because each text is a literal, `-Wformat` checks every placeholder against the values printed with it. The texts are compiled in, never read from a file at run time: a program running as root takes no instructions from files (S2).
- Names: `TXT_HELP…` for help texts and `TXT_…` for the rest. They are grouped by command or by part of the program, and each group is a member group (under Documentation comments).
- No text ends with a line break; the code that prints it adds one.
- How the terminal shows a text (the user's rules, Dec 11): a step's title and a closing text start at column 1 with the bullet and a space, `• `; a message under a step is indented by two, so it lines up with the title; a warning is `  [!] ` and a failure `[X] `, at column 1. In the journal a warning starts with `WARN: ` and a failure with `FAIL: `. output.c adds each of these; a text holds the bullet only at the start of a closing text, which output.c prints as it is.
- Each line of a text starts at column 1, or is indented by two per level: a text's further lines by two, a command or an item under them by four. No line is indented to line up with a word of the line above it; in a help text, an option's description goes on the line below the option, indented by two more.
- The command, action and option names the program matches (`link`, `--lock`, …) aren't texts; they stay in the code.
- Nor is a file's content that prepare compares byte for byte. The block file's text (`HOST_BLOCK_TEXT` in `host.h`), the softdep file's (`HOST_SOFTDEP_TEXT`) and the kernel parameters (`GRUB_PARAMS` in `grub.h`) stay with the code that writes them.
- A help text is at most 80 columns wide; the `cli` test checks each command's help.
- A text changes in two places: in `texts.h`, and in `tests/texts.py`, the tests' copy, under its name without `TXT_`, with a `str.format()` field named for what it holds where texts.h has a conversion. Then `check_harness.py --update` takes the expected files (testing.md).

**Lines**

- A line of code is never wrapped, however long it runs, and a line wrapped earlier is joined again. This holds for a condition, a call's arguments and a function's parameters alike.
- A struct's initializer names its fields, one per line, with a comma after the last, as `BLOCK_FILE` in `blocks.c` does. The same goes for a compound literal and for each row of a table of structs.
- A list of plain values, such as a program's arguments, stays on one line. A table of such lists has one list per line.
- A text of several lines starts on the line after its name: after `#define NAME \` for a macro, after `NAME[] =` for a constant. Each source line holds one line of the text, and every line but the last ends with `\n`; in a macro, every line but the last also ends with `\`. A text of one line stays on the same line as its name.
- Comments wrap at 100 columns and help texts at 80.

**What a comment says: what, why and when**

A comment is written for someone reviewing the code without its history: the user, who reads the comments to review it, or a later session. It answers three questions, in this order:

1. **What?** What the code does, as a caller or a reviewer sees it: its result, and what it changes on the system. How it does it is left to the code and, for a public function, to its `.c` file.
2. **Why?** Why it is needed: what would go wrong without it, or the requirement it meets (C2).
3. **When?** When it is used: the situation it runs in, such as a command or one step of a command. That is not the list of its callers, which changes with the code and which a search finds.

The `@details` of `sysfs_path()` in `sysfs.h` is the model, with one sentence for each question:

> Formats the path into a buffer of SYSFS_PATH_SIZE bytes and reports whether all of it fit. It is needed because a path cut short by its buffer names another file than the one meant, which egpuctl would then read or write as root (C2). It is used to build every path to a device, a module or a record before that path is read, written or looked at.

How each kind of comment answers them:

- A file's block, a function's block, a script's first comment and a settings file's first comment answer all three, in one paragraph. In a Doxygen block that paragraph is the `@details`.
- A shorter comment says what the item is, and also why where its name and its use don't make that plain. Examples are a type's or a constant's `@brief`, a field's line, and the comment above a command in a settings file. A type, constant, macro or variable that needs more gets a `@details`, which answers the rest.
- A `//` comment inside a function answers why. The code next to it shows what it does, and the function's block says when it runs.

check_docs.py checks only that each block is there; review checks that the answers are in it.

egpuctl is the base, so the why is its own: no comment gives the script it replaced as the reason, and no name is taken from it (the user's request, Dec 8). check_docs.py refuses that script's version, "v4", anywhere in a source, and its name, "egpu-linklock", in any comment but as the block file's name, `egpu-linklock.conf`. A text may hold the name: the block file's text, which prepare writes as the laptop has it, does.

**Documentation comments**

The comments in the C sources use Doxygen. `sysfs.h` and `sysfs.c` are the model. clangd shows clang's warnings on them in the editor.

- Every source file starts with a `/** */` block:
  - `@file` with the file's name
  - `@brief`: a sentence or two
  - `@details`: one paragraph that answers the three questions for the file's code: what it does, why it is needed, when it is used
  - `@see` its header or source, if it has one
  - `@author Claude Code (Anthropic)`
  - `@par Reviewer`, with Yuriy Dzera on the line after it
- Every function has a `/** */` block above it:
  - `@brief`: a short line on what the function does
  - `@details`: one paragraph that answers the three questions for the function: what it does, why it is needed, when it is used
  - `@param[in]`, `@param[out]` or `@param[in,out]` for each parameter
  - `@return`, or one `@retval` per outcome, unless it returns nothing
  - `@pre`, `@warning` (for what it changes on the system), `@note` and `@see` where they help

  A public function's block is in its header, above the declaration, and only there. A `static` function's block is in its `.c` file.
- In every block, the `@brief` is at most three lines and every paragraph starts with a tag. Lay a block out as the model does:
  - a blank line between the brief, the details, the parameters, the results and the notes
  - the parameters' names and the `@retval` values in a column, each with its text after it
  - `@p name` for a parameter named in the text
  - a function named with its `()`, so that Doxygen links it
- Every type, constant, macro and file-scope variable has a `/** @brief ... */` above it, with `@details` when it needs more. An include guard and a `static_assert` need none. Every field and enumerator has a `/** ... */` line above it.
- A public variable's block is on its `extern` declaration in the header, as a public function's is.
- Items of one kind, such as the texts in `texts.h`, can share a Doxygen member group instead of a block each. The group is a `/** @name TITLE */` block with a sentence or two on what the items are, then `/** @{ */` before them and `/** @} */` after.
- A header documents the contract, what a caller must know: sizes, NUL termination, what an output holds after a failure, what changes on the system. How the code works goes in the `.c` file.
- A comment goes on its own line, above what it explains, never at the end of a line of code.
- Inside a function, comments are plain `//` and answer why (under "What a comment says").
- A comment names the requirement it meets (C2), or says what would go wrong without the code. History stays in git.

**Comments in the build's settings files**

The three `CMakeLists.txt`, `CMakePresets.json`, `.clang-tidy`, `tests/.clang-tidy`, `.clangd` and `.gitignore` follow the same rules in comments of their own:

- A first comment, which has:
  - a one-line summary
  - one paragraph that answers the three questions: what the file does, why it is needed, when it is read
  - `Author: Claude Code (Anthropic)` and `Reviewer: Yuriy Dzera`, each on a line of its own
- A comment above every command, setting or entry, at most 100 columns wide.
- No command is wrapped. A list of source files has one file per line.
- JSON has no comments, so `CMakePresets.json` gives each preset a `$comment` field. That needs presets version 10, so CMake 3.31 or newer. A `$comment` can't go among `cacheVariables` or `environment`, where CMake would take it for a variable's name.
- A list in `.clang-tidy` is a YAML list, one check per line, so that each check can have its comment.

**The tools and the tests**

The scripts in `tools/` and `packaging/PKGBUILD` follow these rules as far as they fit Python and bash, and so do the tests in `tests/unit` and `tests/fuzz` (step 23), the fake system in `tests/fakesystem` with `tests/testlib.py` (step 24), and the Python tests, `tests/check_*.py` (step 25). What the rules mean for each language is below. `tools/check_docs.py` checks it as it checks the C sources: `./tools/check.sh` runs it on `tools/`, the PKGBUILD, and `tests/` with its folders `unit`, `fuzz` and `fakesystem`.

For both languages:

- Files and Lines are as for C: plain ASCII, no line of code wrapped, comments wrapped at 100 columns. Python's names follow PEP 8: functions, variables and modules lowercase with underscores, classes in CapWords, constants uppercase.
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
