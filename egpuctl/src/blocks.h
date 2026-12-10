/**
 * @file blocks.h
 * @brief The driver autoload blocks: system --prepare puts them in place, system --restore
 * removes them.
 *
 * @details prepare puts the four things below in place, in that order, and restore takes them
 * away again. Both take the run lock (runlock.h) right after the preflight check, so no other
 * egpuctl changes the system meanwhile. Their dry runs, system --plan prepare and --plan restore,
 * read what they read and stop where they stop, but change nothing and take no run lock. The
 * blocks are needed because the NVIDIA driver must not load before link --lock has locked the
 * link: the driver can change the link's speed, which resets the laptop. prepare is run once,
 * when egpuctl is set up, and restore when it is taken away.
 *
 * @par What prepare puts in place
 * @verbatim
 *   the block file     /etc/modprobe.d/egpu-linklock.conf, which makes every automatic attempt
 *                      to load the NVIDIA driver fail (udev, and apps that load it through
 *                      nvidia-modprobe)
 *   the softdep file   /etc/modprobe.d/egpuctl-softdep.conf, without which modprobe skips the
 *                      block file's install line of a module with a softdep
 *   the parameters     at the start of GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub: the boot
 *                      blacklist for the driver, and thunderbolt.clx=0 (grub.h)
 *   the GRUB menu      /boot/grub/grub.cfg, rebuilt from that file, so the parameters take hold
 *                      at the next boot
 * @endverbatim
 *
 * @see blocks.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_BLOCKS_H
#define EGPUCTL_BLOCKS_H

#include "args.h"

/**
 * @brief system --prepare: puts in place what is missing, then gives the result.
 *
 * @details Writes the block file and the softdep file unless each already holds its text, adds
 * the parameters to /etc/default/grub after a backup unless they are there, and rebuilds the GRUB
 * menu unless it has them. With args->plan it says what it would change, and the lines of
 * /etc/default/grub it would change as they would read, and changes nothing. It is needed to set
 * the system up for link --lock. It is used by main() for system --prepare and system --plan
 * prepare.
 *
 * @param[in] args  The command line: whether it is a dry run.
 *
 * @warning Stops where it can't go on: /etc/default/grub missing, unreadable or without
 * GRUB_CMDLINE_LINUX_DEFAULT, a file it can't write, or a GRUB menu it can't rebuild. What it
 * changed before that stays.
 */
void blocks_prepare(const struct args *args);

/**
 * @brief system --restore: removes the blocks and the parameters, rebuilds the menu, then gives
 * the result.
 *
 * @details Removes the block file and the softdep file, removes the parameters from
 * /etc/default/grub and always rebuilds the GRUB menu. With args->plan it says what it would
 * change, and changes nothing. It is needed to undo system --prepare, so that the laptop boots as
 * it would without egpuctl. It is used by main() for system --restore and system --plan restore.
 *
 * @param[in] args  The command line: whether it is a dry run.
 *
 * @warning Stops where it can't go on: a file it can't remove or write, /etc/default/grub
 * missing or unreadable, or a GRUB menu it can't rebuild. What it changed before that stays.
 */
void blocks_restore(const struct args *args);

#endif
