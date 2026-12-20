# What comes next

The work to come; the tray's steps are in `docs/plan/tray-steps.md`.
A step leaves this file once it is done, as git holds its account: a development step's tag, `step-NN`, and any other step's commit.

## In order

1. The docs restructure (`docs/restructure.md`).
2. The skills.
3. The audit: it reads every file and samples none, and also takes out the code comments that repeat the docs.

A changelog starts with the first release.

## Development steps to come

From the user's decisions of Dec 19.
Their details were in the notes of that day's audit, which are gone, so each step's scope is agreed with the user when it is planned.

- run.c becomes lock.c.
- The old CLOCKS `p0` and `low`, which `status` still reads from a lock record (`docs/interface/lock-record.md`), go, with interface version 2.
- The alternative style in the printed help.
- The code's wording follows the docs' (`docs/conventions/docs.md`), such as "laptop" and "dry run".
