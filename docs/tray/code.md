# How the tray is written

egpuctl-tray's design in C++23, Qt 6 and KDE Frameworks 6; what it shows is in the other files of `docs/tray/`.

## Structure

- One thread: QProcess for pkexec and nvidia-smi, QSocketNotifier for udev, QTimer, and QFileSystemWatcher for the lock record and the clock record.
- `/run/egpuctl`, which holds the records, is there only after egpuctl's first run in a boot (`docs/helper/runlock.md`).
- No blocking calls: no `waitForFinished()`, no dialog `exec()`.
- The state logic is a plain class fed with events, the records and a clock, so its tests replay event sequences without hardware (`docs/testing/unit.md`).
- KStatusNotifierItem for the tray icon and its Plasma states; KNotification for notifications.
- The tray must survive a Plasma restart.
- Icons are SVG, as the desktop runs at 200% scale (`docs/hardware/computer.md`).

## The records

- The tray reads both records as strictly as `status` does (`docs/interface/lock-record.md`, `docs/interface/clock-record.md`).
- A record it can't read, such as a damaged file, is shown as unreadable and counts as no lock: no Locked state, and no nvidia-smi.
- With the driver loaded, the state is then "Driver loaded, no lock"; without it, "Ready", and Start writes a new record.

## Code

- No exception leaves a slot; core logic returns `std::expected`.
- Qt types wherever code touches Qt, standard types inside the core.
- Each QObject has one owner: its Qt parent or a `std::unique_ptr`.
- Every signal connection to a lambda names a context object.
- Every text it shows lives in one file, as in the helper.
- Release builds only ever start `/usr/bin/egpuctl` (T2).
- Test builds may point at a helper in the build folder.
