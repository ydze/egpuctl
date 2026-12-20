# link --lock

`link --lock GEN`, the lock, as `run.c` does it: it locks the GPU's link at GEN, then loads the driver (`docs/hardware/link-fix.md`).
Its plan is in `docs/commands/lock-plan.md`, H1, its target checked again, in `docs/commands/lock-recheck.md`, R3, its held signals, in `docs/commands/lock-signals.md`, and its record in `docs/commands/lock-record.md`.

## Outline

1. The start: the preflight (`docs/commands/preflight.md`), then, but for a plan, the run lock (H7), else `TXT_RUNLOCK_BUSY` (`busy`); then udevadm settle.
2. `TXT_RUN_STEP_CHECKS`, then `TXT_RUN_STEP_BEFORE`.
3. Five steps, `• 1/5 …` to `• 5/5 …` (1 to 3 in `docs/commands/lock-link.md`, 4 and 5 in `docs/commands/lock-driver.md`):
    1. `TXT_RUN_STEP_AWAKE`: `power/control` `on` for every device on the path and every function of the GPU; a warning if a device's `power_state` on the path isn't D0.
    2. `TXT_RUN_STEP_ASPM`, on every real link of the path, one below a root port or a switch downstream port: first the ASPM bits of Link Control (mask `0x0003`) on every function of the device side, then on the port; then the enable bits of L1 PM Substates Control 1 (`ECAP_L1PM+08.l`, mask `0x0000000f`), in the same order, as Control 1 holds them and the Capabilities register at `+04` is read-only. Each link is reported.
    3. `TXT_RUN_STEP_LOCK`: Link Control 2 gets `0x20 | GEN` under mask `0x002f`, on the port, then the GPU. Then the wait for training to end: the Link Training bit (`0x0800` of Link Status), polled every 0.1 s for up to 4 s. Then Retrain Link (`0x0020` of Link Control) on the port, 0.1 s, the wait for training again, and 0.3 s. The GPU must answer (vendor ID `0x10de`, and Data Link Layer Link Active where the port reports it), at GEN at most: above it the lock didn't take, and below it is a warning.
    4. `TXT_RUN_STEP_DRIVER`: the journal's sync, then `modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00`, then `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`, where a failure of these three is only a warning. After udev settles (30 s at most) and 2 s more: the path kept awake again, Link Control 2 restored where the driver changed it, ASPM off again where it came back, a check that the GPU still answers, and a warning where the link is now above GEN.
    5. `TXT_RUN_STEP_CLOCKS`: persistence mode on; the clocks and the power limit stay at the driver's defaults.
4. The end (`docs/commands/lock-driver.md`): the result in the lock record, the journal's sync, and on a terminal the closing text.

Any stop prints the reason on stderr, logs it at `err`, syncs the journal and exits with 1; from step 1 on, the failure goes into the lock record first.
Nothing after a failed check loads the driver (H5).

## The start

The run lock is taken right after the preflight, before udevadm settle.
Then `udevadm settle --timeout=10`, so that a box plugged in just now has finished appearing: output discarded, with a limit of 15 s (R1), as udevadm gives up after 10 s itself; without udevadm nothing runs.

## Checks

In this order:

1. The driver loaded (`/sys/module/nvidia` is a folder): one of three failures (`fail_driver_loaded()`, `driver-already-loaded`): `TXT_RUN_LOADED_NO_BLOCK` where the block file is missing, else `TXT_RUN_LOADED_NO_BLACKLIST` where the boot blacklist is, else `TXT_RUN_LOADED`, both in place.
    - Each says when the driver loaded, `TXT_RUN_LOADED_AT`: the first record in the kernel log whose message holds "NVRM: loading NVIDIA", in whole seconds since boot (`kmsg.c`). A log that can't be read, or has no such record, gives no time.
    - With both blocks in place, the block's check comes first (`docs/commands/block-check.md`): where modprobe gets past the block, its warnings, then a fourth explanation, `TXT_RUN_LOADED_SKIPPED`, which says "may", as a lock earlier in this boot loads the driver too. Where it can't tell, its warning, then `TXT_RUN_LOADED`.
2. The eGPU, found as `status` finds it (`egpu.c`, `docs/helper.md`), with its failures.
3. The GPU bound to a driver, its `driver` entry a link: `TXT_RUN_GPU_BOUND` (`gpu-bound`), with the last part of where the link leads, its control codes shown as `?`.
4. The port above the GPU: `TXT_RUN_PORT_UNREADABLE` (`port-unreadable`); then, unless `--force`, a port that isn't a switch downstream port (PCIe port type 6): `TXT_RUN_NOT_SWITCH_PORT` (`not-switch-port`).
5. Two warnings, pointing to `system --prepare`: USB4 low-power states on (`/sys/module/thunderbolt/parameters/clx` is `Y`), `TXT_RUN_CLX_ON`, and the block file not in place, `TXT_RUN_NOT_BLOCKED`. Where the block file is in place, the block's check, with its warnings but without `TXT_HOST_BLOCK_WORKS`; the driver isn't loaded yet, so the run goes on, as after the other two.
6. `TXT_RUN_GPU` and the path, `TXT_EGPU_PATH`. Then GEN against the highest speed of the port and of the GPU, both read first: `TXT_RUN_GEN_TOO_HIGH` (`gen-too-high`). A speed that can't be read is 0.

## Before

`show_state()`: the state lines as `status` shows them (`link_show()`): the link's speed and width, `TXT_LINK_NOW`, then for the port and the GPU, `TXT_LINK_DEVICE`, Link Control 2's target and autonomous speed changes, ASPM and L1 substates.
