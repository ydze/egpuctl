# egpuctl-tray, the C++23/Qt6 tray

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

egpuctl-tray sits in Plasma's system tray and shows the eGPU's state at a glance. When the user clicks Start, it runs the helper through pkexec. It runs as the user and holds no privileges. It comes second: its own step list starts once the helper has passed the week of cold boots.

**States**

| State | When | What the user sees |
| --- | --- | --- |
| No box | The GPU isn't on the PCI bus: box off, unplugged or not authorized | Quiet icon, folded into the tray's hidden items |
| Box starting | The GPU appeared, or the box reconnected, within the settle time | Waiting icon and a countdown in the tooltip |
| Ready | Box present and settled, driver not loaded | Icon asks for attention; Start is enabled |
| Locking | The helper is running | Progress from the helper's steps |
| Locked | The state file says the lock worked, for this same GPU, and the driver is loaded | Normal icon; Gen, temperature and power in the tooltip |
| Not responding | Locked, but nvidia-smi has stopped answering | Warning icon and a notification |
| Lock lost | The GPU disappeared or came back since the lock | Critical notification: don't use the eGPU, reboot |
| Driver loaded, no lock | The driver is loaded but no lock was recorded | Warning, with v4's explanation of which block is missing |
| Failed | The last run stopped with an error | The reason and the next step, from the result code |

The main path runs No box, Box starting, Ready, Locking, Locked. Closing the password dialog (exit 126) returns from Locking to Ready. Lock lost needs a reboot before the eGPU is used again.

Lock lost is the dangerous case. If the box reconnects while the driver is loaded, the driver can take the returning GPU without a lock, which is the setup that used to reset the laptop.

**Knowing when the box has settled.** The box drops and reconnects once or twice while it starts. So Ready means the GPU is present and no USB4 or PCI event has touched the eGPU path for the settle time: 20 s by default, adjustable. Events come from udev through libudev, which is part of systemd. At start-up the tray reads the current state from sysfs.

**GPU numbers.** Only once the driver is loaded, one long-running `nvidia-smi --query-gpu=… --loop=2` process reports every 2 s: P-state, clocks, power, temperature, utilization, memory use, and link speed and width. If it prints nothing for 10 s, the tray switches to Not responding and stops waiting for that process. Nothing NVIDIA is touched before the driver loads.

**Menu and window**

- Menu: Start eGPU, Details, Full status (asks for the password), Settings, Quit.
- Details window: box and GPU, the PCI path, link speed now, the lock record, live numbers, and the last run's steps and warnings.
- Settings: GEN and CLOCKS for Start (default 4 and none), the settle time, and Start at login.
- Notifications go through KDE's own system, so System Settings controls them: box ready, lock done, lock failed, lock lost, not responding.

**How it's written**

- One thread. QProcess for pkexec and nvidia-smi, QSocketNotifier for udev, QTimer, QFileSystemWatcher for the state file. No blocking calls: no `waitForFinished()`, no dialog `exec()`.
- The state logic is a plain class fed with events and a clock, so tests can replay a box start-up with drops, without hardware.
- KStatusNotifierItem for the tray icon and its Plasma states; KNotification for notifications. The tray must survive a Plasma restart.
- No exception leaves a slot; core logic returns `std::expected`. Qt types wherever code touches Qt, standard types inside the core.
- Each QObject has one owner: its Qt parent or a `std::unique_ptr`. Every signal connection to a lambda names a context object.
- Every text it shows lives in one file, as in the helper.
- Settings live in `~/.config`. Start at login writes or removes `~/.config/autostart/egpuctl-tray.desktop`.
- At start it checks `egpuctl version --json` for interface 1 and refuses to run the helper on a mismatch.
- The desktop runs at 200% scale, so icons are SVG.
- Release builds only ever start `/usr/bin/egpuctl` (T2). Test builds may point at a helper in the build folder.
