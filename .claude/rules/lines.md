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

# Lines

How code, texts and comments are laid out on lines.

- A line of code is never wrapped, however long it runs, and a line wrapped earlier is joined again: a condition, a call's arguments and a function's parameters alike.
- A struct's initializer names its fields, one per line, with a comma after the last, as `BLOCK_FILE` in `egpuctl/src/blocks.c` does; so do a compound literal and each row of a table of structs.
- A list of plain values, such as a program's arguments, stays on one line; a table of such lists has one list per line.
- A text of several lines starts on the line after its name: after `#define NAME \` for a macro, after `NAME[] =` for a constant.
- Each source line holds one line of the text, and every line but the last ends with `\n`; in a macro, every line but the last also ends with `\`.
- A text of one line stays on the same line as its name.
- Comments wrap at 100 columns.
