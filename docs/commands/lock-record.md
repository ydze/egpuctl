# The lock record

When `link --lock` writes the lock record, `/run/egpuctl/state.json` (`record_run()`, `record.c`); what it holds is in `docs/interface/lock-record.md`.

- From step 1 on, the run records how it ended, on success or failure; a run that succeeded records it at its end (`docs/commands/lock-driver.md`).
- A failure goes in through `output_fail()`'s hook (`output_on_fail()`), before it is printed, so the tray finds the record once the result is out.
- A run that stops in its checks changed nothing and leaves the record as it was, so a second run after a lock, which finds the driver loaded, doesn't hide the lock from `status` and the tray.
- A record that can't be written gives the warning `TXT_RECORD_WRITE_FAILED`, and the run's own result stands.
- A run killed by SIGKILL writes none, nor does one that Ctrl+C ends where it isn't held, in step 1, 2 or 5 (`docs/commands/lock-signals.md`).
