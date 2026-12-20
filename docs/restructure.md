# Docs restructure

Makes CLAUDE.md and docs/ cheap to read: many small files, each fact in one place, current state only.
Then each session reads only what its work needs, and an audit of the whole repository fits in one context.
The docs and CLAUDE.md are written for Claude Code; the user reviews them.
Each step is one commit, `Docs NN: …`, without a tag, made once the user agrees.
This file goes in step 56.

## How a step runs

1. Read the step's source text and the files it joins.
2. Write the new files to the rules below: move the text, remove duplicates, tighten the wording.
3. Cut the moved text from its source; delete a source file once it is empty.
4. Update the map (DESIGN.md's until step 10, then docs/index.md) and every reference to the moved text in code, tests, tools and docs.
5. Run the fact check (from step 3 on) and `./tools/check.sh`.
6. Show the user the new files and the drop list: each removed fact, with its reason (outdated, untrue, duplicate or history).
7. Commit once the user agrees, with the drop list in the message, and tick the step here.

The reason behind a rule is a fact: it is never dropped to save words.
No fact is in two places at any time: a move cuts and pastes in one commit.
Text still in an old file stays valid until its step moves it.

## Rules it puts in place

The decisions of Dec 20 become rules, each where it belongs, so later work keeps the docs clean.
A row goes once its step has written the rule.

| Rule | Goes to | Step |
| --- | --- | --- |
| The docs and CLAUDE.md are for Claude Code, written for its reading; the user reviews them | conventions/docs.md | 4 |
| One topic per file, complete on its own: about 4 KB, split above 8 KB, named for what it holds | conventions/docs.md | 4 |
| Every file is in docs/index.md's map, with when to read it | conventions/docs.md | 4 |
| One sentence per line | conventions/docs.md | 4 |
| Items that share fields go in a table; items with one field in a bullet list | conventions/docs.md | 4 |
| Short: the fewest words that keep every fact and its reason; no roundabout explanation | conventions/docs.md | 4 |
| Each fact in one place; elsewhere, a link to it | conventions/docs.md | 4 |
| Current state only: history goes in commit messages, and a date only where the date is the fact | conventions/docs.md | 4 |
| Text that a change makes outdated or untrue goes in that change | conventions/docs.md | 4 |
| A settled decision lives in its topic's file, with the alternative it beat; decisions.md holds only open questions | conventions/docs.md | 4 |
| The rules a program can check, `./tools/check.sh` checks | the docs checker | 5 |
| Work is planned as many small steps, each reviewable in one sitting, so it spreads across sessions | docs/workflow/ | 6 |
| A commit that removes facts lists each, with its reason, in its message | docs/workflow/ | 6 |
| Work outside the development plan gets numbered commits of its own, without tags; `step-NN` tags mark development steps alone | docs/workflow/ | 6 |
| CLAUDE.md holds what is built and why, the hard rules and the pointer to docs/index.md, nothing else | CLAUDE.md | 10 |
| After this restructure come the skills, then the audit, which reads every file and samples none; a changelog starts with the first release | docs/plan/ | 16 |
| Project rules and facts live in CLAUDE.md and docs/, never in Claude Code's memory | Claude Code's memory | 57 |

## Open questions

1. Do the user's decisions of Dec 19 stand? "laptop" becomes computer, host or reference, by its meaning; "plan", not "dry run"; run.c becomes lock.c; the old p0 and low clocks go, with interface version 2; the alternative style in the printed help. The first two change the docs' wording from step 4 on; the code would follow in a development step.
2. Where a doc quotes a message that texts.h holds, does the doc say what the message means and when it shows, and name its macro, with the exact text in texts.h alone? That changes "the docs define the messages".
3. Code comments that repeat the docs: are they left for the audit?

## Steps

A step names its source and the folder its text goes to; the files get their names when the text is read.

**A. Preparation**

- [x] 1. This plan; CHANGELOG.md deleted, with its install rule, its entry in the package check and every mention.
- [ ] 2. Inventory: every reference into docs/ from code, tests, tools, the PKGBUILD, the README and the docs (paths, "under X", requirement IDs), and what check_docs.py checks of them; the result goes here.
- [ ] 3. Fact check, `tools/docs_moved.py`, until step 56: lists each identifier of an old text (code span, ID, path, number) that is in neither the new files nor the drop list.

**B. The launch point: DESIGN.md**

- [ ] 4. `docs/conventions/docs.md`, the writing rules (above); `docs/index.md`, the map.
- [ ] 5. The docs checker, run by `./tools/check.sh`: map and files agree, the size limit, no history phrases ("since step N", "until step N"), links resolve, no sentence in two files; the old files exempt until they go.
- [ ] 6. How to work with the user, and the workflow memories → `docs/workflow/`.
- [ ] 7. What exists already → `docs/state.md`, current facts only.
- [ ] 8. Background → `docs/hardware/`: the link fix, the driver block, why the lock runs by hand.
- [ ] 9. Goals, constraints, non-goals and architecture → CLAUDE.md's what and why, `docs/architecture.md`.
- [ ] 10. Rules for working on this machine → CLAUDE.md, rewritten lean; DESIGN.md deleted.

**C. Read at every step: conventions.md and plan.md**

- [ ] 11. conventions: Files, Names, Lines → `docs/conventions/`.
- [ ] 12. conventions: C.
- [ ] 13. conventions: Texts.
- [ ] 14. conventions: what a comment says, documentation comments, comments in the build's settings files.
- [ ] 15. conventions: the tools and the tests (Python, bash); conventions.md deleted.
- [ ] 16. plan: the development plan → `docs/plan/`: the done steps go (git has them); the steps to come, the tray's, and what follows this restructure.
- [ ] 17. plan: rollout and rollback, when something goes wrong; plan.md deleted.

**D. The commands: commands.md, each with helper.md's summary of it**

- [ ] 18. status, the block's check → `docs/commands/`.
- [ ] 19. prepare, restore.
- [ ] 20. link --lock: its outline, the dry run, H1.
- [ ] 21. link --lock: the silent writes, 1/5 to 3/5.
- [ ] 22. link --lock: 4/5, 5/5, the end.
- [ ] 23. link --lock: R3, R4, the lock record.
- [ ] 24. link --unlock.
- [ ] 25. clock --lock, clock --unlock; commands.md deleted.

**E. The helper: the rest of helper.md**

- [ ] 26. The commands' table, the command line → `docs/commands/`, `docs/helper/`.
- [ ] 27. How each part is built.
- [ ] 28. Finding the eGPU, PCI registers.
- [ ] 29. Running other programs, the run lock.
- [ ] 30. Files in /etc and /boot, the output format; helper.md deleted.

**F. Interface**

- [ ] 31. Calling the helper, exit codes → `docs/interface/`.
- [ ] 32. JSON output, the result codes.
- [ ] 33. The state file, the unlock's record, the clock record.
- [ ] 34. What the tray reads without root, versioning; interface.md deleted.

**G. Requirements: the IDs stay**

- [ ] 35. S and H → `docs/requirements/`.
- [ ] 36. R, C and T; requirements.md deleted.

**H. Testing**

- [ ] 37. Before a step is called done, the unit tests → `docs/testing/`.
- [ ] 38. The harness.
- [ ] 39. The fake system.
- [ ] 40. The CTest tests, the run test's cases.
- [ ] 41. check.sh, check_docs.py, the sanitizers, static analysis, deliberate faults.
- [ ] 42. Fuzzing, the release build.
- [ ] 43. On the user's machine, Done when; testing.md deleted.

**I. Build**

- [ ] 44. Layout → `docs/build/`.
- [ ] 45. The CMakeLists files.
- [ ] 46. The presets, .clangd, texts.h, dependencies.
- [ ] 47. The PKGBUILD, package.sh.
- [ ] 48. Installed files, outside the package, removing everything; build.md deleted.

**J. Laptop**

- [ ] 49. Its current facts: model, kernel, driver, package, modprobe.d → `docs/hardware/`.
- [ ] 50. The readings that tests and fakes model; the log of past runs goes; laptop.md deleted.

**K. Decisions: late, as each row needs its topic's file**

- [ ] 51. The settled rows on the helper and the commands: each into its topic's file, or dropped.
- [ ] 52. The settled rows on tests, build, packaging, the tray and the process; decisions.md keeps the open questions alone.

**L. Tray: its structure changes, not what it says**

- [ ] 53. States, settling, clocks, one call at a time, GPU numbers → `docs/tray/`.
- [ ] 54. Menu and window, how it's written; tray.md deleted.

**M. Finish**

- [ ] 55. Final sweep: every reference resolves, the same fact in other words merged, `./tools/check.sh` passes.
- [ ] 56. Clean-up: the transition notes, this file and `tools/docs_moved.py` go.
- [ ] 57. Memory: the memories that repeat the docs go (outside the repository, no commit).
