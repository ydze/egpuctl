// pcie.h - PCI configuration registers through libpci: the registers v4 reads, at v4's widths
// (H2), read so that a device that doesn't answer is never taken for a value (H3), and v4's
// words for what they hold.
//
// libpci reads a device's configuration space from /sys/bus/pci/devices/ADDRESS/config, where
// the kernel gives it to root, and finds the device's capabilities in it. Each read here is
// done afresh, as v4 ran setpci for each one: libpci looks for the capability again, then
// reads the register. So a device that went away reads as unreadable, never as an old value.
//
// A read opens the config file read-only. Only pcie_write(), which run alone calls, has libpci
// open it for writing, for that one write; status and a dry run never do. A dry run shows the
// writes it would make instead, in setpci's notation (pcie_write_text()).

#ifndef EGPUCTL_PCIE_H
#define EGPUCTL_PCIE_H

#include <stddef.h>
#include <stdint.h>

#include "args.h"   // PCI_ADDRESS_SIZE

// The registers egpuctl uses, each in one place and of one width (H2), with v4's names for
// them in brackets, which pcie_reg_name() gives
enum pcie_reg {
    PCIE_REG_VENDOR_ID,           // Vendor ID [VENDOR_ID.w]
    PCIE_REG_CAPABILITIES,        // PCI Express Capabilities [CAP_EXP+02.w]
    PCIE_REG_LINK_CAPABILITIES,   // Link Capabilities [CAP_EXP+0c.l]
    PCIE_REG_LINK_CONTROL,        // Link Control [CAP_EXP+10.w]
    PCIE_REG_LINK_STATUS,         // Link Status [CAP_EXP+12.w]
    PCIE_REG_LINK_CONTROL_2,      // Link Control 2 [CAP_EXP+30.w]
    PCIE_REG_L1SS_CONTROL_1,      // L1 PM Substates Control 1 [ECAP_L1PM+08.l]
};
constexpr unsigned PCIE_REG_COUNT = PCIE_REG_L1SS_CONTROL_1 + 1;

enum pcie_status {
    PCIE_OK,
    PCIE_ABSENT,         // the device answers, but hasn't the register's capability
    PCIE_UNREADABLE,     // it doesn't answer: the read failed or gave all ones, which is what
                         // a device that is gone gives (H3); or its capability is malformed
    PCIE_WRITE_FAILED,   // pcie_write() only: the register was read, but writing it failed
};

// Reads REG of the device at ADDRESS into VALUE, which is 0 unless the read worked.
[[nodiscard]] enum pcie_status pcie_read(const char address[static PCI_ADDRESS_SIZE],
                                         enum pcie_reg reg, uint32_t *value);

// Writes REG of the device at ADDRESS as v4's setpci REG=VALUE:MASK did: reads the register,
// then writes it back at its width with the bits in MASK from VALUE and the others as they
// were (H2); bits past its width don't count. A register that can't be read isn't written (H3):
// PCIE_ABSENT or PCIE_UNREADABLE then, as pcie_read() gives them. Only the three registers v4
// writes can be written: Link Control, Link Control 2 and L1 PM Substates Control 1. Any other
// gives PCIE_WRITE_FAILED and is left alone. WRITTEN gets the value written, as the lock record
// keeps it; 0 if none was.
[[nodiscard]] enum pcie_status pcie_write(const char address[static PCI_ADDRESS_SIZE],
                                          enum pcie_reg reg, uint32_t value, uint32_t mask,
                                          uint32_t *written);

// REG in setpci's notation, as v4 wrote it, such as "CAP_EXP+30.w"
[[nodiscard]] const char *pcie_reg_name(enum pcie_reg reg);

// Closes libpci, which the first pcie_read() opens.
void pcie_close(void);

// The field MASK of VALUE, shifted down (see pcie_regs.h)
[[nodiscard]] unsigned pcie_field(uint32_t value, uint32_t mask);

// Every text below fits, with its NUL.
constexpr size_t PCIE_TEXT_SIZE = 64;

// ---- writes, as v4 asked setpci for them: REG=VALUE:MASK changes only the bits in MASK (H2)

// What such a write leaves in a register that holds OLD: the bits in MASK from VALUE, the
// others as they were
[[nodiscard]] uint32_t pcie_masked(uint32_t old, uint32_t value, uint32_t mask);

// VALUE of REG in hex, as setpci shows it: 4 digits for a 16-bit register, 8 for a 32-bit one
void pcie_hex(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value);

// The write in setpci's notation, as v4 passed it: "CAP_EXP+30.w=0024:002f"
void pcie_write_text(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value,
                     uint32_t mask);

// ---- v4's words for register values

// A link speed, as v4's gen_name(): "16GT/s (Gen4)", or "unknown (6)" for one without a name
void pcie_speed_text(char text[static PCIE_TEXT_SIZE], unsigned speed);

// A Device/Port Type, as v4's type_name(): "switch downstream port", or "port type 9"
void pcie_type_text(char text[static PCIE_TEXT_SIZE], unsigned type);

// The link's speed and width in Link Status, as v4's link_line(): "16GT/s (Gen4) x4"
void pcie_link_text(char text[static PCIE_TEXT_SIZE], uint32_t link_status);

// Link Control 2, as v4's lnkctl2_line(): "target 16GT/s (Gen4), autonomous speed changes OFF"
void pcie_lnkctl2_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control_2);

// ASPM Control in Link Control, as v4's aspm_line(): "ASPM off"
void pcie_aspm_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control);

// The enable bits of L1 PM Substates Control 1, as v4's l1ss_line(): "L1 substates off", or
// "L1 substates ON (0xf)"
void pcie_l1ss_text(char text[static PCIE_TEXT_SIZE], uint32_t control_1);

// ---- a device's registers, read and put in v4's words, as v4's helper functions do

// v4's port_type(): the Device/Port Type. False if it can't be read.
[[nodiscard]] bool pcie_port_type(const char address[static PCI_ADDRESS_SIZE], unsigned *type);

// v4's max_gen() and cur_gen(): the Max Link Speed and the Current Link Speed, or 0 if they
// can't be read, which v4 showed as "unknown (0)"
[[nodiscard]] unsigned pcie_max_speed(const char address[static PCI_ADDRESS_SIZE]);
[[nodiscard]] unsigned pcie_current_speed(const char address[static PCI_ADDRESS_SIZE]);

// v4's link_line(), lnkctl2_line(), aspm_line() and l1ss_line() for a register already read,
// with the STATUS and VALUE pcie_read() gave: the texts above, or v4's words for a register
// that can't be read, "unreadable", "LnkCtl2 unreadable", "ASPM ?" and "no L1 substates"
void pcie_link_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t link_status);
void pcie_lnkctl2_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                        uint32_t link_control_2);
void pcie_aspm_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t link_control);
void pcie_l1ss_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t control_1);

// The same, reading the register of the device at ADDRESS
void pcie_link_line(char text[static PCIE_TEXT_SIZE],
                    const char address[static PCI_ADDRESS_SIZE]);
void pcie_lnkctl2_line(char text[static PCIE_TEXT_SIZE],
                       const char address[static PCI_ADDRESS_SIZE]);
void pcie_aspm_line(char text[static PCIE_TEXT_SIZE],
                    const char address[static PCI_ADDRESS_SIZE]);
void pcie_l1ss_line(char text[static PCIE_TEXT_SIZE],
                    const char address[static PCI_ADDRESS_SIZE]);

#endif
