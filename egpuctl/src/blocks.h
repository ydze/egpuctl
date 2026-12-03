// blocks.h - the driver autoload blocks: system --prepare puts them in place and system --restore
// removes them, as v4's cmd_prepare() with apply_blocks() and cmd_uninstall() with
// remove_blocks() do.
//
//   the block file     /etc/modprobe.d/egpu-linklock.conf with v4's text, which makes every
//                      automatic attempt to load the NVIDIA driver fail (udev, and apps that load
//                      it through nvidia-modprobe)
//   the softdep file   /etc/modprobe.d/egpuctl-softdep.conf (since step 17), without which
//                      modprobe skips the block file's install line of a module with a softdep
//   the parameters     at the start of GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub: the boot
//                      blacklist for the driver, and thunderbolt.clx=0 (grub.h)
//   the GRUB menu      /boot/grub/grub.cfg, rebuilt from that file, so the parameters take hold
//                      at the next boot
//
// restore also removes the boot service of egpu-linklock v3 and v4, if it is still there, but
// leaves their copy of themselves in /usr/local/sbin, and says so (settled in step 10).
//
// Both take the run lock (runlock.h) after v4's preflight, so no other egpuctl changes the
// system meanwhile. Their dry runs, system --plan prepare and --plan restore, read what they
// read and stop where they stop, but change nothing and take no run lock.

#ifndef EGPUCTL_BLOCKS_H
#define EGPUCTL_BLOCKS_H

#include "args.h"

// system --prepare: puts in place what is missing, then gives the result. With args->plan it
// says what it would change, and changes nothing. Stops with v4's message where v4 stopped.
void blocks_prepare(const struct args *args);

// system --restore: removes the boot service, the blocks and the parameters, rebuilds the menu,
// then gives the result. With args->plan it says what it would change, and changes nothing
// (new in step 18). Stops with v4's message where v4's uninstall stopped.
void blocks_restore(const struct args *args);

#endif
