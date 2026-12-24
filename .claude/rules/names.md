---
paths:
  - "**/*.{c,h}"
---

# Names

How the C code names things.

- Functions, variables, types and fields: lowercase with underscores, such as `sysfs_read()` and `enum sysfs_status`.
- Macros, constants and enumerators: uppercase, such as `SYSFS_PATH_SIZE` and `SYSFS_OK`.
- Texts: `TXT_HELP…` for help texts, `TXT_…` for the rest.
- A header's public names start with its file's name, `sysfs_` in `sysfs.h`, so a call shows where its function lives.
- A few don't, such as `unlock_command()` in `lock.h`, the `clock_record_` names in `record.h` and `EXIT_` in `exit_codes.h`; a `static` name needs no prefix.
- No typedefs: a type is written with its `struct`, `enum` or `union`.
