/**
 * @file blocks.h
 * @brief The driver autoload blocks: system --prepare puts them in place, system --restore
 * removes them.
 *
 * @details prepare writes the block file and the softdep file, adds the kernel parameters to the
 * GRUB file and rebuilds the GRUB menu; restore undoes each of them (docs/hardware/driver-block.md,
 * docs/commands/system.md). The blocks are needed because the NVIDIA driver must not load before
 * link --lock has locked the link: the driver can change the link's speed, which resets the
 * computer. prepare is run once, when egpuctl is set up, and restore when it is taken away.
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
 * @details What is in place already stays as it is (docs/commands/prepare.md); a plan shows what
 * prepare would do, and changes nothing (H6). It is needed to set the system up for link --lock. It
 * is used by main() for system --prepare and system --plan prepare.
 *
 * @param[in] args  The command line: whether it is a plan.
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
 * @details The menu is rebuilt always, whatever was there to remove (docs/commands/restore.md); a
 * plan shows what restore would do, and changes nothing (H6). It is needed to undo system
 * --prepare, so that the computer boots as it would without egpuctl. It is used by main() for
 * system --restore and system --plan restore.
 *
 * @param[in] args  The command line: whether it is a plan.
 *
 * @warning Stops where it can't go on: a file it can't remove or write, /etc/default/grub
 * missing or unreadable, or a GRUB menu it can't rebuild. What it changed before that stays.
 */
void blocks_restore(const struct args *args);

#endif
