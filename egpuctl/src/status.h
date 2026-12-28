/**
 * @file status.h
 * @brief The status command: the lock, the blocks and the eGPU's link.
 *
 * @details Shows the records and whether they still apply, the software that fights over the eGPU,
 * the driver autoload blocks, the eGPU's link and nvidia-smi's numbers (docs/commands/status.md);
 * with --json, the result line carries what it found (docs/interface/status-json.md). It is needed
 * so that the user and the tray can see what state the eGPU, its link and the system are in. It is
 * used by egpuctl status, from a terminal or the tray.
 *
 * @see status.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_STATUS_H
#define EGPUCTL_STATUS_H

#include "args.h"

/**
 * @brief Shows the status, then gives the result.
 *
 * @details It changes nothing, so it takes no run lock (H7), and it runs nvidia-smi only when the
 * GPU answers and its link is locked. It is needed for egpuctl status. It is used by main() for the
 * status command.
 *
 * @param[in] args  The command line: the GPU given with --gpu, if any.
 *
 * @warning Stops, with the reason, where it can't go on: not root, kernel lockdown, no eGPU.
 */
void status_command(const struct args *args);

#endif
