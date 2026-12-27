---
paths:
  - "egpuctl/**"
  - "tests/**"
  - "tools/**"
  - "packaging/**"
  - "**/CMakeLists.txt"
  - "CMakePresets.json"
  - "**/.clang-tidy"
  - ".clangd"
  - ".gitignore"
---

# Comments

What a comment says, in every source: the C sources, the tools and the tests, and the build's settings files.
Their forms are in `.claude/rules/doxygen.md` for C, `.claude/rules/settings-files.md` for the settings files, and `.claude/rules/scripts.md` for Python and bash.

## What, why and when

A comment is written for someone reviewing the code without its history: the user, who reads the comments to review it, or a later session.
It answers three questions, in this order:

1. What: what the code does, as a caller or a reviewer sees it: its result, and what it changes on the system; how it does it is left to the code and, for a public function, to its `.c` file.
2. Why: why it is needed: what would go wrong without it, or the requirement it meets, by its ID, such as C2 (`docs/requirements/code.md`).
3. When: the situation it is used in, such as a command or one step of a command; not the list of its callers, which changes with the code and which a search finds.

What a file under `docs/` already says, a comment doesn't retell: it gives the requirement's ID or the file's path.

The model is the `@details` of `sysfs_path()` in `egpuctl/src/sysfs.h`, with one sentence for each question.

## Each kind of comment

- A whole block: a file's block, a function's block, a script's first comment and a settings file's first comment answer all three, in one paragraph, which in a Doxygen block is the `@details`.
- A short comment: a type's or a constant's `@brief`, a field's line, the comment above a command in a settings file; it says what the item is, and also why where its name and its use don't make that plain.
- More: a type, constant, macro or variable that needs more gets a `@details`, which answers the rest.
- Inside a function or a script's body: a `//` or `#` comment answers why, as the code next to it shows what it does, and the function's block or the script's first comment says when it runs.
- Place: a comment goes on its own line, above what it explains, never at the end of a line of code.
- History: a comment holds none; it stays in git.
- Words: those of the table in `.claude/rules/docs.md`, in names too, such as "plan" and "the reference"; check_docs.py refuses the words they replace.
- Checks: `tools/check_docs.py` checks only that each block is there with its parts; review checks that the answers are in it.

## The script it replaced

At the user's request, every reason a comment gives is egpuctl's own: none gives the script it replaced as the reason, and no name is taken from that script.
check_docs.py refuses that script's version, "v4", and its name, "egpu-linklock", anywhere in a source: in code, texts and comments alike.
The files prepare writes have names and texts of egpuctl's own.
