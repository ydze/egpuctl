# The tray's states

egpuctl-tray sits in Plasma's system tray and shows the eGPU's state at a glance.

| State | When | What the user sees |
| --- | --- | --- |
| No box | The GPU isn't on the PCI bus: box off, unplugged or not authorized | Quiet icon, folded into the tray's hidden items |
| Box starting | The GPU appeared, or the box reconnected, within the settle time (`docs/tray/watching.md`) | Waiting icon and a countdown in the tooltip |
| Ready | Box present and settled, driver not loaded | Icon asks for attention; Start is enabled |
| Locking | `link --lock` is running | Progress from the helper's steps |
| Locked | The lock record says the lock worked, for this same GPU (its sysfs inode), and the driver is loaded | Normal icon; Gen, temperature, power and the clocks in the tooltip; Lock clocks and Unlock clocks enabled |
| Not responding | Locked, but nvidia-smi has stopped answering | Warning icon and a notification |
| Lock lost | The GPU disappeared or came back since the lock | Critical notification: don't use the eGPU, reboot |
| Driver loaded, no lock | The driver is loaded, but the lock record has no lock: none in this boot, or the unlock's | Warning: don't use the eGPU, reboot. Full status shows why: a block missing, or modprobe getting past it (the block's check) |
| Failed | The last lock stopped with an error: the result line of the tray's own run, or a failed lock record from one in a terminal | The reason and the next step, from the result code |

## Between them

- The main path runs No box, Box starting, Ready, Locking, Locked.
- Closing the password dialog (exit 126) returns from Locking to Ready, and so does `busy`, another egpuctl running from a terminal.
- Lock lost needs a reboot before the eGPU is used again.
- Lock lost is the dangerous case: if the box reconnects while the driver is loaded, the driver can take the returning GPU without a lock, the setup that resets the user's computer (`docs/hardware/link-fix.md`).
- The unlock's record, from `link --unlock` in a terminal, needs no state of its own: with the driver not loaded the box is Ready, and the details window shows when the link was unlocked.
