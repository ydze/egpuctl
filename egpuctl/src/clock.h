/**
 * @file clock.h
 * @brief clock --lock CLOCKS and clock --unlock: the GPU's graphics and memory clocks, set through
 * nvidia-smi from the driver's own list of the clocks it supports.
 *
 * @details clock --lock low locks the memory clock at the lowest the driver lists, and the graphics
 * clock at the lowest it lists with that one, both or neither; clock --lock none and clock --unlock
 * put both back at the driver's defaults. The power limit is never touched
 * (docs/commands/clock.md). It is needed to hold the GPU at its lowest clocks when the user asks
 * for them, apart from the lock, and to give them back to the driver. It is run from a terminal or
 * the tray, once link --lock has locked the link and loaded the driver.
 *
 * @see clock.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_CLOCK_H
#define EGPUCTL_CLOCK_H

#include "args.h"

/**
 * @brief Runs clock --lock or --unlock, or with args->plan its plan, then gives the result line.
 *
 * @details Runs the checks, then the changes; a plan does the same, but shows the nvidia-smi calls
 * that would change a clock instead of making them. It is needed for egpuctl clock. It is used by
 * main() for the clock command, as args_parse() found it.
 *
 * @param[in] args  The command line: the action, CLOCKS, --gpu and whether it is a plan.
 *
 * @warning Stops egpuctl with its message where a check fails, the driver's list can't be read, or
 * a clock couldn't be set or put back.
 */
void clock_command(const struct args *args);

#endif
