# The lock's held signals (R3)

How `link --lock` holds Ctrl+C and the termination signals, SIGINT, SIGTERM, SIGHUP and SIGQUIT, while it locks the link and loads the driver (`signals.c`, R3 in `docs/requirements/run.md`).

- Held means blocked (`sigprocmask()`), from the first Link Control 2 write to the end of step 4; a plan holds none.
- Why: without the hold, Ctrl+C during modprobe would end egpuctl and leave the driver loading on its own, without the checks after the load, so a Link Control 2 or ASPM the driver changed would stay changed.
- One that came during the lock stops the run at the end of step 3, before anything loads the driver: `TXT_RUN_INTERRUPTED` (`interrupted`).
- One that came while the driver loaded stops it at the end of step 4, once the driver is checked: `TXT_RUN_INTERRUPTED_LOADED` (`interrupted`).
- A signal egpuctl ignores, as under nohup, or one blocked when egpuctl started, wouldn't have stopped it, so it doesn't count.
- At the end of step 4 the signal mask from before is back.
- A failure inside the window ends the run with its own message, the signal dropped.
- The unlock and clock finish what they started instead, but the lock stops at the end of a step, as a run stopped after the lock with the driver not loaded is a state of its own.
- The window holds the syncs and the programs of steps 3 and 4 too, so a program that hangs holds Ctrl+C for its time limit, with 4 s more to stop it: 10 s for journalctl and 60 s for sync, 60 s for each modprobe, 35 s for udevadm.
- Outside the window, Ctrl+C ends egpuctl at once, in step 5 too.
