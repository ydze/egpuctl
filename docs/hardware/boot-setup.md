# The user's computer's boot setup

What the user's computer boots with now, egpuctl's files among them, and what else acts on the eGPU, as read without root on Dec 19.

## egpuctl's files

- `/etc/modprobe.d`, kmod's folder, holds egpuctl's two files alone, root's and 0644, each `host.h`'s text byte for byte (`sha256sum`): `egpuctl-block.conf` of 545 bytes and `egpuctl-softdep.conf` of 679.
- `/etc/default/grub` has `GRUB_CMDLINE_LINUX_DEFAULT` in line 6, in single quotes, with the parameters first, once; `GRUB_CMDLINE_LINUX` is empty.
- There is no backup of it, as prepare found the parameters in place; but an unmerged `grub.pacnew` of Oct 28 lacks them, so merging it as it is would drop them, and prepare would add them back.
- `/boot/grub/grub.cfg` is root's alone (0600); `/boot` is a folder on the root btrfs subvolume, and grub-btrfs is installed.
- The locale is en_US.UTF-8, so the `LC_ALL=C` that update-grub gets changes no text in the menu.
- `/proc/cmdline` has the parameters, and thunderbolt's `clx` reads N.

## Nothing loads the driver at boot

- No NVIDIA module in modules-load.d or in mkinitcpio's settings (`MODULES=(crc32c)`, no drop-ins).
- nvidia-persistenced and nvidia-powerd are disabled, and supergfxd disabled and inactive.
- nvidia-utils.conf blacklists nouveau, which no boot in the journal has loaded.
- The boot image, `/boot/initramfs-7.4-x86_64.img`, was built by the update of Dec 19, before prepare, and mkinitcpio's `modconf` hook copies /etc/modprobe.d into it; so it most likely holds the old block file and the softdep file's old text until it is built again, by the next kernel or driver update or `mkinitcpio -P` (root's alone, 0600, so not read).
- That is harmless, and prepare and restore need not rebuild it: it holds no NVIDIA module, the old file has the same install lines, and once the boot switches to the real root, /etc/modprobe.d applies.

## What else acts on the eGPU

- `thunderbolt.host_reset=0` on the kernel command line since the boot of Oct 12 at 21:39, the evening the NVIDIA driver was first installed, which the user's report for kernel bug 221319 says "separately fixes a link reset during boot".
- `usbcore.autosuspend=-1` since Sep 23, before the box.
- supergfxctl, installed since Jun 2025, brings `/usr/lib/udev/rules.d/90-supergfxd-nvidia-pm.rules`, which sets power/control `auto` on an NVIDIA VGA or 3D controller when a driver binds; so it acts in every lock's step 4, and `keep_path_awake()` sets `on` again after `udevadm settle` (`docs/commands/lock-driver.md`).
- nvidia-utils' suspend, resume and hibernate services are enabled, as the package leaves them.
- Nothing of the script egpuctl replaced is left, in any of its versions: none of its files in /etc, its systemd unit or its udev rule; `/usr/local/sbin` and `/usr/local/lib` are empty; no file in /etc, /usr/local or the systemd and udev folders names it, `setpci` or `CAP_EXP`; the kernel parameters it added stay, as they are the ones egpuctl uses.
