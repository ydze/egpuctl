// run.h - link --lock GEN, v4's cmd_run() with CLOCKS none: its checks, the link before, then
// five steps:
//
//   1. keep the eGPU path awake: no runtime suspend
//   2. ASPM and L1 substates off on the path's links
//   3. lock the GPU link at GEN, retrain it, and check that the GPU answers
//   4. load the NVIDIA driver with runtime D3 off, and check that nothing was undone
//   5. persistence mode on, the clocks and the power left at the driver's defaults
//
// Since step 18 it takes no CLOCKS: v4's low and p0 are gone with run's command line.
//
// First it takes the run lock (H7), so no other egpuctl changes the system meanwhile. Before
// each step's writes, before the retrain and before step 4's writes, it checks that the GPU and
// the port above it are still what the checks found (H1). From the first Link Control 2 write
// until the driver is checked, Ctrl+C and termination signals are held (R3): one that came
// during the lock stops the run at the end of step 3, before the driver loads; one that came
// while the driver loaded stops it at the end of step 4, before the clocks. The journal is
// synced before the retrain, before the driver loads and at the end (R4).
//
// From step 1 on, how the run ended goes into the lock record (record.h), on success or failure;
// a run that stops in its checks changed nothing and leaves the record as it was.
//
// A dry run (link --plan lock GEN) does every check, then shows each write the five steps would
// make, with its device, register, what is there now and what the write would leave there (H6),
// and the programs they would run. It changes nothing: it takes no run lock and writes no
// record.

#ifndef EGPUCTL_RUN_H
#define EGPUCTL_RUN_H

#include "args.h"

// Runs link --lock, or with args->plan its dry run, as args_parse() found it, and gives the
// result line. Stops with v4's message where v4's run stopped.
void run_command(const struct args *args);

// link --unlock (since step 20): Link Control 2 of the port and the GPU back at the PCIe
// defaults, under the lock's mask: the target at the device's own Max Link Speed, hardware
// autonomous speed changes allowed, as the device starts out. Only while no driver is at work on
// the GPU: the NVIDIA driver loaded, or the GPU bound to any driver, stops it, as the link could
// then change speed, which resets the laptop; a reboot unlocks it then.
//
// Its checks are the lock's where they apply: root and lockdown, the run lock (H7), the eGPU,
// the GPU unbound, the port a switch downstream port unless --force; then the link before. From
// the first change to the end, Ctrl+C and termination signals are held (R3): one that came is a
// warning, and the unlock finishes. The journal is synced, the target checked again (H1), then
// the port's Link Control 2 written, then the GPU's: both or neither, as the port gets its old
// value back where the GPU's can't be written. It doesn't retrain the link, which keeps its
// speed until it next trains. Once both are written it records the unlock in the lock record,
// and syncs the journal (R4); one that fails leaves the record as it was.
//
// Its plan, link --plan unlock, does every check and shows the two writes, changing nothing.
void unlock_command(const struct args *args);

#endif
