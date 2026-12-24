# What comes next

The work to come; the tray's steps are in `docs/plan/tray-steps.md`.
A step leaves this file once it is done, as git holds its account: a development step's tag, `step-NN`, and any other step's commit.

## In order

1. The brief, fixed from its trial, step 32, whose commit says what the brief missed and what was read for nothing; more skills are written only after that.
2. The audit, in three parts; each reads every file, samples none, and its notes say which files it covered:
    1. Practices: comments' what, why and when, tables in comments, long comments, terminology, English, assumptions that hold on one machine alone, structure; it also takes out the code comments that repeat the docs.
    2. Linters: they need packages the user installs and a Python venv in /tmp, so it starts only with the user's OK.
    3. Correctness, against the requirements (`docs/requirements/`).

A changelog starts with the first release.

## Development steps to come

From the user's decisions of Dec 19.
Their details were in the notes of that day's audit, which are gone, so when a step is planned the user confirms that its decision still stands, and agrees its scope.

- The lock's texts, `TXT_RUN_…` in texts.h and `RUN_…` in the tests' copy, become `TXT_LOCK_…` and `LOCK_…`, as `lock.c` and `TXT_UNLOCK_…` are named; from the user's decision of Dec 24, and next.
- The old CLOCKS `p0` and `low`, which `status` still reads from a lock record (`docs/interface/lock-record.md`), go, with interface version 2.
- The alternative style in the printed help.
- The code's wording follows the docs' (`.claude/rules/docs.md`), such as "laptop" and "dry run".
