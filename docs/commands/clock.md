# clock --lock and clock --unlock

`clock --lock CLOCKS` and `clock --unlock`, as `clock.c` does them: the GPU's memory and graphics clocks locked at the lowest the driver lists, `low`, or back at the driver's defaults, `none`, which `--unlock` does too.
Either both clocks are set or neither is, at the user's request.
The power limit is never touched, nor persistence mode, which stays the lock's.

## The start and the checks

1. The preflight (`docs/commands/preflight.md`), then, except for a plan, the run lock (H7), so `clock` can't set the clocks while `link --lock` loads the driver, nor two clock commands run at once.
2. `TXT_CLOCK_STEP_CHECKS`, so that nvidia-smi runs only where `status` would run it (`docs/commands/status.md`), in this order:
    1. The driver loaded, else `TXT_CLOCK_NO_DRIVER` (`driver-not-loaded`).
    2. nvidia-smi installed, else `TXT_CLOCK_NO_SMI` (`no-nvidia-smi`).
    3. The eGPU, found as `status` finds it, `--gpu` too, with its failures.
    4. The GPU answering on the bus (`link_alive()`), else `TXT_CLOCK_NOT_ANSWERING` (`gpu-not-answering`).
    5. Link Control 2 of the port and the GPU with autonomous speed changes off, else `TXT_CLOCK_NOT_LOCKED` (`link-not-locked`).
3. `TXT_CLOCK_GPU`.

## The driver's list, for low

`TXT_CLOCK_STEP` with `low` starts with `nvidia-smi -i GPU --query-supported-clocks=memory,graphics --format=csv,noheader,nounits`, stdout alone, 60 s (R1).

- `nvidia_lowest_clocks()` (`nvidia.c`) reads every line as `MEMORY, GRAPHICS`: two decimal numbers from 1 to 999999999, leading zeros allowed, a comma and one space between them.
- It takes the lowest memory clock listed, then the lowest graphics clock listed with that one: `TXT_CLOCK_LOWEST`; on the user's computer, the list's last line, memory 405 MHz and graphics 180 MHz (`docs/hardware/program-readings.md`).
- A list it can't read stops the command before anything changes (`clocks-unreadable`): nvidia-smi failing, its own lines first, `TXT_CLOCK_LIST_FAILED`; a list longer than egpuctl reads of a program, 64 KiB, `TXT_CLOCK_LIST_CUT`; an empty one, `TXT_CLOCK_LIST_EMPTY`; a line it can't read, `TXT_CLOCK_LIST_BAD_LINE`, which shows it as `args_show()` does.

## The changes

- Each is `nvidia-smi -i GPU …`, 60 s (R1); one that ran past its limit or was ended by a signal counts as one that failed.
- Each line nvidia-smi prints, stdout and stderr in order, is a message before egpuctl's own, success or not.
- nvidia-smi can say it couldn't set a clock and still exit with 0 ("… Treating as warning and moving on"), so egpuctl shows its words without judging them, and judges by the exit code alone.

`low`, in this order:

1. The journal's sync (R4).
2. `-lmc` with the lowest memory clock as both bounds, such as `-lmc 405,405`: `TXT_CLOCK_MEMORY_LOCKED`.
3. `-lgc` with the lowest graphics clock listed with it, such as `-lgc 180,180`: `TXT_CLOCK_GRAPHICS_LOCKED`.

Where `-lmc` fails, `-lgc` doesn't run; where either fails, the warning `TXT_CLOCK_MEMORY_FAILED` or `TXT_CLOCK_GRAPHICS_FAILED`, then both go back as for `none`, the memory clock too where it was the one that failed, as nvidia-smi may have set it partway.
Then the failure, `TXT_CLOCK_LOCK_UNDONE`, or where a reset failed too `TXT_CLOCK_LOCK_NOT_UNDONE` (`clocks-not-set`).

`none`, in this order:

1. The journal's sync (R4).
2. `-rmc`: `TXT_CLOCK_MEMORY_RESET`, else the warning `TXT_CLOCK_MEMORY_RESET_FAILED`.
3. `-rgc`, whatever came of `-rmc`: `TXT_CLOCK_GRAPHICS_RESET`, else the warning `TXT_CLOCK_GRAPHICS_RESET_FAILED`.
4. Where either failed, `TXT_CLOCK_RESET_FAILED` (`clocks-not-set`).

## Held signals (R3)

- At the user's request, so the both-or-neither rule holds: without the hold, Ctrl+C between `-lmc` and `-lgc` could leave the memory clock locked alone.
- Ctrl+C and the termination signals are held from right before the first change, after the journal's sync, to the end (`signals.c`); the unlock holds them from before its sync.
- Where a change fails, both clocks go back as they always do, the command ends with that failure, and the signal is dropped.
- Before the hold, such as while `low` reads the driver's list or during the journal's sync, Ctrl+C ends `clock` at once and writes no record, as nothing has changed.

## The end

1. A signal that came during the changes: the warning `TXT_CLOCK_HELD_LOW`, or for `none` `TXT_CLOCK_HELD_NONE`; the command finishes as it would have, its record written.
2. `TXT_CLOCK_DONE_LOW` or `TXT_CLOCK_DONE_NONE`.
3. The clock record (`docs/interface/clock-record.md`), the journal's sync (R4), and with `--json` the result line, with the last message's text.

## The clock record

- From the first change on, a failure is recorded too, through `output_fail()`'s hook, before it is printed, as for the lock record (`docs/commands/lock-record.md`).
- A command that stops in its checks or on the list changed nothing and leaves the record as it was.
- A record that can't be written gives the warning `TXT_CLOCK_RECORD_WRITE_FAILED`, and the command's own result stands.

## Its plans

`clock --plan lock CLOCKS` and `clock --plan unlock` (`docs/commands/plans.md`) do every check and read the driver's list for `low`, which changes nothing, then show each call, `TXT_PROGRAM_WOULD_RUN`: `-lmc` and `-lgc`, then `TXT_CLOCK_WOULD_UNDO`, or `-rmc` and `-rgc`; last `TXT_CLOCK_WOULD_RECORD`.
