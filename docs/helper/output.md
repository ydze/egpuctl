# The output format

How egpuctl's output looks on the terminal and in the journal, and how `output.c` makes it; how a text is written for it is in `.claude/rules/texts.md`, and the JSON lines in `docs/interface/json.md`.

## The look

| Kind | On the terminal | In the journal |
| --- | --- | --- |
| A step | a blank line and `• Title`: a bullet, U+2022, and a space | `• Title` |
| A message | `  text` | `text` |
| A warning | `  [!] text`, on stderr | `WARN: text`, at warning level |
| A failure | a blank line and `[X] text`, on stderr | `FAIL: text`, at error level |

- A numbered step prints as `• 1/5 Title`; a step without a number as `• Title`.
- The bullet with its space, `TXT_OUTPUT_BULLET`, is two columns wide, so the messages under a step, indented by two, line up with its title.

## How output.c does it

- The journal gets the tag `egpuctl`, facility user, with the PID; steps and messages go at notice, logger's default level.
- stdout is line-buffered and SIGPIPE is ignored, so a run finishes even when its reader is gone (R2).
- Write errors on stdout and stderr are ignored on purpose, since the journal keeps the record.
- A message is formatted into a 2048-byte buffer; a longer one is cut and ends with `TXT_OUTPUT_CUT`, so a cut is never silent (C2).
- A failure prints, logs, syncs the journal (`docs/helper/programs.md`) and exits with 1.
- Once the result is out, the result line or the failure on the terminal, any later message goes to the journal only, so the result line stays the last line; a warning from the journal's sync after a failure lands there.
- The closing texts, prepare's, restore's, the lock's and every plan's, go through `output_closing()`: on the terminal, after a blank line, before the result; never in the journal, and nothing with `--json`.
