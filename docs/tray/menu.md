# The tray's menu and window

What the user can open and set in the tray; when each item is enabled is in `docs/tray/states.md`.

- Menu: Start eGPU, Lock clocks, Unlock clocks, Details, Full status, Settings, Quit.
- Start, Lock clocks, Unlock clocks and Full status each ask for the password (`docs/interface/calling.md`).
- Details window: box and GPU, the PCI path, link speed now, the lock record (a lock, a failed lock or the unlock), the clock record, live numbers, and the last run's steps and warnings.
- Full status shows `status --json`'s messages and what its result line carries (`docs/interface/status-json.md`): the blocks and the block's check, the lock and whether it still applies, the clocks, the link's registers and nvidia-smi's numbers.
- Settings: GEN for Start (default 4), CLOCKS for Lock clocks, the settle time, and Start at login, which writes or removes `~/.config/autostart/egpuctl-tray.desktop`.
- CLOCKS offers exactly what `clock --lock` takes, now `low` and `none` (default `low`), so a value `clock` gains joins the setting with it.
- Notifications go through KDE's own system, so System Settings controls them: box ready, lock done, lock failed, lock lost, not responding, clocks locked or back at the defaults, clock command failed.
