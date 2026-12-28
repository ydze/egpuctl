/**
 * @file lock.h
 * @brief link --lock GEN, which locks the eGPU's link and loads the driver, and link --unlock.
 *
 * @details link --lock checks the system, keeps the path to the GPU awake, turns ASPM and L1
 * substates off on it, locks the GPU's link at GEN, loads the driver and turns persistence mode on;
 * link --unlock puts the link's registers back at the PCIe defaults (docs/commands/lock.md,
 * docs/commands/unlock.md). The lock is needed because the eGPU's link must hold one speed before
 * the NVIDIA driver loads: a link that changes its speed resets the computer. link --lock is run
 * once per boot, from a terminal or the tray, after system --prepare has blocked automatic loading
 * of the driver; link --unlock when the lock is to be taken away without a reboot.
 *
 * @see lock.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_LOCK_H
#define EGPUCTL_LOCK_H

#include "args.h"

/**
 * @brief Runs link --lock, or with args->plan its plan, then gives the result line.
 *
 * @details Runs the checks, then the five steps; a plan goes through the same, but shows each write
 * and program instead, and changes nothing (H6). It is needed because the driver may load only on a
 * link that holds the lock (H5). It is used by main() for link --lock and link --plan lock, as
 * args_parse() found them.
 *
 * @param[in] args  The command line: GEN, --gpu, --force and whether it is a plan.
 *
 * @warning Stops, with the reason, where a check fails or a step can't be done; from step 1 on,
 * the lock record says how it ended.
 */
void lock_command(const struct args *args);

/**
 * @brief Runs link --unlock, or with args->plan its plan, then gives the result line.
 *
 * @details Puts Link Control 2 of the port and the GPU back at the PCIe defaults, both or neither,
 * with Ctrl+C and termination signals held meanwhile (R3). The link isn't retrained, so it keeps
 * its speed until it next trains. An unlock that fails leaves the lock record as it was; a plan
 * shows the two writes and changes nothing (H6). It is needed to take the lock away without a
 * reboot. It is used by main() for link --unlock and link --plan unlock.
 *
 * @param[in] args  The command line: --gpu, --force and whether it is a plan.
 *
 * @warning Runs only while no driver is at work on the GPU: the NVIDIA driver loaded, or the GPU
 * bound to any driver, stops it, as the link could then change speed, which resets the computer; a
 * reboot unlocks it then.
 */
void unlock_command(const struct args *args);

#endif
