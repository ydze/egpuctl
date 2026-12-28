# Rollout and rollback

The rollout has four stages, each with a gate at its end.
A stage starts only once the gate of the stage before it has passed.
A failed gate means a fix and a repeat of that stage.

| Stage | What | Gate | State |
| --- | --- | --- | --- |
| 1. Build | The C23 helper, tests, harness and analyzers, all against fakes | The harness passes and every check is clean | Passed |
| 2. The user's computer | `status`, the lock's plan, the first real run | The plan shows exactly the lock's writes, and the first run locks at Gen 4 | Passed Nov 27, with the package |
| 3. Daily use | Locking from the terminal through cold boots | A week of cold boots without a problem | Passed Dec 11, in the user's judgement: from Nov 27 on, egpuctl works as intended |
| 4. Tray | Build it, test it on Plasma, lock from the tray | Every Done-when box ticked (`docs/testing/computer.md`) | Locked (CLAUDE.md) |

## When something goes wrong

- After a reset during testing: `sudo journalctl -b -1 -t egpuctl` shows how far the run got; the Timeshift snapshot from the first real run covers anything else.
- Without egpuctl: `sudo pacman -R egpuctl` alone leaves the two files in `/etc/modprobe.d` and the kernel parameters, which keep the driver from loading; removing them too (`docs/build/installed.md`) brings the resets back.
