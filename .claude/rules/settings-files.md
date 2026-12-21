---
paths:
  - "**/CMakeLists.txt"
  - "CMakePresets.json"
  - "**/.clang-tidy"
  - ".clangd"
  - ".gitignore"
---

# Comments in the build's settings files

The three `CMakeLists.txt`, `CMakePresets.json`, `.clang-tidy`, `tests/.clang-tidy`, `.clangd` and `.gitignore` follow the rules of `.claude/rules/comments.md` in comments of their own.

- First comment: a one-line summary; one paragraph that answers the three questions, what the file does, why it is needed and when it is read; then `Author: Claude Code (Anthropic)` and `Reviewer: Yuriy Dzera`, each on a line of its own.
- Every command, setting or entry: a comment above it.
- Lines: `.claude/rules/lines.md` holds for them, but a list of source files has one file per line.
- `CMakePresets.json`: JSON has no comments, so each preset has a `$comment` field, which needs presets version 10, so CMake 3.31 or newer.
- A `$comment` can't go among `cacheVariables` or `environment`, where CMake would take it for a variable's name.
- `.clang-tidy`: a list is a YAML list, one check per line, so that each check can have its comment.
