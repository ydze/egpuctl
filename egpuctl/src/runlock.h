/**
 * @file runlock.h
 * @brief The run lock (H7): one egpuctl at a time changes the system.
 *
 * @details An exclusive flock() on a file in /run/egpuctl, held until egpuctl exits, however it
 * exits, so it is never left behind. It is needed so that two runs never write the same registers
 * and files at once: the second stops with busy. Every command that changes the system takes it
 * right after the preflight check; status and the plans, which change nothing, don't
 * (docs/helper/runlock.md).
 *
 * @see runlock.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_RUNLOCK_H
#define EGPUCTL_RUNLOCK_H

/** @brief The folder of the run lock and the records. */
constexpr char RUNLOCK_FOLDER[] = "/run/egpuctl";

/** @brief The run lock's file. */
constexpr char RUNLOCK_FILE[] = "/run/egpuctl/lock";

/**
 * @brief Takes the run lock, or stops egpuctl.
 *
 * @details Makes sure that /run/egpuctl is a folder of root's that anyone can read, then takes the
 * lock in it without waiting. It is needed so that a second egpuctl that would change the system
 * stops before it changes anything. It is used by every command that changes the system, right
 * after the preflight check.
 *
 * @warning Stops egpuctl with busy if another egpuctl holds the lock, or, after the reason, with
 * "Could not take the run lock" if the folder or the file can't be made, opened or given its
 * permissions, or something else is in the place of either.
 */
void runlock_take(void);

#endif
