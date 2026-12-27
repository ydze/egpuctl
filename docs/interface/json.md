# JSON output

What egpuctl prints on stdout with `--json`, which the tray reads: the lines (`output.h`), their strings (`json.c`) and the result codes.

## The lines

- One JSON object per line on stdout, and nothing else on stdout or stderr; the messages still go to the journal.
- Every object starts with `"v":1`, the interface's number, and its `"event"`, then that event's members in this order:

```
{"v":1,"event":"step","n":1,"total":5,"title":"..."}
{"v":1,"event":"info","text":"..."}
{"v":1,"event":"warn","text":"..."}
{"v":1,"event":"result","ok":false,"code":"gen-too-high","text":"..."}
```

- A step gives a step line, a message an info line, a warning a warn line and a failure the result line; a program's output lines are messages (`docs/helper/programs.md`).
- In a step line, `n` 0 is a step without a number, such as `TXT_LOCK_STEP_CHECKS`, and `total` 0 a command without numbered steps.
- Every run's last line is its result line, on success too, `"ok":true,"code":"done"` (`docs/helper/output.md`); `ok` is true exactly when `code` is `done`.
- Each command's file under `docs/commands/` names its result line's text.
- A command that reports data adds its members to its result line: `version` (`docs/interface/version.md`) and `status` (`docs/interface/status-json.md`).
- The others carry none: what the lock, the unlock and clock did is in their records, each written before the result line.
- A wrong command line ends in a result line too, but an unknown command gives none, only the general help on stderr (`docs/helper/command-line.md`).

## Strings

- Every line is valid JSON in plain ASCII: `"` and `\` escaped, control codes as `\n`, `\r`, `\t` or `\u00XX`, and any byte outside ASCII as `\ufffd`.
- A line is built in a fixed 16 KiB buffer, `JSON_SIZE`, that always holds a whole message.
- A line that doesn't fit is never printed cut: a warn line with `TXT_OUTPUT_TOO_LONG` goes out in its place, or the result line with that text and without its data.

## Result codes

- A result line's `code` is `done`, or says why the command stopped; points that stop it for the same reason share a code, such as `write-failed`.
- They are `enum result_code` in `output.h`, each with its message, or the main ones of several, and `result_name()` gives each its name; each command's file names the codes it stops with.
- A name never changes once released, as the tray acts on the names; new ones may be added.
