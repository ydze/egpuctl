# check.sh and the analysis

What `./tools/check.sh` runs, the sanitizers and the analyzers among it, and the deliberate faults a step adds.

## ./tools/check.sh

- It runs every check a step must pass (`.claude/skills/step/SKILL.md`), in this order:
    1. `tools/check_docs.py` (`docs/testing/check-docs.md`) on `egpuctl/src`, `tools/`, `packaging/PKGBUILD`, `tests/` (`testlib.py`, `texts.py` and the checks), `tests/unit`, `tests/fuzz` and `tests/fakesystem`.
    2. `tools/check_brief.py` on the brief: CLAUDE.md, `docs/`, `.claude/rules/` and `.claude/skills/` (`.claude/rules/docs.md`).
    3. The analyze build, from clean.
    4. The dev, sanitize and release presets: each configured and built, one after another, then every test on the three builds at the same time.
- Logs go to `build/logs/`; it prints a line for each check as it finishes, those of the three presets in this order, and a last one that sums up.
- Time: about 75 s when little needs building, 60 s of it the tests (`docs/testing/parallel.md`).
- Not chosen: a way to run only some of the checks, as a step needs them all, and `ctest` runs one test alone.

## Sanitizers and analyzers

How each preset sets them up is in `docs/build/presets.md`, and the checks the analyzers take in `docs/build/analysis.md`.

- Sanitizers: every test also runs under AddressSanitizer and UBSan, through the `sanitize` preset.
- Static analysis: GCC's analyzer and clang-tidy on every source, the tests' included, in the analyze preset, with clang's `-Wdocumentation` warnings on the Doxygen comments; clang's warnings on every source but `tests/fuzz/replay.c`, as errors, in the fuzz preset; and on the tray, once it is built, clang-tidy and clazy.

## Deliberate faults

- A step checks that its tests catch what they are for by breaking the code on purpose, each fault in a scratch copy, and seeing the tests written for it fail (`.claude/skills/prove-tests/SKILL.md`).
- Only a step that adds a test, or changes what one checks, needs them.
- The commit message lists them, or says that the step had none, as for a step that only renames.
