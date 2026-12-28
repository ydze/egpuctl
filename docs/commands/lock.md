# link --lock

`link --lock GEN`, the lock, as `lock.c` does it: it locks the GPU's link at GEN, then loads the driver (`docs/hardware/link-fix.md`).
Its plan is in `docs/commands/lock-plan.md`; how it checks its target again (H1), in `docs/commands/lock-recheck.md`; its held signals (R3), in `docs/commands/lock-signals.md`; and its record, in `docs/commands/lock-record.md`.

## Outline

1. The start: the preflight (`docs/commands/preflight.md`), then, except for a plan, the run lock (`docs/helper/runlock.md`); then udevadm settle.
2. `TXT_LOCK_STEP_CHECKS`, then `TXT_LOCK_STEP_BEFORE`.
3. Five steps, `• 1/5 …` to `• 5/5 …`, 1 to 3 in `docs/commands/lock-link.md`, 4 and 5 in `docs/commands/lock-driver.md`:
    1. `TXT_LOCK_STEP_AWAKE`: the path kept awake.
    2. `TXT_LOCK_STEP_ASPM`: ASPM and L1 substates off on every real link of the path.
    3. `TXT_LOCK_STEP_LOCK`: Link Control 2 at GEN, with autonomous speed changes off, on the port and the GPU; then the retrain.
    4. `TXT_LOCK_STEP_DRIVER`: the driver loaded, then the lock checked again and restored where the driver changed it.
    5. `TXT_LOCK_STEP_CLOCKS`: persistence mode on; the clocks and the power limit stay at the driver's defaults.
4. The end (`docs/commands/lock-driver.md`): the result in the lock record, the journal's sync, and on a terminal the closing text.

Any stop is a failure (`docs/helper/output.md`), which from step 1 on goes into the lock record first (`docs/commands/lock-record.md`).
Nothing after a failed check loads the driver (H5).

## The start

After the run lock, `udevadm settle --timeout=10`, so that a box plugged in just now has finished appearing: output discarded, with a limit of 15 s (R1), as udevadm gives up after 10 s itself; without udevadm nothing runs.

## Checks

In this order:

1. The driver loaded (`/sys/module/nvidia` is a folder): one of four failures (`fail_driver_loaded()`, `driver-already-loaded`): `TXT_LOCK_LOADED_NO_BLOCK` where the block file isn't in place, else `TXT_LOCK_LOADED_NO_BLACKLIST` where the boot blacklist isn't; with both in place, `TXT_LOCK_LOADED_GOT_PAST` where modprobe gets past the block, else `TXT_LOCK_LOADED`.
    - Each says when the driver loaded, `TXT_LOCK_LOADED_AT`: the first record in the kernel log whose message holds "NVRM: loading NVIDIA", in whole seconds since boot (`kmsg.c`). A log that can't be read, or has no such record, gives no time.
    - With both blocks in place, the block's check comes first (`docs/commands/block-check.md`): where modprobe gets past the block, its warnings, then `TXT_LOCK_LOADED_GOT_PAST`, which says that the driver "may" have loaded on its own, as a lock earlier in this boot loads the driver too. Where it can't tell, its warning, then `TXT_LOCK_LOADED`.
2. The eGPU, found as `status` finds it (`docs/helper/egpu.md`), with its failures.
3. The GPU bound to a driver, its `driver` entry a link: `TXT_LOCK_GPU_BOUND` (`gpu-bound`), with the last part of where the link leads, as `args_show()` shows it (`docs/helper/command-line.md`).
4. The port above the GPU: `TXT_LOCK_PORT_UNREADABLE` (`port-unreadable`); then, unless `--force`, a port that isn't a switch downstream port (PCIe port type 6): `TXT_LOCK_NOT_SWITCH_PORT` (`not-switch-port`).
5. Two warnings, pointing to `system --prepare`: USB4 low-power states on (`/sys/module/thunderbolt/parameters/clx` is `Y`), `TXT_LOCK_CLX_ON`, and the block file not in place, `TXT_LOCK_NOT_BLOCKED`. Where the block file is in place, the block's check, with its warnings but without `TXT_HOST_BLOCK_WORKS`; the driver isn't loaded yet, so the run goes on, as after the other two.
6. `TXT_LOCK_GPU` and the path, `TXT_EGPU_PATH`. Then GEN against the highest speed of the port and of the GPU, both read first: `TXT_LOCK_GEN_TOO_HIGH` (`gen-too-high`). A speed that can't be read is 0.

## Before

`show_state()`: the state lines as `status` shows them (`link_show()`): the link's speed and width, `TXT_LINK_NOW`, then for the port and the GPU, `TXT_LINK_DEVICE`, Link Control 2's target and autonomous speed changes, ASPM and L1 substates.
