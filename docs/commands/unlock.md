# link --unlock

`link --unlock`, the unlock, as `lock.c` does it: Link Control 2 of the port and the GPU back at the PCIe defaults, while no driver is at work on the GPU.

## What it writes

- Link Control 2 of the port, then of the GPU, under the lock's mask `0x002f`: the Target Link Speed at the device's own Max Link Speed (Link Capabilities), and Hardware Autonomous Speed Disable clear, as a device starts out.
- The register's other bits stay as they are, so no record of the old values is needed: on the user's computer the port gets back `0044`, Selectable De-emphasis kept, and the GPU `0005`, what they held before the lock on Nov 23 (`docs/hardware/egpu-readings.md`).
- It doesn't retrain the link, which keeps its speed until it next trains, at a reboot or a replug.
- Only while no driver is at work on the GPU: with one, the link could change speed once unlocked, which resets the computer, so then only a reboot unlocks it.

## The start and the checks

1. The preflight (`docs/commands/preflight.md`), then, except for a plan, the run lock (H7).
2. `TXT_LOCK_STEP_CHECKS`, in this order:
    1. The driver loaded: `TXT_UNLOCK_DRIVER_LOADED` (`driver-already-loaded`).
    2. The eGPU, found as the lock finds it, `--gpu` too, with its failures.
    3. The GPU bound to any driver: `TXT_UNLOCK_GPU_BOUND` (`gpu-bound`).
    4. The port a switch downstream port, unless `--force`, with the lock's failures (`docs/commands/lock.md`).
    5. `TXT_LOCK_GPU` and the path; then the Max Link Speed of the port and of the GPU, read before anything changes: one that reads as 0 stops it, `TXT_UNLOCK_NO_MAX` (`write-failed`).
3. `TXT_LOCK_STEP_BEFORE`: `show_state()`, as for the lock.

It runs neither udevadm settle nor the block's check, and gives neither of the lock's two warnings, as these are about the driver still to load.

## The unlock

`TXT_UNLOCK_STEP`, in this order:

1. Ctrl+C and the termination signals held from here to the end (R3, `signals.c`), at the user's request, as stopping halfway would break the both-or-neither rule below.
2. The journal's sync (R4), then the target checked again (H1, `docs/commands/lock-recheck.md`), with the lock's texts and `gpu-changed`.
3. The two writes, silent as the lock's (`docs/commands/lock-link.md`), then `show_state()`.

Both or neither:

- The port's write fails: `TXT_UNLOCK_FAILED` (`write-failed`).
- The GPU's fails: the warning `TXT_UNLOCK_GPU_FAILED`, the port's old value written back under the same mask, then `TXT_UNLOCK_UNDONE`, or where that write fails too, `TXT_UNLOCK_NOT_UNDONE`, both `write-failed`.

## The end

1. A signal that came during the unlock: the warning `TXT_UNLOCK_HELD`, and the unlock still succeeds, exit 0; the signal is dropped as egpuctl exits, still holding it.
2. Where the link is below what both ends can do, `TXT_UNLOCK_SPEED_STAYS`.
3. `TXT_UNLOCK_DONE`, the lock record, the journal's sync (R4), and with `--json` the result line, its text `TXT_UNLOCK_DONE`, without data.

## The record

- Once both ends are written, the unlock's record replaces the lock's (`docs/interface/lock-record.md`), so `status` says the link was unlocked instead of finding the lock lost.
- An unlock that fails writes none, so the lock's record stays as it was, as the link does unless the port couldn't be put back (`TXT_UNLOCK_NOT_UNDONE`).
- A record that can't be written gives the lock's warning, `TXT_RECORD_WRITE_FAILED`, and the unlock's result stands.

## Its plan

`link --plan unlock` (`docs/commands/plans.md`) does every check and shows Before, then each write as the lock's plan does (`docs/commands/lock-plan.md`), the port's and the GPU's, then `TXT_UNLOCK_WOULD_RECORD`.
A register it can't read stops it with `TXT_UNLOCK_FAILED`.
It holds no signal, and syncs the journal only after a failure, as every failure does.
