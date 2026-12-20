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
5. Run the fact check, `python3 -I tools/docs_moved.py`, and `./tools/check.sh`.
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
| "laptop" becomes computer, host or reference, by its meaning; "plan", not "dry run" | conventions/docs.md | 4 |
| A message's exact text lives in texts.h alone, and the tests' copy in tests/texts.py; a doc says what the message means and when it shows, and names its macro | conventions/docs.md | 4 |
| A citation of a doc, in code or in a doc, names the file's path and no section, as a file holds one topic | conventions/docs.md | 4 |
| The rules a program can check, `./tools/check.sh` checks | the docs checker | 5 |
| Work is planned as many small steps, each reviewable in one sitting, so it spreads across sessions | docs/workflow/ | 6 |
| A commit that removes facts lists each, with its reason, in its message | docs/workflow/ | 6 |
| Work outside the development plan gets numbered commits of its own, without tags; `step-NN` tags mark development steps alone | docs/workflow/ | 6 |
| CLAUDE.md holds what is built and why, the hard rules and the pointer to docs/index.md, nothing else | CLAUDE.md | 10 |
| The docs define the behaviour, texts.h holds the messages, and the harness's expected files pin both | CLAUDE.md | 10 |
| After this restructure come the skills, then the audit, which reads every file and samples none; a changelog starts with the first release | docs/plan/ | 16 |
| The audit also takes out the code comments that repeat the docs | docs/plan/ | 16 |
| Development steps to come, from the user's decisions of Dec 19: run.c becomes lock.c; the old p0 and low clocks go, with interface version 2; the alternative style in the printed help; the code's wording follows the docs' ("laptop", "plan"). The details were in audit.md, which is gone, so each step's scope is agreed with the user when it is planned | docs/plan/ | 16 |
| Project rules and facts live in CLAUDE.md and docs/, never in Claude Code's memory | Claude Code's memory | 57 |

## Inventory

What points into docs/ (step 2, Dec 20).
The step that moves a section updates every citation of it, in code and in the docs.

| What | Where | Step |
| --- | --- | --- |
| A test reads a doc: the cli test checks the general help shown in docs/build.md against egpuctl's | tests/CMakeLists.txt:44-45, tests/check_cli.py (docstring, lines 35 and 159-164) | 46: the copy and that check go, as the text lives in texts.h alone |
| Code cites conventions.md | check_docs.py (its docstring and 16 sections cited), .clang-tidy:31, tools/check.sh:15, tools/fuzz.sh:38 | 11-15 |
| Code cites DESIGN.md | CLAUDE.md; README.md:96, the user's, changed with their OK | 10 |
| Code cites plan.md | CLAUDE.md:9 and 31 | 10 |
| Code cites helper.md's Output format | tests/CMakeLists.txt:39, tests/check_output.py:5, tests/unit/output_driver.c:12 | 30 |
| Code cites commands.md's block's check | tests/fakesystem/kmod.py:6 | 18 |
| Code cites interface.md | tests/fuzz/fuzz_record.c:11 | 33 |
| Code cites testing.md | tools/check.sh:7, tools/fuzz.sh:8 (Fuzzing) | 37, 42 |
| Code cites build.md's Packaging and Installed files | packaging/PKGBUILD:6, 13 and 89, tools/package.sh:8 | 47-48 |
| Code cites laptop.md's readings of Nov 22 | tests/check_registers.py:235, tests/fuzz/seeds.py:38 | 50 |
| The docs cite each other's sections, "under X" | about 65, in every doc; most often "status" and State file (7 each), "The user's laptop", "The command line", Packaging and Interface (4 each) | the step that moves the section cited |
| Requirement IDs | about 480 mentions outside docs/; none of T2, T3 or C3 | none: the IDs stay |
| check_docs.py | checks the C, Python and bash sources, never docs/ | none |

To list them again: `git grep -n -E '(DESIGN|plan|build|conventions|helper|commands|interface|requirements|testing|laptop|decisions|tray)\.md' -- ':!docs'` for the code, `git grep -n -E 'under ("[^"]+"|[A-Z])' -- docs` for the docs.

## Steps

A step names its source and the folder its text goes to; the files get their names when the text is read.

**A. Preparation**

- [x] 1. This plan; CHANGELOG.md deleted, with its install rule, its entry in the package check and every mention.
- [x] 2. Inventory: every reference into docs/ from code, tests, tools, the PKGBUILD, the README and the docs (paths, "under X", requirement IDs), and what check_docs.py checks of them; the result is under Inventory.
- [x] 3. Fact check, `tools/docs_moved.py`, until step 56: lists each identifier (span of code, requirement ID, path, file name, number with a unit, hex value, file mode, date) that has left the brief since a git revision, HEAD by default; each must be on the step's drop list.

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
- [ ] 46. The presets, .clangd, texts.h, dependencies; the general help's copy, and its check in check_cli.py, go.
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
