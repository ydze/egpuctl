# What is installed

The files the package installs, what egpuctl makes outside it, and how to remove all of it.

## Installed files

| Path | Purpose |
| --- | --- |
| `/usr/bin/egpuctl` | The helper, owned by root, mode 0755 (S1) |
| `/usr/share/doc/egpuctl/` | README.md |
| `/usr/share/licenses/egpuctl/LICENSE` | The MIT license |
| `/usr/bin/egpuctl-tray` | The tray; it and the next three come with the tray |
| `/usr/share/applications/egpuctl-tray.desktop` | Its entry in the app menu |
| `/usr/share/knotifications6/egpuctl-tray.notifyrc` | Its notification events, so System Settings can configure them |
| `/usr/share/icons/hicolor/scalable/apps/egpuctl-tray.svg` | The app icon; the state icons are built into the program |

## Outside the package

- `/run/egpuctl/`: the lock record, the clock record and the run lock, gone at every reboot.
- The block file, `/etc/modprobe.d/egpuctl-block.conf`, the softdep file, `/etc/modprobe.d/egpuctl-softdep.conf`, and the GRUB line: made by `system --prepare`, removed by `system --restore`.
- The package carries neither file in `/etc/modprobe.d`: pacman would refuse to install over the files already on the user's computer, and prepare is needed anyway for the kernel parameters, which no package can carry.
- The GRUB file's backup, `/etc/default/grub.egpuctl-backup`, made by `system --prepare` before it adds the parameters, stays, as the user's copy of their file.
- `~/.config`: the tray's settings and, if the user turns it on, its autostart entry.

## Removing everything

- `sudo egpuctl system --restore` removes the driver blocks and kernel parameters, and `system --plan restore` shows first what it would remove; then `sudo pacman -R egpuctl` removes the programs.
- Settings in `~/.config` stay until the user deletes them.
