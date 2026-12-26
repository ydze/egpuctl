---
name: prove-tests
description: Proves that a step's tests catch what they are for, with deliberate faults in scratch copies, and takes the harness's expected files after a change to a text or to what a run does. Use it when a step adds a test, changes what one checks, changes a text in texts.h, or makes the harness differ from tests/expected/.
---

# Proving a step's tests

When a step needs faults is in `docs/testing/check.md`; what an expected file holds and what each option takes, in `docs/testing/harness.md`.

## Deliberate faults

One fault per scratch copy, so that no fault hides another and the copies build and run side by side.

1. Choose: for each new or changed check, a likely mistake in the line it guards, such as a wrong mask, a write left out, a wait cut short or a limit off by one.
2. Copy, for each fault: `mkdir -p build/faults/NAME`, then `cp -r CMakeLists.txt CMakePresets.json egpuctl tests build/faults/NAME/`; the copy has the step's uncommitted changes, as a git worktree wouldn't.
3. Break the copy alone; `diff -r egpuctl build/faults/NAME/egpuctl` shows the fault and nothing else.
4. Build: `cmake -S build/faults/NAME --preset dev -DEGPUCTL_WERROR=OFF`, as a fault can leave a warning behind, then `cmake --build build/faults/NAME/build/dev`.
5. Run the tests that should catch it, and one that shouldn't: `ctest --test-dir build/faults/NAME/build/dev -R '^(harness|args)$'`; their whole output is in `Testing/Temporary/LastTest.log` of that build folder.
6. Read why each check failed: it counts only where it failed for the fault, not for a build that broke or a test that couldn't start.
7. A fault no test catches means that a test is missing: the test is written, and the fault tried again, not swapped for an easier one.
8. End: `rm -r build/faults`, and `git diff` shows the step's change alone.

- A rule of `tools/check_docs.py` or `tools/check_brief.py`: the fault is a scratch file, or a copy of the brief, that breaks it.
- Not chosen: the fault in the working tree, put back afterwards, as one forgotten goes into the commit.

## The expected files

1. See the difference first: `ctest --preset dev -R '^harness$'`; each check that differs says which option would take it.
2. Judge each difference by the step: one it didn't mean is a bug, and the code is fixed, not the file.
3. A text: `--update`, which refuses anything more; where it refuses, step 2 again; `--update-all` only where the one other difference is the same text in the lock record, which holds a failure's message.
4. What a run does, a new check or one that is gone: `--update-all`, once every difference is judged right.
5. The command: `python3 -I -B tests/check_harness.py build/dev/egpuctl/egpuctl --update`, on a build of the step's code. The user's settings don't run it outside the sandbox as they do ctest, so Claude Code asks for that for this one command, and says first that it writes in `tests/expected/` alone and that `git restore tests/expected` undoes it.
6. Afterwards: `git diff --stat tests/expected`, and one file of each kind of change read whole; the message says how many files changed, and what in them.

## In the commit's message

Each fault in a line, with the tests that failed and their number of checks, and any fault that led to a new test.
