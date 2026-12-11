# egpuctl-tray, the C++23/Qt 6 tray

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

egpuctl-tray sits in Plasma's system tray and shows the eGPU's state at a glance. When the user clicks Start, it runs `link --lock GEN` through pkexec; Lock clocks and Unlock clocks run `clock` the same way, and Full status runs `status`. It runs as the user and holds no privileges. `link --unlock`, `system` and the plans stay terminal commands. It comes second, and is locked: the helper passed the week of cold boots on Dec 11, but the tray's own step list starts only when the user gives the go-ahead.

**States**

| State | When | What the user sees |
| --- | --- | --- |
| No box | The GPU isn't on the PCI bus: box off, unplugged or not authorized | Quiet icon, folded into the tray's hidden items |
| Box starting | The GPU appeared, or the box reconnected, within the settle time | Waiting icon and a countdown in the tooltip |
| Ready | Box present and settled, driver not loaded | Icon asks for attention; Start is enabled |
| Locking | `link --lock` is running | Progress from the helper's steps |
| Locked | The lock record says the lock worked, for this same GPU (its sysfs inode), and the driver is loaded | Normal icon; Gen, temperature, power and the clocks in the tooltip; Lock clocks and Unlock clocks enabled |
| Not responding | Locked, but nvidia-smi has stopped answering | Warning icon and a notification |
| Lock lost | The GPU disappeared or came back since the lock | Critical notification: don't use the eGPU, reboot |
| Driver loaded, no lock | The driver is loaded, but the lock record has no lock: none in this boot, or the unlock's | Warning: don't use the eGPU, reboot. Full status shows why: a block missing, or modprobe getting past it (the block's check) |
| Failed | The last lock stopped with an error: the result line of the tray's own run, or a failed lock record from one in a terminal | The reason and the next step, from the result code |

The main path runs No box, Box starting, Ready, Locking, Locked. Closing the password dialog (exit 126) returns from Locking to Ready, and so does `busy`, another egpuctl running from a terminal. Lock lost needs a reboot before the eGPU is used again.

Lock lost is the dangerous case. If the box reconnects while the driver is loaded, the driver can take the returning GPU without a lock, which is the setup that used to reset the laptop.

The unlock's record, from `link --unlock` in a terminal, needs no state of its own: with the driver not loaded the box is Ready, and the details window shows when the link was unlocked.

**Knowing when the box has settled.** The box drops and reconnects once or twice while it starts. So Ready means the GPU is present and no USB4 or PCI event has touched the eGPU path for the settle time: 20 s by default, adjustable. Events come from udev through libudev, which is part of systemd. At start-up the tray reads the current state from sysfs and the two records.

**Clocks.** In Locked, Lock clocks runs `pkexec /usr/bin/egpuctl clock --lock CLOCKS --json`, with CLOCKS from the settings, and Unlock clocks runs `clock --unlock --json`. The state stays Locked throughout: the clock record is a file of its own, so a clock command never hides the lock (under "The clock record"). The result comes as a notification, and the tooltip and the details window show the clock record: the clocks locked low, at the driver's defaults, or the last clock command FAILED and why. A replug makes the clock record stale along with the lock, which Lock lost covers.

**One call at a time.** While Start, a clock command or Full status runs, the other three are disabled. One started from a terminal meanwhile gets `busy`, and so does the tray's while a terminal run holds the run lock; then the tray says another egpuctl is running, and the state stays as it was.

**GPU numbers.** Only in Locked (and Not responding), one long-running `nvidia-smi --query-gpu=… --loop=2` process reports every 2 s: P-state, clocks, power, temperature, utilization, memory use, and link speed and width. Like `status`, the tray never wakes a GPU whose link may not be locked, as that can reset the laptop. It can't read Link Control 2 without root, so it trusts the lock record: never in Driver loaded, no lock, Failed or Lock lost. If nvidia-smi prints nothing for 10 s, the tray switches to Not responding and stops waiting for that process. Nothing NVIDIA is touched before the lock has loaded the driver.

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
