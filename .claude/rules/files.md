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

# Source files

How every source file is written, whatever its language.

- Indentation: spaces, four per level, or two in JSON and Markdown.
- Line ends: LF, no trailing spaces, and a line break at the end of every file.
- The user's `.editorconfig` sets both for the editor.
- Characters: code, comments and texts are plain ASCII.
- The one exception is the bullet egpuctl prints, U+2022 (`TXT_OUTPUT_BULLET`), which the sources write as `\u2022`, so they stay plain ASCII too.

## C

- Headers declare and `.c` files define; anything used in one file only is `static`.
- A header's include guard is named after the file: `EGPUCTL_SYSFS_H` for `sysfs.h`.
- A `.c` file includes its own header first; then the C library's and the system's headers, then other libraries', such as `<pci/pci.h>`, then egpuctl's own.
- Each group of includes is sorted, with a blank line between groups.
