/**
 * @file link.h
 * @brief The eGPU's link, shown and checked: its state, and whether the GPU answers.
 *
 * @details Reads the registers that describe the link, once, so the lines shown and status's JSON
 * come from the same values; shows them in pcie.c's words; tells whether the GPU answers on the
 * bus, and whether Link Control 2 holds a lock on both ends of the link. It is needed so that the
 * user sees what the lock changes, and so that nothing wakes a GPU whose link isn't locked.
 * It is used by status, by link --lock and link --unlock before and after they change the link, and
 * by clock for its checks.
 *
 * @see link.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_LINK_H
#define EGPUCTL_LINK_H

#include <stdint.h>

#include "egpu.h"
#include "pcie.h"

/** @brief One register, as pcie_read() gave it. */
struct link_register {
    /** How reading it ended. */
    enum pcie_status status;
    /** Its value; 0 unless status is PCIE_OK. */
    uint32_t value;
};

/** @brief The registers of one end of the link that link_show() shows. */
struct link_device {
    /** Link Capabilities: Max Link Speed. */
    struct link_register capabilities;
    /** Link Control: ASPM Control. */
    struct link_register control;
    /** Link Control 2: the lock. */
    struct link_register control_2;
    /** L1 PM Substates Control 1. */
    struct link_register l1ss;
};

/** @brief What link_show() shows: the link, and the registers of both its ends. */
struct link_state {
    /** The GPU's Link Status: the link's speed and width. */
    struct link_register status;
    /** The port above the GPU. */
    struct link_device port;
    /** The GPU. */
    struct link_device gpu;
};

/**
 * @brief Reads the registers of the eGPU's link that link_show() shows.
 *
 * @details Reads the GPU's Link Status, then for the port and the GPU, Link Control 2, Link
 * Control, L1 PM Substates Control 1 and Link Capabilities, in that order. A register that can't
 * be read keeps its status, and 0. It is needed so that what is shown and what is put in JSON are
 * the same values. It is used by status, by link --lock and link --unlock before they show the
 * link, and by clock to check the lock.
 *
 * @param[in]  egpu   The eGPU and the port above it.
 * @param[out] state  Receives the registers.
 */
void link_read(const struct egpu *egpu, struct link_state *state);

/**
 * @brief Shows the link: its speed and width, and what each end holds.
 *
 * @details First the link's speed and width, with the highest speed of the GPU and of the port;
 * then for the port and the GPU, Link Control 2, ASPM and L1 substates, in pcie.c's words. It is
 * needed so that the user sees what the lock changes on this link, before and after. It is used by
 * status, and by link --lock and link --unlock.
 *
 * @param[in] egpu   The eGPU and the port above it.
 * @param[in] state  The registers, as link_read() read them.
 */
void link_show(const struct egpu *egpu, const struct link_state *state);

/**
 * @brief Tells whether the GPU answers on the bus.
 *
 * @details The GPU must answer config reads with NVIDIA's vendor ID, and the port above it report
 * an active link (Data Link Layer Link Active), if it can report one. It is needed because a GPU
 * that doesn't answer would keep nvidia-smi or the driver waiting. It is used by status and
 * clock, and by link --lock once it has locked the link and once it has loaded the driver.
 *
 * @param[in] egpu  The eGPU and the port above it.
 *
 * @retval true   The GPU answers.
 * @retval false  It doesn't, the port reports no link, or the port can't be read.
 */
[[nodiscard]] bool link_alive(const struct egpu *egpu);

/**
 * @brief Tells whether Link Control 2 holds a lock on the port and on the GPU.
 *
 * @details It does when Hardware Autonomous Speed Disable is set on both, so the link doesn't
 * change its speed on its own. It is needed because waking a GPU on a link that isn't locked can
 * change the link's speed, which resets the computer. It is used by status and clock before they
 * run nvidia-smi.
 *
 * @param[in] state  The registers, as link_read() read them.
 *
 * @retval true   Both hold a lock.
 * @retval false  One doesn't, or couldn't be read.
 */
[[nodiscard]] bool link_locked(const struct link_state *state);

#endif
