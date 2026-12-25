---
paths:
  - "egpuctl/src/**"
  - "tests/texts.py"
---

# Texts

How the texts egpuctl shows are written: its messages, step titles, helps and closing texts (C6, S2).

- Where: each text is a `#define` string literal in `egpuctl/src/texts.h`, used by its name; the code never spells out a message itself.
- Placeholders: as each text is a literal, `-Wformat` checks every placeholder against the values printed with it.
- Compiled in: the texts are never read from a file at run time, as a program running as root takes no instructions from files (S2).
- Names: in `.claude/rules/names.md`.
- Groups: by command or by part of the program, each group a Doxygen member group (`.claude/rules/doxygen.md`).
- Line breaks: no text ends with one; the code that prints it adds it.
- Width: a help text is at most 80 columns wide; the `cli` test checks each one, the general help too.
- Words: "computer" for the machine egpuctl runs on and "plan" for what `--plan` shows, as in `.claude/rules/docs.md`; the "built-in laptop GPU" of `TXT_HOST_SUPERGFXD_1` is a kind of GPU, so it stays.
- Commands named: every text that names a command, the texts of the files prepare writes too, names it as the command line has it (`docs/helper/command-line.md`).
- Not texts: the command, action and option names the program matches (`link`, `--lock`, …), which stay in the code.
- Nor the content of a file that prepare compares byte for byte, which stays with the code that writes it: the block file's text (`HOST_BLOCK_TEXT` in `egpuctl/src/host.h`), the softdep file's (`HOST_SOFTDEP_TEXT`) and the kernel parameters (`GRUB_PARAMS` in `egpuctl/src/grub.h`).

## The look

How a text looks is the user's rule: the output format in `docs/helper/output.md`, and the indents below.

- Prefixes: `egpuctl/src/output.c` adds a step's bullet, a message's indent, `[!]`, `[X]`, `WARN:` and `FAIL:`, so a text holds none of them.
- A closing text is the exception: it starts with the bullet, `TXT_OUTPUT_BULLET`, and output.c prints it as it is.
- Indents: each line of a text starts at column 1, or is indented by two per level: a text's further lines by two, a command or an item under them by four.
- No line is indented to line up with a word of the line above it.
- In a help text, an option's description goes on the line below the option, indented by two more.

## Changing a text

A text changes in two places: in `texts.h`, and in `tests/texts.py`, the tests' copy, under its name without `TXT_`, with a `str.format()` field named for what it holds where texts.h has a conversion.
Then the harness's expected files are taken as `.claude/skills/prove-tests/SKILL.md` says.
