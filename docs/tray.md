# egpuctl-tray, the C++23/Qt 6 tray

Its states, what it watches and what it runs are in `docs/tray/`.

**Menu and window**

- Menu: Start eGPU, Lock clocks, Unlock clocks, Details, Full status, Settings, Quit. Start, Lock clocks, Unlock clocks and Full status each ask for the password.
- Details window: box and GPU, the PCI path, link speed now, the lock record (a lock, a failed lock or the unlock), the clock record, live numbers, and the last run's steps and warnings.
- Full status runs `pkexec /usr/bin/egpuctl status --json` and shows its messages and what its result line carries: the blocks and the block's check, the lock and whether it still applies, the clocks, the link's registers and nvidia-smi's numbers.
- Settings: GEN for Start (default 4), CLOCKS for Lock clocks, the settle time, and Start at login. CLOCKS offers what `clock --lock` takes, today `low` and `none` (default `low`); `clock` is to get more values later, and the setting with it.
- Notifications go through KDE's own system, so System Settings controls them: box ready, lock done, lock failed, lock lost, not responding, clocks locked or back at the defaults, clock command failed.

**How it's written**

- One thread. QProcess for pkexec and nvidia-smi, QSocketNotifier for udev, QTimer, QFileSystemWatcher for the lock record and the clock record in `/run/egpuctl`, which egpuctl makes on its first run in a boot. No blocking calls: no `waitForFinished()`, no dialog `exec()`.
- The state logic is a plain class fed with events, the records and a clock, so tests can replay a box start-up with drops, without hardware.
- The tray reads both records as strictly as `status` does (under State file and The clock record). A record it can't read, a damaged file say, is shown as unreadable and counts as no lock: no Locked state, and no nvidia-smi. With the driver loaded that is Driver loaded, no lock; without it, Ready, and Start writes a new record.
- KStatusNotifierItem for the tray icon and its Plasma states; KNotification for notifications. The tray must survive a Plasma restart.
- No exception leaves a slot; core logic returns `std::expected`. Qt types wherever code touches Qt, standard types inside the core.
- Each QObject has one owner: its Qt parent or a `std::unique_ptr`. Every signal connection to a lambda names a context object.
- Every text it shows lives in one file, as in the helper.
- Settings live in `~/.config`. Start at login writes or removes `~/.config/autostart/egpuctl-tray.desktop`.
- At start it runs `/usr/bin/egpuctl version --json` as the user, which needs no root, checks for interface 1 and refuses to run the helper on a mismatch.
- The desktop runs at 200% scale, so icons are SVG.
- Release builds only ever start `/usr/bin/egpuctl` (T2). Test builds may point at a helper in the build folder.
