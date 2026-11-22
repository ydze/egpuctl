// pcie_regs.h - the PCI configuration registers egpuctl uses and the fields in them, named as
// in the PCI Express Base Specification (C4).
//
// A register lies at an offset into a capability: a structure in the device's configuration
// space, whose own place differs from device to device and which libpci finds (pcie.c). v4
// named each register in setpci's notation, quoted below in brackets: CAP_EXP+30.w is the
// 16-bit register 0x30 bytes into the PCI Express capability, ECAP_L1PM+08.l the 32-bit one
// 8 bytes into the L1 PM Substates extended capability.
//
// A field is a mask over its register; pcie_field() shifts it down. The PCI Express
// Capabilities register of a switch downstream port holds 0x0062, and its Device/Port Type is
// pcie_field(0x0062, PCIE_CAPABILITIES_PORT_TYPE), 6.
//
// The link speed fields hold the speed as its generation: 1 is 2.5 GT/s (Gen1), 2 is 5 GT/s,
// 3 is 8 GT/s, 4 is 16 GT/s and 5 is 32 GT/s.

#ifndef EGPUCTL_PCIE_REGS_H
#define EGPUCTL_PCIE_REGS_H

#include <stdint.h>

// ---- the configuration space

// The header, the same in every device, and the capabilities after it
constexpr unsigned PCIE_CONFIG_HEADER_SIZE = 0x40;
// The PCI-compatible part, where the PCI Express capability lies
constexpr unsigned PCIE_CONFIG_COMPATIBLE_SIZE = 0x100;
// All of it: the extended configuration space, where the extended capabilities lie, follows
constexpr unsigned PCIE_CONFIG_SIZE = 0x1000;

// Vendor ID, 16 bits [VENDOR_ID.w]. A device that doesn't answer reads as all ones.
constexpr unsigned PCIE_VENDOR_ID = 0x00;

// The IDs libpci looks for: the PCI Express capability [CAP_EXP], and the L1 PM Substates
// extended capability [ECAP_L1PM]
constexpr unsigned PCIE_CAP_ID_PCI_EXPRESS = 0x10;
constexpr unsigned PCIE_EXT_CAP_ID_L1_PM_SUBSTATES = 0x001e;

// ---- in the PCI Express capability

// PCI Express Capabilities, 16 bits [CAP_EXP+02.w]
constexpr unsigned PCIE_CAPABILITIES = 0x02;
constexpr uint32_t PCIE_CAPABILITIES_PORT_TYPE = 0x00f0;            // Device/Port Type
// Device/Port Type values
constexpr unsigned PCIE_PORT_TYPE_ENDPOINT = 0x0;                   // PCI Express Endpoint
constexpr unsigned PCIE_PORT_TYPE_LEGACY_ENDPOINT = 0x1;            // Legacy PCI Express Endpoint
constexpr unsigned PCIE_PORT_TYPE_ROOT_PORT = 0x4;                  // Root Port of a Root Complex
constexpr unsigned PCIE_PORT_TYPE_UPSTREAM = 0x5;                   // Upstream Port of a Switch
constexpr unsigned PCIE_PORT_TYPE_DOWNSTREAM = 0x6;                 // Downstream Port of a Switch

// Link Capabilities, 32 bits [CAP_EXP+0c.l]
constexpr unsigned PCIE_LINK_CAPABILITIES = 0x0c;
constexpr uint32_t PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED = 0x0000000f;      // Max Link Speed
// Data Link Layer Link Active Reporting Capable: the port sets PCIE_LINK_STATUS_DLL_LINK_ACTIVE
constexpr uint32_t PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING = 0x00100000;

// Link Control, 16 bits [CAP_EXP+10.w]
constexpr unsigned PCIE_LINK_CONTROL = 0x10;
constexpr uint32_t PCIE_LINK_CONTROL_ASPM_CONTROL = 0x0003;         // ASPM Control
constexpr uint32_t PCIE_LINK_CONTROL_RETRAIN_LINK = 0x0020;         // Retrain Link
// ASPM Control values
constexpr unsigned PCIE_ASPM_DISABLED = 0;
constexpr unsigned PCIE_ASPM_L0S = 1;                               // L0s Entry Enabled
constexpr unsigned PCIE_ASPM_L1 = 2;                                // L1 Entry Enabled
constexpr unsigned PCIE_ASPM_L0S_L1 = 3;                            // L0s and L1 Entry Enabled

// Link Status, 16 bits [CAP_EXP+12.w]
constexpr unsigned PCIE_LINK_STATUS = 0x12;
constexpr uint32_t PCIE_LINK_STATUS_CURRENT_LINK_SPEED = 0x000f;    // Current Link Speed
constexpr uint32_t PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH = 0x03f0; // Negotiated Link Width
constexpr uint32_t PCIE_LINK_STATUS_LINK_TRAINING = 0x0800;         // Link Training
constexpr uint32_t PCIE_LINK_STATUS_DLL_LINK_ACTIVE = 0x2000;       // Data Link Layer Link Active

// Link Control 2, 16 bits [CAP_EXP+30.w]
constexpr unsigned PCIE_LINK_CONTROL_2 = 0x30;
constexpr uint32_t PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED = 0x000f;  // Target Link Speed
// Hardware Autonomous Speed Disable: the link no longer changes its speed on its own
constexpr uint32_t PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE = 0x0020;
// Both: the bits the lock sets, v4's mask 002f
constexpr uint32_t PCIE_LINK_CONTROL_2_LOCK =
    PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED | PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE;

// ---- in the L1 PM Substates extended capability

// L1 PM Substates Control 1, 32 bits [ECAP_L1PM+08.l]. v4 read and wrote ECAP_L1PM+04.l
// instead, the L1 PM Substates Capabilities register, whose bits only say what the device
// supports (see Feature parity in docs/DESIGN.md).
constexpr unsigned PCIE_L1_PM_SUBSTATES_CONTROL_1 = 0x08;
constexpr uint32_t PCIE_L1_PM_SUBSTATES_PCI_PM_L1_2_ENABLE = 0x00000001;   // PCI-PM L1.2 Enable
constexpr uint32_t PCIE_L1_PM_SUBSTATES_PCI_PM_L1_1_ENABLE = 0x00000002;   // PCI-PM L1.1 Enable
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ASPM_L1_2_ENABLE = 0x00000004;     // ASPM L1.2 Enable
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ASPM_L1_1_ENABLE = 0x00000008;     // ASPM L1.1 Enable
// All four: the bits v4 turns off, its mask 0x0000000f
constexpr uint32_t PCIE_L1_PM_SUBSTATES_ENABLES =
    PCIE_L1_PM_SUBSTATES_PCI_PM_L1_2_ENABLE | PCIE_L1_PM_SUBSTATES_PCI_PM_L1_1_ENABLE
    | PCIE_L1_PM_SUBSTATES_ASPM_L1_2_ENABLE | PCIE_L1_PM_SUBSTATES_ASPM_L1_1_ENABLE;

#endif
