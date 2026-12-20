# Steps

Work is planned as many small steps, each reviewable in one sitting, so it spreads across sessions.

- Development steps: the steps of `docs/plan/next.md`, taken one at a time and in order; each ends with something that builds and runs.
- Other work, such as the docs restructure: numbered steps of its own, in a plan of its own.
- Checked: a step is checked when `./tools/check.sh` passes.
- Nothing reaches the real system before it passes every check in the build folder, and nothing is called ready before it passes the checks on the user's computer (`docs/testing/computer.md`).
- Warnings: the release build allows compiler warnings, as the package's does (C1), and check.sh doesn't show them, at the user's wish; after it passes, `grep -rn ': warning: ' build/logs` finds any, as a compiler writes `FILE:LINE:COLUMN: warning: …`, and each is fixed.
- Not chosen: check.sh printing the warnings it finds.
- Done: when a step is checked, the user sees what changed, and it is committed once they agree.

## Commits

A step is one commit.

- A development step's commit: titled `Step NN: …`, numbered on from the last tag (`git tag -l 'step-*'`), and tagged `step-NN`, an annotated tag with the same title; these tags mark development steps alone.
- Any other work's commit: numbered in a series of its own, such as `Docs NN: …`, without a tag.
- The message: what the step changed, its decisions, its tests and their counts, its deliberate faults and its fuzz runs (`git show step-17`).
- Removed facts: a commit that removes facts from the docs lists each in its message, with its reason: outdated, untrue, duplicate or history.
- The command: `git commit` with one `-m` per paragraph, not a heredoc, so the permission rules match it.
- Staging: by name, or `git add -u` and the new files by name; never `git add -A` or `git add .`, as `git status` lists the sandbox's placeholders (`docs/workflow/shell.md`).
