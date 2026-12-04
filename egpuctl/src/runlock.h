// runlock.h - the run lock (H7): one egpuctl at a time changes the system.
//
// link --lock, clock --lock, clock --unlock (since step 19), system --prepare and system
// --restore take it right after v4's preflight, before anything else; status and the dry runs
// (--plan), which change nothing, don't. It is an exclusive flock() on /run/egpuctl/lock, held
// until egpuctl exits, however it exits, so it is never left behind; /run is emptied at every
// boot anyway. A second egpuctl that would change the system stops with busy instead, whether
// it comes from a terminal or the tray.
//
// /run/egpuctl holds the lock, the lock record and the clock record (record.h). The first
// egpuctl of a boot makes it, and each one makes sure it is a folder of root's that anyone can
// read, whatever the umask, so the tray can read the records.

#ifndef EGPUCTL_RUNLOCK_H
#define EGPUCTL_RUNLOCK_H

constexpr char RUNLOCK_FOLDER[] = "/run/egpuctl";
constexpr char RUNLOCK_FILE[] = "/run/egpuctl/lock";

// Takes the run lock, or stops egpuctl: with busy if another egpuctl holds it, or, after the
// reason, with "Could not take the run lock" if the folder or the file can't be made.
void runlock_take(void);

#endif
