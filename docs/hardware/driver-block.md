# The driver blocks

The link must be locked before the driver loads, and the lock runs by hand after login, so nothing may load the driver at boot.
Two blocks keep it from loading on its own, and the softdep file makes the first one work; `system --prepare` makes all three, and `system --restore` removes them (`docs/commands/system.md`).

- The block for apps, in the block file, `/etc/modprobe.d/egpuctl-block.conf`: `install nvidia /bin/false`, and the same for `nvidia_modeset`, `nvidia_drm` and `nvidia_uvm`. It stops udev and nvidia-modprobe; the lock loads the modules with `modprobe --ignore-install`.
- The kernel parameters, `modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0`, at the start of `GRUB_CMDLINE_LINUX_DEFAULT` in `/etc/default/grub`: the boot blacklist, and `thunderbolt.clx=0`, which turns off USB4 low-power states.
- The softdep file, `/etc/modprobe.d/egpuctl-softdep.conf`: an empty `softdep MODULE pre:` for each of the four.
- Not chosen: one file, `egpuctl.conf`, for both the block file's lines and the softdep file's.

The boot blacklist stops only a load by an alias, such as udev's; a load by name, such as nvidia-modprobe's `modprobe nvidia`, is stopped only by the install line.
`status` and the lock ask modprobe itself whether a load would get past the block for apps: the block's check (`docs/commands/block-check.md`).

## Why the softdep file

modprobe skips a module's install line when the module has a softdep (kmod's `ignorecmd`).
Of a module's softdep lines it takes only the first, reading its files sorted by name across its folders, `modules.softdep` from the module folder among them (kmod 34's libkmod-config.c and libkmod-module.c).
nvidia.ko 620 brings a softdep of its own, `pre:` crypto modules in `modules.softdep`, and `/usr/lib/modprobe.d/nvidia-utils.conf` another, `softdep nvidia post: nvidia-uvm nvidia-drm`, in 615 already.
The softdep file's name sorts before both, so its empty softdeps come first, and modprobe runs the install lines.
`--ignore-install` skips the module's own softdeps either way, so `link --lock` loads the modules all the same.
Not chosen: a copy of nvidia-utils.conf in /etc without its softdep, with a warning when the packaged one changes, as nvidia.ko's own softdep comes first anyway.

## Why the lock runs by hand

The box drops and reconnects once or twice while it starts, and where the driver had loaded by then, the login screen hung.
So the user locks by hand after logging in, once the box has settled, with `sudo egpuctl link --lock 4`.
Not chosen: a lock at boot, by a udev rule that started a systemd unit whenever the GPU appeared, which hung the login screen in this way.
