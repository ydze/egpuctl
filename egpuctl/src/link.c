/**
 * @file link.c
 * @brief Implementation of link.h: the link's registers read once, shown in pcie.c's words, and
 * checked.
 *
 * @details Implements link.h. The registers are read through pcie.c, in the order they are shown,
 * and pcie.c turns each into words. It runs in status, clock, link --lock and link --unlock.
 *
 * @see link.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "link.h"

#include "output.h"
#include "pcie_regs.h"
#include "texts.h"

/**
 * @brief Reads one register of the device at @p address into @p read.
 *
 * @details It is needed so that each register keeps how reading it ended with its value. It is
 * used for each register link_read() reads.
 *
 * @param[in]  address  The device's PCI address.
 * @param[in]  reg      The register.
 * @param[out] read     Receives how reading it ended, and its value.
 */
static void read_register(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, struct link_register *read)
{
    read->status = pcie_read(address, reg, &read->value);
}

/**
 * @brief Reads the registers of one end of the link that link_show() shows.
 *
 * @details In this order: Link Control 2, Link Control for ASPM, L1 PM Substates Control 1, then
 * Link Capabilities for the highest speed in the first line. It is needed so that each end of the
 * link is read alike. It is used by link_read(), for the port, then the GPU.
 *
 * @param[in]  address  The device's PCI address.
 * @param[out] device   Receives its registers.
 */
static void read_device(const char address[static PCI_ADDRESS_SIZE], struct link_device *device)
{
    read_register(address, PCIE_REG_LINK_CONTROL_2, &device->control_2);
    read_register(address, PCIE_REG_LINK_CONTROL, &device->control);
    read_register(address, PCIE_REG_L1SS_CONTROL_1, &device->l1ss);
    read_register(address, PCIE_REG_LINK_CAPABILITIES, &device->capabilities);
}

void link_read(const struct egpu *egpu, struct link_state *state)
{
    read_register(egpu->gpu, PCIE_REG_LINK_STATUS, &state->status);
    read_device(egpu->port, &state->port);
    read_device(egpu->gpu, &state->gpu);
}

/**
 * @brief Gives a device's highest speed in words, such as "16GT/s (Gen4)".
 *
 * @details It is "unknown (0)" when the register can't be read. It is needed for the first line
 * link_show() shows. It is used for the GPU and the port.
 *
 * @param[out] text    Receives the speed's name.
 * @param[in]  device  The device's registers.
 */
static void max_speed_text(char text[static PCIE_TEXT_SIZE], const struct link_device *device)
{
    const struct link_register *capabilities = &device->capabilities;
    pcie_speed_text(text, capabilities->status == PCIE_OK ? pcie_field(capabilities->value, PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED) : 0);
}

/**
 * @brief Shows one device's line: Link Control 2, ASPM and L1 substates, in pcie.c's words.
 *
 * @details The device, then the three in that order, as TXT_LINK_DEVICE lays them out. It is
 * needed so that each end of the link shows alike. It is used by link_show(), for the port, then
 * the GPU.
 *
 * @param[in] address  The device's PCI address.
 * @param[in] device   Its registers.
 */
static void show_device(const char address[static PCI_ADDRESS_SIZE], const struct link_device *device)
{
    char control_2[PCIE_TEXT_SIZE];
    char aspm[PCIE_TEXT_SIZE];
    char l1ss[PCIE_TEXT_SIZE];
    pcie_lnkctl2_words(control_2, device->control_2.status, device->control_2.value);
    pcie_aspm_words(aspm, device->control.status, device->control.value);
    pcie_l1ss_words(l1ss, device->l1ss.status, device->l1ss.value);
    output_info(TXT_LINK_DEVICE, address, control_2, aspm, l1ss);
}

void link_show(const struct egpu *egpu, const struct link_state *state)
{
    char link[PCIE_TEXT_SIZE];
    char gpu_max[PCIE_TEXT_SIZE];
    char port_max[PCIE_TEXT_SIZE];
    pcie_link_words(link, state->status.status, state->status.value);
    max_speed_text(gpu_max, &state->gpu);
    max_speed_text(port_max, &state->port);
    output_info(TXT_LINK_NOW, link, gpu_max, port_max);
    show_device(egpu->port, &state->port);
    show_device(egpu->gpu, &state->gpu);
}

bool link_alive(const struct egpu *egpu)
{
    uint32_t vendor = 0;
    uint32_t capabilities = 0;
    uint32_t status = 0;
    if (pcie_read(egpu->gpu, PCIE_REG_VENDOR_ID, &vendor) != PCIE_OK || vendor != EGPU_VENDOR_NVIDIA || pcie_read(egpu->port, PCIE_REG_LINK_CAPABILITIES, &capabilities) != PCIE_OK) {
        return false;
    }
    // The port can't tell, so the GPU's answer has to do.
    if ((capabilities & PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING) == 0) {
        return true;
    }
    return pcie_read(egpu->port, PCIE_REG_LINK_STATUS, &status) == PCIE_OK && (status & PCIE_LINK_STATUS_DLL_LINK_ACTIVE) != 0;
}

/**
 * @brief Tells whether a device's Link Control 2 holds a lock: Hardware Autonomous Speed Disable
 * is set.
 *
 * @details It is needed so that both ends are checked alike. It is used by link_locked(), for the
 * port and the GPU.
 *
 * @param[in] device  The device's registers.
 *
 * @retval true   It holds a lock.
 * @retval false  It doesn't, or couldn't be read.
 */
static bool holds_lock(const struct link_device *device)
{
    return device->control_2.status == PCIE_OK && (device->control_2.value & PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE) != 0;
}

bool link_locked(const struct link_state *state)
{
    return holds_lock(&state->port) && holds_lock(&state->gpu);
}
