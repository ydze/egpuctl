---
name: audit
description: Runs the audit of egpuctl's repository over several sessions, a batch of whole files in each, with its list and findings kept in git. Use it when the audit or one of its parts, practices, linters or correctness, starts, goes on or ends, and when a finding of it is to be fixed.
---

# The audit

Its three parts, and what each looks for, are in `docs/plan/next.md`; they run one after the other.
The repository is several times what one context holds, so a session takes one batch, and nothing the audit knows stays only in a session.

## Its files

They are in `docs/plan/`, each with its row in `docs/index.md`, and go once the audit no longer needs them.

- `audit.md`: the part in progress, what it looks for, and a row per batch: what it covers, such as a folder or `lock.*` in one, its size and whether it is done.
- `audit-NN.md`: batch NN's files, one per line, each ticked off once read, and its findings still open; it goes once none is.

## Starting a part

1. With the user: what the part looks for, item by item, as the plan's words for it are short; for the linters, also each package and tool by name, what it is for, what it installs and how to remove it again.
2. The list: every file of `git ls-files`, `tests/expected/` and the docs among them, is in one batch; none is left out unless the user says so, and then `audit.md` says it.
3. The batches: files that explain each other go together, a source with its header, its unit test, its fuzz target and its docs. A batch is up to about 200 KB, and the first one shows whether that is too much.
4. The user agrees the list, and it is committed before the first batch.

## A batch, in one session

1. Read `audit.md`, and the rules and requirements the part checks against.
2. Read each file whole, with Read, so that its rules load: a long one in parts, by `offset` and `limit`, up to its last line. A search finds where to look twice; it never stands for reading.
3. Write down a file's findings before opening the next, as the context can be summarized at any time, and tick the file off, with findings or without.
4. Change nothing else: a fix made while reading is reviewed by nobody and breaks the reading of the files after it.
5. A session that ends early ticks off only the files read whole; the rest stay in the batch.

One finding doesn't wait for the batch's end: anything that could reset the computer, keep it from booting or let egpuctl run what it shouldn't (`docs/requirements/hardware.md`, `docs/requirements/security.md`) is told to the user at once.

## A finding

- Where: the file and the function or heading, as line numbers move.
- What is wrong, and against what: the rule, the requirement's ID or the doc's sentence.
- How it is known: seen in the code, shown by a test on the fake system, or only suspected; a suspicion is checked before the batch ends, or stays marked as one.
- The fix it proposes, in a line.
- The same finding in many files: one entry, with all its places.

## Ending a batch, and the fixes

1. The user sees the findings, the most serious first, and says of each: fix, leave, or later.
2. Leave: the reason goes where the topic's settled decisions are, as a "Not chosen" line, so the next audit doesn't find it again.
3. Later: a line in `docs/plan/next.md`.
4. The batch is committed as a step of its own, `Audit NN: …`.
5. The fixes are steps after it (`.claude/skills/step/SKILL.md`): findings that change the same thing go together, and a change to code is a development step. Each fix takes its finding out of `audit-NN.md` in the same commit.
6. A file a fix has changed is read again only where the part isn't done with it.

## Ending a part

Every file is ticked, and every finding is fixed, left or later; then the next part starts with a list of its own, as the files have changed.
