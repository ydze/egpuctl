# Audit batch 13: the tools, the package, the CMake files and the settings files

The last batch of the terminology item (`docs/plan/audit.md`); what these files add to W1 to W119 is beside each of those.

- [x] `tools/check_docs.py`
- [x] `tools/check_brief.py`
- [x] `tools/claude_hooks.py`
- [x] `tools/check.sh`
- [x] `tools/fuzz.sh`
- [x] `tools/package.sh`
- [x] `packaging/PKGBUILD`
- [x] `CMakeLists.txt`
- [x] `egpuctl/CMakeLists.txt`
- [x] `tests/CMakeLists.txt`
- [x] `CMakePresets.json`
- [x] `.clang-tidy`
- [x] `tests/.clang-tidy`
- [x] `.clangd`
- [x] `.claude/settings.json`
- [x] `.editorconfig`
- [x] `.gitignore`

## Clashes

Found in these files, then checked against the rules in `.claude/rules/`, the docs and the tests.

| ID | The clash | Names or meanings, and every place seen | Proposed |
| --- | --- | --- | --- |
| W120 | "brief" | The docs written for Claude Code: CLAUDE.md, `.claude/rules/docs.md`, `check_brief.py`; the `@brief` of a comment: `.claude/rules/doxygen.md`, `.claude/rules/scripts.md`, `check_docs.py` | "the brief" for the docs; `@brief`, written so, for the tag |
| W121 | A bash array over several lines | "table": `.claude/rules/scripts.md`, `docs/testing/check-docs.md`; "list": `BashSource.check_wrapped_lines()` in `check_docs.py`, and the findings it prints | "table", as for Python |
| W122 | What a tool reports as wrong | "finding": `check_docs.py`, `check_brief.py`, the audit, `.clang-tidy`, `docs/build/presets.md`, the line `check.sh` prints for analyze; "problem": the comments of `check.sh` | "finding"; `problems` stays in the tests, for what one check found wrong |
| W123 | How a check that failed is printed | "FAIL": the line of `fail()` in `testlib.py`; "FAILED": its last line, `check.sh`, `package.sh`; `FAIL:` also starts egpuctl's own failure in the journal | "FAILED" in the tests and the tools; `FAIL:` for egpuctl's alone |
| W124 | The folder the project is in | "project folder": `.claude/rules/shell.md`, `.claude/rules/user.md`, `docs/build/layout.md`, all but one of the scripts in `tools/`; "source tree": `.claude/rules/scripts.md`, `fuzz.sh`, which says both | "project folder"; "repository" and "working tree" as git means them |
| W125 | "mask" | The bits a write may change: `pcie.h`, H2, the tests; to hide text from a check: `mask()` in `check_docs.py`, whose comments say "blank", and `masked` in `check_harness.py` | "mask" for the bits; "blank" for the text |
