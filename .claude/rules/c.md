---
paths:
  - "**/*.{c,h}"
---

# C

How egpuctl's C code is written, beyond its files, names and lines.
An ID, such as C2, is a requirement, in its letter's file under `docs/requirements/`, such as `docs/requirements/code.md`.

- Standard: C23, strict ISO (`-std=c2x`), without GNU extensions; glibc's own functions, such as `memmem()`, come through `_GNU_SOURCE`.
- Warnings: errors in the dev, sanitize, analyze and fuzz builds; not in the package's build, so a newer compiler can't break the install (C1).
- Analysis: the code passes GCC's analyzer, clang-tidy and the sanitizers cleanly (C5).
- `.clang-tidy` lists the checks, with the reason for each one left out (`docs/build/analysis.md`).
- Constants: a file-scope constant used in one file is `static constexpr`: C23 gives a `constexpr` internal linkage without `static`, but clang-tidy's misc-use-internal-linkage, a check worth keeping, asks for it.
- Registers: their offsets and masks are named constants in `egpuctl/src/pcie_regs.h`, each with its name from the PCIe specification (C4).
- Results: every function that can fail is `[[nodiscard]]` and returns a result (C3).
- Attributes: on the same line as the declaration they apply to, never on a line of their own.
- Memory: no VLAs and no recursion; buffers have a fixed size, and a truncated string is an error (C2).
- Files: each is opened with `O_CLOEXEC`, so no program egpuctl starts inherits it (S4); clang-tidy's `android-cloexec-*` checks it.
- Test hooks: none; the program has no test code, reads no environment variable and puts no fake root in front of its paths (S2, S5).
- The tests mount their fakes over the real paths instead (`docs/testing/fakesystem.md`), so the build the user runs is the build that's tested.
- stdout and stderr: the result of a write is ignored on purpose, with a cast to `(void)`, as the journal keeps the record, and a run must finish even when nothing reads its output (R2).
- Braces: the body of every `if`, `for` and `while` is in braces, even when it is one line.
- A function's opening brace goes on a line of its own; every other opening brace ends its line, as in `} else {`.
