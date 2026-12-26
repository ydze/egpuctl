---
name: step
description: Runs one step of work on egpuctl from agreeing its scope to its commit, for a development step from docs/plan/next.md or a numbered step of other work, such as the docs'. Use it when a step starts, before any change, and when one is checked, shown to the user or committed.
---

# A step

Work is planned and split into steps, each reviewable in one sitting, so it spreads across sessions.

- Development steps: the steps of `docs/plan/next.md`, taken one at a time and in order; each ends with something that builds and runs.
- Other work: numbered steps of its own, in a plan of its own.

## Running one

1. Start: read `docs/state.md` and `docs/plan/next.md`, then agree the step's scope with the user before any change, and, where next.md asks for it, check with them that the step's decision still stands.
2. What it touches: the docs the step needs, found in `docs/index.md` as CLAUDE.md says, each read with Read; of the map itself, only the rows the step changes, by their line numbers.
3. Change: open each file with Read before changing it, so that its rules in `.claude/rules/` load; the docs the change makes untrue change with it.
4. Check: where the step adds or changes a test, a text or what a run does, first `.claude/skills/prove-tests/SKILL.md`; then `./tools/check.sh`, below.
5. Show and commit: the user sees the change, explained as `.claude/rules/user.md` says, and it is committed once they agree, below.
6. Last: a line or two to the user on what the step needed that the brief didn't give, and what it read for nothing; `build/logs/context.log` lists each file the session loaded or read, so the brief can be fixed where it fell short.

## Checked and done

- Checked: a step is checked when `./tools/check.sh` passes.
- The sandbox: the tests can't run inside Claude Code's (`docs/testing/harness.md`), so the user's settings run `./tools/check.sh`, `ctest` and `cmake --workflow` outside it; a test's script run by hand stays inside and fails with `unshare failed`, so one test alone runs as `ctest --preset dev -R '^NAME$'`.
- Nothing reaches the real system before it passes every check in the build folder, and nothing is called ready before it passes the checks on the user's computer (`docs/testing/computer.md`), which `.claude/skills/computer/SKILL.md` runs.
- Warnings: the release build allows compiler warnings, as the package's does (C1), and check.sh doesn't show them, at the user's wish; after it passes, `grep -rn ': warning: ' build/logs` finds any, as a compiler writes `FILE:LINE:COLUMN: warning: …`, and each is fixed.
- Not chosen: check.sh printing the warnings it finds.
- Done: when a step is checked, the user sees what changed, and it is committed once they agree.

## Commits

A step is one commit.

- A development step's commit: titled `Step NN: …`, numbered on from the last tag (`git tag -l 'step-*'`), and tagged `step-NN`, an annotated tag with the same title; these tags mark development steps alone.
- Any other work's commit: numbered in a series of its own, such as `Docs NN: …`, without a tag.
- The message: what the step changed, its decisions, its tests and their counts, its deliberate faults (`docs/testing/check.md`) and its fuzz runs (`git show step-17`).
- Removed facts: a commit that removes facts from the docs lists each in its message, with its reason: outdated, untrue, duplicate or history.
- The command: `git commit` with one `-m` per paragraph, not a heredoc, so the permission rules match it.
- Staging: by name, or `git add -u` and the new files by name; never `git add -A` or `git add .`, as `git status` lists the sandbox's placeholders (`.claude/rules/shell.md`).
