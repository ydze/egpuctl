---
paths:
  - "tests/**"
---

# The tests' code

What the tests' code adds to the other rules of `.claude/rules/`.

- Scratch folders: each one a test or a tool makes goes in /tmp, or in `$TMPDIR` where that is set, is named `egpuctl-…`, and is removed when the test or tool ends.
- At the user's request, a scratch folder never goes in the current folder, which is the build folder under CTest and can be the project folder when a test is run by hand.
- The C tests, in `tests/unit` and `tests/fuzz`: they follow `.claude/rules/c.md`, apart from the clang-tidy checks that `tests/.clang-tidy` turns off, each with its reason.
- Cases: a test's case written as one call of a macro, such as `PARSE()` in `tests/unit/test_args.c`, is a row of a table of cases, and the fields it names as the macro's arguments stay on the call's line, so that each case is one line.
- C allows designators inside parentheses only as a macro's arguments, so check_docs.py can tell them from an initializer's.
