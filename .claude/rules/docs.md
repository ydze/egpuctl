---
paths:
  - "CLAUDE.md"
  - "docs/**"
  - ".claude/rules/**"
  - ".claude/skills/**"
---

# Writing the docs

These rules hold for the brief: CLAUDE.md, the files in `.claude/rules/` and `.claude/skills/`, and every file under `docs/`.
The brief is written for Claude Code, to be read fast and in small parts; the user reviews it.
`tools/check_brief.py`, part of `./tools/check.sh`, checks the map, the size, history words, cited paths and repeated sentences.

## Where a fact goes

Each part of the brief enters a session's context at its own time, so a fact goes into the part that comes in with the work that needs it.

| Part | Enters the context | Holds |
| --- | --- | --- |
| CLAUDE.md | At every session's start | What is built and why, the hard rules, where the rest of the brief is |
| `.claude/rules/` without `paths` | At every session's start | How to work with the user (`user.md`) and the shell (`shell.md`) |
| `.claude/rules/` with `paths` | When Read, Edit or Write opens a file its patterns match | The rules for that kind of file, such as C or a test |
| `.claude/skills/` | When its task comes up, by its description | A procedure, such as a step (`.claude/skills/step/SKILL.md`) |
| `docs/` | When a task needs it, through the map or a search | Facts: why, the design, the interface, the requirements, the tests, the build, readings, open questions |
| `tools/check_docs.py`, `tools/check_brief.py`, the hooks of `.claude/settings.json` | Never: they run as checks | A check of each rule a program can check; the rule's text stays in its own file |

- A rule file's `paths` name the files its rules hold for, and no others, so it loads with them alone.
- Not chosen: a store outside the repository, such as a database, a cache or Claude Code's memory, which would be a second copy that drifts, with no history in git.
- Not chosen: a map read whole before any work, which every session would pay for in full.

## Files

- A file holds one topic, complete on its own.
- A file is about 4 KB; one above 8 KB is split.
- The map, `docs/index.md`, has no size limit: it lists every file under `docs/`, a row each, and stays one file, searched for a task's words; not chosen: a map per folder.
- A file's name says what it holds, such as `.claude/rules/docs.md`.
- Every file under `docs/` is in `docs/index.md`, with what it holds and when to read it.

## Sentences

- One sentence per line, so that a search or a diff shows one sentence.
- The fewest words that keep every fact and its reason.
- A reason is a fact: it is never dropped to save words.
- No preamble, no restating, no roundabout explanation.
- Items that share fields go in a table, one item per row.
- Items with one field go in a bullet list: `- name: what it is`.
- An item that needs a paragraph gets a heading or a file of its own.

## Facts

- Each fact is in one place; anywhere else, a link to it.
- A citation, in code or in a doc, names the file's path and no section, as a file holds one topic.
- The docs hold the current state only.
- A change that makes a text outdated or untrue fixes or removes it in the same commit, so the brief at every commit matches its code.
- A date stays only where the date is the fact, such as the day the user ran a command on their computer.
- A settled decision lives in its topic's file: the choice, and in a line the alternative it beat.
- `docs/decisions.md` holds only the open questions.
- What the user ran on their computer goes in the message of the commit it checks; what it showed goes under `docs/hardware/` only where a test or a fake models it (`docs/hardware/egpu-readings.md`, `docs/hardware/program-readings.md`), or where it changes the computer's current facts (`docs/hardware/computer.md`, `docs/hardware/boot-setup.md`).
- A rule for code goes into its topic's file under `.claude/rules/`, in the same commit as the code it changes, and into `tools/check_docs.py` too when a script can check it; review checks the rules no program checks.

## History

- Git keeps the history, not the docs: each commit's message holds its account (`.claude/skills/step/SKILL.md`).
- Every tag holds the brief as it stood then; `git show step-20:docs/DESIGN.md`, the last brief in one file, has every step's full account up to step 20.
- So a change writes what is true now, without "since step N" or "until step N".
- A step to come is a line or two in `docs/plan/next.md`, and leaves it once done.

## Messages

- A message's exact text lives in `egpuctl/src/texts.h` alone, and the tests' copy in `tests/texts.py`.
- A doc says what a message means and when it shows, and names its macro, such as `TXT_OUTPUT_BULLET`.

## Words

| Say | For | Not |
| --- | --- | --- |
| plan | what a command's `--plan` shows | dry run |
| the user's computer | the machine the user runs egpuctl on | laptop |
| host | any machine egpuctl runs on | laptop |
| reference | the user's computer as the tests and the fakes model it, such as the reference scenario | this laptop |
| automatic loading | every load of the driver but the lock's: udev's, and an app's through nvidia-modprobe | autoload |
| the driver blocks | the two that stop it: the boot blacklist and the block for apps | three blocks, with the softdep file |
| the block for apps | what the block file's install lines do; it is in place where the file has nvidia's line | the block file, for what it does |
| as prepare writes it | a file with exactly prepare's text | in place |
| gets past the block | a load that the block for apps doesn't stop | skips it, as modprobe skips the install line alone |
| kernel parameters | what prepare adds to the GRUB file | boot parameters, GRUB parameters |
| rebuild the GRUB menu | what update-grub or grub-mkconfig does | update it |
| stock | a computer, or its GRUB file, without egpuctl's changes | normal, fresh |
| fresh | a fake system built for one run | |
| helper | egpuctl, beside the tray | nvidia-modprobe, a module, a test's program |

Not chosen: other words for the plan of the work and for a step of it, beside a command's plan and the lock's steps, as the sentence tells which is meant.

Short names for the commands: the lock (`link --lock`), the unlock (`link --unlock`), prepare (`system --prepare`), restore (`system --restore`) and clock (`clock --lock` or `clock --unlock`); a run is one of them, from start to end.
