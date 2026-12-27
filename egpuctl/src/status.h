/**
 * @file status.h
 * @brief The status command: the lock, the blocks and the eGPU's link.
 *
 * @details Shows the lock record and the clock record, the software that fights over the eGPU,
 * the driver autoload blocks, then the eGPU's link and, with the driver loaded and the link
 * locked, nvidia-smi's numbers. It changes nothing, so it takes no run lock. With --json, the
 * result line carries what status found, as below; a register that can't be read gives null. It
 * is needed so that the user and the tray can see what state the eGPU, its link and the system
 * are in. It is used by egpuctl status, from a terminal or the tray.
 *
 * @par The result line's data
 * Each key of the result line's JSON, in the order status adds them:
 * @verbatim
 *   lock            the lock record, and whether the lock still applies: "state" is none,
 *                   unreadable, failed, applies, lost or unlocked, and with a record it can read,
 *                   its ok, code, text, gen, clocks, time, uptime and gpu
 *   clock           the clock record, as lock, but never unlocked: "state", and with a record it
 *                   can read, its ok, code, text, clocks, memory, graphics, time, uptime and gpu
 *   conflicts       the services that fight over the eGPU, such as "supergfxd"
 *   blocks          boot_blacklist and modprobe_block: whether each is active, and
 *                   modprobe_block_works: whether modprobe would load none of the four modules,
 *                   or null where the block file has no line or the check couldn't tell
 *   driver_loaded   whether the nvidia module is loaded
 *   gpu             the GPU's address, and whether it answers on the bus
 *   path            the PCI addresses from the GPU up to the root port
 *   link            speed and width now, gpu_max_speed and port_max_speed; the speeds are
 *                   generations
 *   ports           for the port and the GPU: address, target_speed, autonomous, aspm (ASPM
 *                   Control, 0-3) and l1ss (the enable bits of L1 PM Substates Control 1)
 *   nvidia          nvidia-smi's values as it printed them, or null when it didn't run, failed or
 *                   printed anything but one GPU's line
 * @endverbatim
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
 * @details Runs the preflight check, shows the records, the conflicts and the blocks, finds the
 * eGPU, reads and shows its link, and runs nvidia-smi only when the GPU answers and its link is
 * locked. It is needed for egpuctl status. It is used by main() for the status command.
 *
 * @param[in] args  The command line: the GPU given with --gpu, if any.
 *
 * @warning Stops, with the reason, where it can't go on: not root, kernel lockdown, no eGPU.
 */
void status_command(const struct args *args);

#endif
