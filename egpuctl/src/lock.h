/**
 * @file lock.h
 * @brief link --lock GEN, which locks the eGPU's link and loads the driver, and link --unlock.
 *
 * @details link --lock runs its checks, shows the link as it is, then runs the five steps below. It
 * takes no CLOCKS: clock sets them, once the link is locked. Before its checks it takes the run
 * lock (H7), so no other egpuctl changes the system meanwhile. Before the writes of steps 1 to 4
 * and before the retrain, it checks that the GPU and the port above it are still what the checks
 * found (H1). From the first Link Control 2 write until the driver is checked, Ctrl+C and
 * termination signals are held (R3): one that came during the lock stops the run at the end of
 * step 3, before loading the driver; one that came while the driver loaded stops it at the end of
 * step 4, before step 5. The journal is synced before the retrain, before loading the driver and at
 * the end (R4). From step 1 on, how the run ended goes into the lock record (record.h), on success
 * or failure; a run that stops in its checks changed nothing and leaves the record as it was. A
 * plan (link --plan lock GEN) does every check, then shows each write the five steps would make,
 * with its device, register, what is there now and what the write would leave there (H6), and the
 * programs they would run; it changes nothing, takes no run lock and writes no record. The lock is
 * needed because the eGPU's link must hold one speed before the NVIDIA driver loads: a link that
 * changes its speed resets the computer. link --lock is run once per boot, from a terminal or the
 * tray, after system --prepare has blocked the driver's autoload; link --unlock when the lock is
 * to be taken away without a reboot.
 *
 * @par The five steps of link --lock
 * @verbatim
 *   1. keep the eGPU path awake: no runtime suspend
 *   2. ASPM and L1 substates off on the path's links
 *   3. lock the GPU link at GEN, retrain it, and check that the GPU answers
 *   4. load the NVIDIA driver with runtime D3 off, and check that nothing was undone
 *   5. persistence mode on, the clocks and the power left at the driver's defaults
 * @endverbatim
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
 * @details Runs the preflight check, takes the run lock unless it is a plan, lets udev settle,
 * does the checks, shows the link as it is, then runs the five steps, as lock.h says. It is needed
 * for egpuctl link --lock. It is used by main() for link --lock and link --plan lock, as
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
 * @details Puts Link Control 2 of the port and the GPU back at the PCIe defaults, under the lock's
 * mask: the target at the device's own Max Link Speed, hardware autonomous speed changes allowed,
 * as the device starts out. Its checks are the lock's where they apply: root and lockdown, the
 * run lock (H7), the eGPU, the GPU unbound, the port a switch downstream port unless --force; then
 * it shows the link as it is. From the first change to the end, Ctrl+C and termination signals are
 * held (R3): the unlock finishes, and one that came is a warning, or is dropped without a word
 * where the unlock fails. The journal is synced, the target checked again (H1), then the port's
 * Link Control 2 written, then the GPU's: both or neither, as the port gets its old value back
 * where the GPU's can't be written. It doesn't retrain the link, which keeps its speed until it
 * next trains. Once both are written it records the unlock in the lock record, and syncs the
 * journal (R4); an unlock that fails leaves the record as it was. Its plan, link --plan unlock,
 * does every check and shows the two writes, changing nothing. It is needed to take the lock away
 * without a reboot. It is used by main() for link --unlock and link --plan unlock.
 *
 * @param[in] args  The command line: --gpu, --force and whether it is a plan.
 *
 * @warning Runs only while no driver is at work on the GPU: the NVIDIA driver loaded, or the GPU
 * bound to any driver, stops it, as the link could then change speed, which resets the computer; a
 * reboot unlocks it then.
 */
void unlock_command(const struct args *args);

#endif
