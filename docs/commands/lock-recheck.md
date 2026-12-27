# The lock's target checked again (H1)

The lock checks its target again before each step's writes, steps 1, 2 and 3; right before the retrain, which follows the waits and the sync; and before step 4's writes, once the driver is loaded.
Its plan makes the same checks but the last, as it loads no driver.

## What it checks

1. The GPU's sysfs folder must be the one the checks found, by its inode (`record_inode()`, as the lock record keeps it): a box that drops and comes back puts new devices at the same addresses, with the same IDs and their registers as they start out, and only the inode tells.
2. The GPU must answer with NVIDIA's vendor ID.
3. Its path, found again, must have the same port above it.
4. That port must be a switch downstream port, unless `--force`.

## Before loading the driver

The failures, with the code `gpu-changed`: `TXT_LOCK_GPU_GONE`, `TXT_LOCK_GPU_SILENT` and `TXT_LOCK_PORT_MOVED`, each ending in `TXT_LOCK_CHANGED_END`; for the port, the checks' own two failures again (`docs/commands/lock.md`).

## Once the driver is loaded

The lock is lost when the target changed, so the failures say to reboot, with the code `gpu-lost-after-load`, for which the tray too shows a reboot as the next step:

- `TXT_LOCK_GPU_GONE_LOADED`, and `TXT_LOCK_PORT_CHANGED_LOADED` for a port whose path or type changed, each ending in `TXT_LOCK_LOST_END`.
- A GPU that doesn't answer: step 4's own `TXT_LOCK_GPU_LOST_AFTER_LOAD`.
