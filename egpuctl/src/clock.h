/**
 * @file clock.h
 * @brief clock --lock CLOCKS and clock --unlock: the GPU's graphics and memory clocks, set through
 * nvidia-smi from the driver's own list of the clocks it supports.
 *
 * @details Locks both clocks at the lowest pair the driver lists, or puts both back at the
 * driver's defaults, as below. It never sets the power limit. First it takes the run lock (H7),
 * so it can't run while link --lock loads the driver. Then its checks: nvidia-smi runs only where
 * status would run it, on a GPU whose driver is loaded, that answers on the bus, and whose link is
 * locked, as waking a GPU on a link that isn't locked can change the link's speed, which resets the
 * computer. Every nvidia-smi call has a time limit (R1). The journal is synced before the first
 * change and at the end (R4). From the first change to the end, Ctrl+C and termination signals
 * are held (R3), so it never stops with one clock set and the other not: the command finishes as
 * it would have, and one that came is a warning before the last message, or is dropped without a
 * word where the command fails. Once it has asked nvidia-smi to change a clock, how it ended goes
 * into the clock record (record.h), on success or failure; a command that stops before that, in its
 * checks or as it reads the driver's list, changed nothing and leaves the record as it was. Its
 * plan (clock --plan lock CLOCKS, clock --plan unlock) does every check, reads the driver's list
 * for low, and shows the nvidia-smi calls it would make; it changes nothing, takes no run lock and
 * writes no record. It is needed to hold the GPU at its lowest clocks when the user asks for them,
 * apart from the lock, and to give them back to the driver. It is run from a terminal or the tray,
 * once link --lock has locked the link and loaded the driver.
 *
 * @par What each command does
 * @verbatim
 *   clock --lock low    the lowest memory clock the driver lists, and the lowest graphics clock
 *                       it lists with that one: nvidia-smi -i GPU -lmc M,M, then -lgc G,G.
 *                       Both or neither: where either fails, both go back to the driver's
 *                       defaults, -rmc then -rgc, and the command fails.
 *   clock --lock none   the driver's defaults, as clock --unlock
 *   clock --unlock      nvidia-smi -i GPU -rmc, then -rgc, each tried whatever the other did
 * @endverbatim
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
 * @details Runs the preflight check, takes the run lock unless it is a plan, does the checks, then
 * locks the clocks low or puts them back at the driver's defaults, as clock.h says. It is needed
 * for egpuctl clock. It is used by main() for the clock command, as args_parse() found it.
 *
 * @param[in] args  The command line: the action, CLOCKS, --gpu and whether it is a plan.
 *
 * @warning Stops egpuctl with its message where a check fails, the driver's list can't be read, or
 * a clock couldn't be set or put back.
 */
void clock_command(const struct args *args);

#endif
