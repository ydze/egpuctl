# Run requirements (R)

R1 to R5: what every run of egpuctl does, whatever happens around it, and what checks each.

| ID | Requirement | Checked by |
| --- | --- | --- |
| R1 | Every wait and every outside program has a time limit. A program that can't be killed, because it is stuck in the driver, is abandoned and reported | Tests with a hanging program |
| R2 | It ignores SIGPIPE: if the tray disappears mid-run, the run finishes and still logs to the journal | Tests |
| R3 | Ctrl+C and termination signals are held from the first Link Control 2 write until the GPU is checked after the retrain, and while the driver loads until it is checked; and from right before the first change to the end of `clock` and `link --unlock` | Tests |
| R4 | The journal is synced before the retrain, before loading the driver and at the end, so a reset still leaves a trace | Harness |
| R5 | Each message goes, in the same words, to the journal and to the terminal, or with `--json` to the JSON output in place of the terminal | Harness |

## How they are met

- R1: each program's limit, and how one past it is stopped or abandoned, is in `docs/helper/programs.md`.
- R3: the lock's hold is in `docs/commands/lock-signals.md`, the unlock's in `docs/commands/unlock.md`, and clock's in `docs/commands/clock.md`.
- R4 and R5: the harness checks them against its expected files (`docs/testing/harness.md`), where the journal's syncs come as the lock makes them, one of them right before the retrain.
