# The command line

How egpuctl reads its arguments (`args.c`, `args.h`); what each command does is in `docs/commands/overview.md`.

```
egpuctl [help]                       -h and --help mean help
egpuctl COMMAND help                 that command's help; -h and --help do the same
egpuctl version [--json]
egpuctl status [--json] [--gpu ADDRESS]
egpuctl link ACTION [--json] [--gpu ADDRESS] [--force]
    ACTION   --lock GEN, --unlock, --plan lock GEN or --plan unlock
egpuctl clock ACTION [--json] [--gpu ADDRESS]
    ACTION   --lock CLOCKS, --unlock, --plan lock CLOCKS or --plan unlock
    CLOCKS   low or none
egpuctl system ACTION [--json]
    ACTION   --prepare, --restore, --plan prepare or --plan restore
```

## Reading it

- The command comes first; `-h` and `--help` there mean `help`, and so does no command at all, which shows the general help, `TXT_HELP`, and exits with 0.
- `link`, `clock` and `system` take exactly one action.
- The action and the options follow the command in any order, each at most once: `--lock` takes GEN (link's) or CLOCKS (clock's) as the next argument, `--plan` the action to plan without its dashes and then that action's own argument, `--gpu` its ADDRESS; there is no `--gpu=ADDRESS` or `--lock=4`.
- `help`, `-h` or `--help` anywhere after a command shows that command's help instead, such as `TXT_HELP_LINK`, whatever else is there.
- Each command takes only its own options: `link` takes `--json`, `--gpu` and `--force`; `clock` and `status` `--json` and `--gpu`; `system` and `version` `--json`; `help` nothing.
- `--gpu ADDRESS` picks the GPU when there are several, and `--force` skips the switch-port check.
- ADDRESS is a full PCI address such as `0000:03:00.0`, as `args_is_pci_address()` reads one: `hhhh:hh:hh.f`, each `h` a lowercase hex digit and `f` a function from 0 to 7.

## Mistakes

- Anything else is an error before any action (S3); an argument too many fails too.
- An unknown command prints the general help to stderr, exits with 1 and logs nothing; so do the old command names, `run`, `prepare`, `undo`, `uninstall` and `install`, so a script that still calls one notices.
- Any other mistake is a failure like any other: on the terminal the command's help, then `[X]` and the reason, on stderr; with `--json` only the result line, code `bad-arguments`; the journal gets the `FAIL:` line either way.
- The reasons: `TXT_ARGS_GEN` for a wrong or missing GEN, `TXT_ARGS_CLOCKS` for CLOCKS, `TXT_ARGS_GPU`, `TXT_ARGS_UNEXPECTED` (for `help link` too), `TXT_ARGS_REPEATED`, `TXT_ARGS_NO_ACTION`, `TXT_ARGS_TWO_ACTIONS` and `TXT_ARGS_BAD_PLAN`.
- An argument shown in a message has its control codes replaced by `?` and is cut after 40 characters (`args_show()`).

## Exit codes

They are named in `exit_codes.h`: `EXIT_DONE` (0) and `EXIT_FAILED` (1); what they mean to the tray is in `docs/interface.md`.
