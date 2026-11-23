// run.h - the run command, v4's cmd_run(): its checks, the link before, then five steps:
//
//   1. keep the eGPU path awake: no runtime suspend
//   2. ASPM and L1 substates off on the path's links
//   3. lock the GPU link at GEN, retrain it, and check that the GPU answers
//   4. load the NVIDIA driver with runtime D3 off, and check that nothing was undone
//   5. the clocks: low, p0 or none
//
// Before each step's writes, and before the retrain, it checks that the GPU and the port above
// it are still what the checks found (H1). During the lock, from the first Link Control 2 write
// until the GPU is checked, Ctrl+C and termination signals are held (R3); one that came stops
// the run then. The journal is synced before the retrain (R4).
//
// A dry run (--dry-run) does every check, then shows each write the five steps would make,
// with its device, register, what is there now and what the write would leave there (H6), and
// the programs they would run. It changes nothing.
//
// Steps 1 to 3 are written so far: without --dry-run, run locks the link, then stops with
// not-written-yet. Step 13 of the development plan writes steps 4 and 5.

#ifndef EGPUCTL_RUN_H
#define EGPUCTL_RUN_H

#include "args.h"

// Runs the run command as args_parse() found it, and gives the result line. Stops with v4's
// message where v4's run stopped.
void run_command(const struct args *args);

#endif
