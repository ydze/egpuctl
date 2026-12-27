# The lock's steps 1 to 3

Steps 1 to 3 of `link --lock` (`docs/commands/lock.md`), as `lock.c` makes them: the path kept awake, ASPM and L1 substates off, and the lock.

## The writes

- They are silent: what they did shows in the lines that follow them, and a plan shows each one instead (`docs/commands/lock-plan.md`).
- A register that can't be read isn't written (H3): the warning `TXT_LOCK_CANNOT_WRITE`, with `TXT_LOCK_NOT_ANSWERING` (all ones, or its capability where none can be) or `TXT_LOCK_NO_REGISTER` (no PCI Express capability).
- A write that fails gives the same warning, with `TXT_LOCK_WRITE_REFUSED`.
- After either, the run goes on where the write was for ASPM or L1 substates, and stops where it was for the lock or the retrain, with `TXT_LOCK_LNKCTL2_FAILED` or `TXT_LOCK_RETRAIN_FAILED` (`write-failed`), so the driver never loads without the lock.

## 1/5, the path awake

`keep_awake()`:

1. `power/control` gets `on` on every device on the path, then on every function of the GPU, through `sysfs_write()` (`docs/helper/parts.md`); a device whose file egpuctl may not write is passed over without a word.
2. A write that fails gives the warning `TXT_LOCK_AWAKE_FAILED`.
3. Then each device on the path must be in D0, else the warning `TXT_LOCK_NOT_D0`; a `power_state` that isn't there is passed over, and one that can't be read shows as `TXT_LOCK_UNREADABLE`.

## 2/5, ASPM and L1 substates off

On every real link of the path, one below a root port or a switch downstream port:

1. The ASPM bits of Link Control (mask `0x0003`) on every function of the device side, then on the port.
2. Then, in the same order, on each that has the L1 PM Substates capability, the enable bits in its Control 1 (`ECAP_L1PM+08.l`, mask `0x0000000f`); its Capabilities register, at `+04`, only says what the device can do and is read-only.
3. Then, outside a plan, each link as it is now, `report_link()`: `TXT_LOCK_LINK`, with the port's ASPM, the device's, and the device's L1 substates.

## 3/5, the lock

`lock_link()`, in this order:

1. Link Control 2 gets `0x20 | GEN` under mask `0x002f`, on the port, then on the GPU, the signals held from here (R3, `docs/commands/lock-signals.md`).
2. `wait_training()`, for training to end: the Link Training bit (`0x0800` of Link Status), polled every 0.1 s, 40 polls at most (R1); a link still training, or a Link Status that can't be read, gives the warning `TXT_LOCK_STILL_TRAINING`.
3. The journal's sync (R4), so that a reset in the retrain leaves the journal up to there, step 3's title and its warnings included; then the target checked again (H1).
4. Retrain Link (`0x0020` of Link Control) on the port.
5. 0.1 s, then `wait_training()` again, else the warning `TXT_LOCK_TRAINING_TIMEOUT`; then 0.3 s.
6. `link_alive()`, the GPU answering with vendor ID `0x10de`, and Data Link Layer Link Active where the port reports it; else `TXT_LOCK_GPU_LOST` (`gpu-lost-after-retrain`).
7. The GPU's speed: above GEN, `TXT_LOCK_NOT_TAKEN` (`lock-not-taken`); below it, the warning `TXT_LOCK_BELOW_GEN`.
8. `show_state()`, the lines of Before; on the user's computer, those of Nov 22 (`docs/hardware/egpu-readings.md`).
