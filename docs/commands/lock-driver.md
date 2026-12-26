# The lock's steps 4 and 5, and its end

Steps 4 and 5 of `link --lock` (`docs/commands/lock.md`), as `lock.c` makes them: the driver loaded and checked, persistence mode on, and the end of a run that succeeded.

## 4/5, the driver

`load_driver()`, in this order:

1. The journal's sync (R4).
2. `modprobe --ignore-install nvidia NVreg_DynamicPowerManagement=0x00`, then the same without the parameter for `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`, modprobe's stdout and stderr kept, 60 s each (R1).
    - A module is loaded when its folder is in `/sys/module` and modprobe ended by itself, within its limit; one stopped at its limit, or left running, hasn't loaded.
    - One that hasn't loaded: what modprobe printed, if anything, as one warning; then nvidia stops the run, `TXT_LOCK_LOAD_FAILED` (`driver-load-failed`), and each of the others gives the warning `TXT_LOCK_MODULE_FAILED`.
3. `udevadm settle --timeout=30`, with a limit of 35 s, where udevadm is installed; then 2 s.
4. The target checked again (H1, `docs/commands/lock-recheck.md`).
5. `keep_path_awake()`: step 1's writes and warnings again, without its title or its check of the target.
6. Link Control 2 of the port and the GPU (`restore_lock()`): one that can't be read gives the warning `TXT_LOCK_LNKCTL2_UNREADABLE`; where its bits under the lock's mask no longer hold the lock, the warning `TXT_LOCK_LNKCTL2_CHANGED`, and the lock is written again; a write that fails only gives a warning.
7. ASPM (`aspm_off_again()`): where the port's or the GPU's is on, the warning `TXT_LOCK_ASPM_BACK`, and step 2's writes on every link again.
8. `check_driver()`: `link_alive()`, else `TXT_LOCK_GPU_LOST_AFTER_LOAD` (`gpu-lost-after-load`); a speed above GEN, the warning `TXT_LOCK_ABOVE_LOCK`; last `show_state()`.

## 5/5, the clocks

`set_clocks()`, titled `TXT_LOCK_STEP_CLOCKS` with `none`:

1. Without nvidia-smi, the warning `TXT_LOCK_SMI_MISSING`, and nothing more.
2. `nvidia-smi -pm 1`, its output discarded, 60 s (R1), else the warning `TXT_LOCK_PERSISTENCE_FAILED`.
3. `TXT_LOCK_DEFAULT_CLOCKS`: `clock` sets the clocks (`docs/commands/clock.md`).

## The end

`finish()`, in this order:

1. `TXT_LOCK_DONE`.
2. The lock record (`docs/commands/lock-record.md`).
3. The journal's sync (R4).
4. When stdout is a terminal, the closing text, `TXT_LOCK_READY`, through `output_closing()` (`docs/helper/output.md`): how to start games with prime-run, and where to look should the computer reset.
5. With `--json`, the result line, its text `TXT_LOCK_DONE`, without data.
