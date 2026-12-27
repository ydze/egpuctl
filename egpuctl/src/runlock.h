/**
 * @file runlock.h
 * @brief The run lock (H7): one egpuctl at a time changes the system.
 *
 * @details Takes an exclusive flock() on /run/egpuctl/lock, held until egpuctl exits, however it
 * exits, so it is never left behind; /run is emptied at every boot anyway. A second egpuctl that
 * would change the system stops with busy instead, whether it comes from a terminal or the tray.
 * /run/egpuctl also holds the lock record and the clock record (record.h): the first run of a boot
 * that takes the lock makes it, and each one makes sure it is a folder of root's that anyone can
 * read, whatever the umask, so the tray can read the records. It is needed so that two runs never
 * write the same registers and files at once. link --lock, link --unlock, clock --lock, clock
 * --unlock, system --prepare and system --restore take it right after the preflight check, before
 * anything else; status and the plans (--plan), which change nothing, don't.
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
 * @details Makes /run/egpuctl if it isn't there, sets its owner and permissions, opens the lock
 * file and takes an exclusive flock() on it without waiting. The lock stays held until egpuctl
 * exits. It is needed so that a second egpuctl that would change the system stops before it
 * changes anything. It is used by every command that changes the system, right after the
 * preflight check.
 *
 * @warning Stops egpuctl with busy if another egpuctl holds the lock, or, after the reason, with
 * "Could not take the run lock" if the folder or the file can't be made, opened or given its
 * permissions, or something else is in the place of either.
 */
void runlock_take(void);

#endif
