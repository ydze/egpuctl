# Code requirements (C)

C1 to C6: how egpuctl's code is written and built, and what checks each.

| ID | Requirement | Checked by |
| --- | --- | --- |
| C1 | C23. Warnings are errors in every build but the release one and the PKGBUILD's, so a newer compiler can't break the install | Build |
| C2 | No variable-length arrays and no recursion. Every buffer has a fixed size, and a truncated string is an error | Review, analyzer |
| C3 | Every function that can fail returns a result the caller must use (`[[nodiscard]]`) | Compiler |
| C4 | Register offsets and masks are named constants in one header, each with its name from the PCIe specification | Review |
| C5 | Clean under GCC's analyzer, clang-tidy and the sanitizers in every test scenario; the text parsers survive fuzzing | Analyzers, fuzzing |
| C6 | Every text the program shows lives in texts.h, one named constant each; the code never spells out a message itself | Review; the compiler checks every placeholder |

## How they are met

- C1 to C5: the code's rules for them are in `.claude/rules/c.md`, C6's in `.claude/rules/texts.md`.
- C5: the fuzz targets, and how the tests and `./tools/fuzz.sh` run them, are in `docs/testing/fuzzing.md`.
