# Plans

`--plan` shows what a command of `link`, `clock` or `system` would do, without changing anything (H6); each plan is described with its command.

- Every step's title ends in `TXT_PLAN_STEP`.
- Each change becomes a "Would" line.
- It takes no run lock and writes no record.
- It ends with `TXT_PLAN_CLOSING`; with `--json`, `TXT_PLAN_DONE` is the result line's text.
