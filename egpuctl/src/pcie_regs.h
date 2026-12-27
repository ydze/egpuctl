/**
 * @file pcie_regs.h
 * @brief The PCI configuration registers egpuctl uses, and the fields in them, named as in the
 * PCI Express Base Specification (C4).
 *
 * @details Gives the offset of every register egpuctl reads or writes, the mask of every field
 * in them it looks at, and the values of two of those fields, Device/Port Type and ASPM Control,
 * under the specification's names, so that the code says Link Control 2 and Target Link Speed, not
 * CAP_EXP+30.w and 000f. Every register but Vendor ID lies at an offset into a capability: a
 * structure in the device's configuration space, whose own place differs from device to device and
 * which libpci finds (pcie.c). Each register's name in setpci's notation, which plans and messages
 * show, is quoted below in brackets: CAP_EXP+30.w is the 16-bit register 0x30 bytes into the PCI
 * Express capability, ECAP_L1PM+08.l the 32-bit one 8 bytes into the L1 PM Substates extended
 * capability. It is needed so that each number is written once, where a review can check it against
 * the specification. It is used wherever egpuctl reads, writes or shows a register.
 *
 * @par Fields
 * A field is a mask over its register, and pcie_field() shifts it down: the PCI Express
 * Capabilities register of a switch downstream port holds 0x0062, and its Device/Port Type is
 * pcie_field(0x0062, PCIE_CAPABILITIES_PORT_TYPE), 6. The link speed fields hold the speed as its
 * generation: 1 is 2.5 GT/s (Gen1), 2 is 5 GT/s, 3 is 8 GT/s, 4 is 16 GT/s and 5 is 32 GT/s.
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_PCIE_REGS_H
#define EGPUCTL_PCIE_REGS_H

#include <stdint.h>

/**
 * @name Configuration space
 * The sizes of its parts, each counted from the start of the space: the header, the PCI-compatible
 * part, then the extended configuration space.
 */
/** @{ */
/** The header, of this size in every device; the capabilities follow it. */
constexpr unsigned PCIE_CONFIG_HEADER_SIZE = 0x40;
/** The PCI-compatible part, where the PCI Express capability lies. */
constexpr unsigned PCIE_CONFIG_COMPATIBLE_SIZE = 0x100;
/** All of it, with the extended configuration space, where the extended capabilities lie. */
constexpr unsigned PCIE_CONFIG_SIZE = 0x1000;
/** @} */

/**
 * @name Header
 * The one register egpuctl reads in the header.
 */
/** @{ */
/** Vendor ID, 16 bits [VENDOR_ID.w]. A device that doesn't answer reads as all ones. */
constexpr unsigned PCIE_VENDOR_ID = 0x00;
/** @} */

/**
 * @name Capability IDs
 * The IDs libpci looks for in a device's lists of capabilities.
 */
/** @{ */
/** The PCI Express capability [CAP_EXP]. */
constexpr unsigned PCIE_CAP_ID_PCI_EXPRESS = 0x10;
/** The L1 PM Substates extended capability [ECAP_L1PM]. */
constexpr unsigned PCIE_EXT_CAP_ID_L1_PM_SUBSTATES = 0x001e;
/** @} */

/**
 * @name PCI Express Capabilities
 * A register of the PCI Express capability, 16 bits [CAP_EXP+02.w]; its Device/Port Type field
 * says what the device is.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_CAPABILITIES = 0x02;
/** Device/Port Type. */
constexpr uint32_t PCIE_CAPABILITIES_PORT_TYPE = 0x00f0;
/** Device/Port Type: PCI Express Endpoint. */
constexpr unsigned PCIE_PORT_TYPE_ENDPOINT = 0x0;
/** Device/Port Type: Legacy PCI Express Endpoint. */
constexpr unsigned PCIE_PORT_TYPE_LEGACY_ENDPOINT = 0x1;
/** Device/Port Type: Root Port of a Root Complex. */
constexpr unsigned PCIE_PORT_TYPE_ROOT_PORT = 0x4;
/** Device/Port Type: Upstream Port of a Switch. */
constexpr unsigned PCIE_PORT_TYPE_UPSTREAM = 0x5;
/** Device/Port Type: Downstream Port of a Switch. */
constexpr unsigned PCIE_PORT_TYPE_DOWNSTREAM = 0x6;
/** @} */

/**
 * @name Link Capabilities
 * A register of the PCI Express capability, 32 bits [CAP_EXP+0c.l]: what the link can do.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_LINK_CAPABILITIES = 0x0c;
/** Max Link Speed. */
constexpr uint32_t PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED = 0x0000000f;
/** Data Link Layer Link Active Reporting Capable: the port sets Data Link Layer Link Active. */
constexpr uint32_t PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING = 0x00100000;
/** @} */

/**
 * @name Link Control
 * A register of the PCI Express capability, 16 bits [CAP_EXP+10.w]: ASPM, and the bit that
 * retrains the link.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_LINK_CONTROL = 0x10;
/** ASPM Control. */
constexpr uint32_t PCIE_LINK_CONTROL_ASPM_CONTROL = 0x0003;
/** Retrain Link. */
constexpr uint32_t PCIE_LINK_CONTROL_RETRAIN_LINK = 0x0020;
/** ASPM Control: disabled. */
constexpr unsigned PCIE_ASPM_DISABLED = 0;
/** ASPM Control: L0s Entry Enabled. */
constexpr unsigned PCIE_ASPM_L0S = 1;
/** ASPM Control: L1 Entry Enabled. */
constexpr unsigned PCIE_ASPM_L1 = 2;
/** ASPM Control: L0s and L1 Entry Enabled. */
constexpr unsigned PCIE_ASPM_L0S_L1 = 3;
/** @} */

/**
 * @name Link Status
 * A register of the PCI Express capability, 16 bits [CAP_EXP+12.w]: the link as it is now.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_LINK_STATUS = 0x12;
/** Current Link Speed. */
constexpr uint32_t PCIE_LINK_STATUS_CURRENT_LINK_SPEED = 0x000f;
/** Negotiated Link Width. */
constexpr uint32_t PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH = 0x03f0;
/** Link Training. */
constexpr uint32_t PCIE_LINK_STATUS_LINK_TRAINING = 0x0800;
/** Data Link Layer Link Active. */
constexpr uint32_t PCIE_LINK_STATUS_DLL_LINK_ACTIVE = 0x2000;
/** @} */

/**
 * @name Link Control 2
 * A register of the PCI Express capability, 16 bits [CAP_EXP+30.w]: where the lock goes.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_LINK_CONTROL_2 = 0x30;
/** Target Link Speed. */
constexpr uint32_t PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED = 0x000f;
/** Hardware Autonomous Speed Disable: the link no longer changes its speed on its own. */
constexpr uint32_t PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE = 0x0020;
/** Both: the bits the lock sets, the mask 002f. */
constexpr uint32_t PCIE_LINK_CONTROL_2_LOCK = PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED | PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE;
/** @} */

/**
 * @name L1 PM Substates Control 1
 * A register of the L1 PM Substates extended capability, 32 bits [ECAP_L1PM+08.l]. It holds the
 * enable bits; the L1 PM Substates Capabilities register before it, at 04, is read-only, and its
 * bits only say what the device supports.
 */
/** @{ */
/** The register's offset. */
constexpr unsigned PCIE_L1_PM_SUBSTATES_CONTROL_1 = 0x08;
/** PCI-PM L1.2 Enable. */
constexpr uint32_t PCIE_L1_PM_SUBSTATES_PCI_PM_L1_2_ENABLE = 0x00000001;
/** PCI-PM L1.1 Enable. */
constexpr uint32_t PCIE_L1_PM_SUBSTATES_PCI_PM_L1_1_ENABLE = 0x00000002;
/** ASPM L1.2 Enable. */
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ASPM_L1_2_ENABLE = 0x00000004;
/** ASPM L1.1 Enable. */
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ASPM_L1_1_ENABLE = 0x00000008;
/** All four: the bits the lock turns off, the mask 0x0000000f. */
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ENABLES = PCIE_L1_PM_SUBSTATES_PCI_PM_L1_2_ENABLE | PCIE_L1_PM_SUBSTATES_PCI_PM_L1_1_ENABLE | PCIE_L1_PM_SUBSTATES_ASPM_L1_2_ENABLE | PCIE_L1_PM_SUBSTATES_ASPM_L1_1_ENABLE;
/** @} */

#endif
