/**
 * @file pcie.h
 * @brief PCI configuration registers through libpci: read at v4's widths (H2), never taken from a
 * device that doesn't answer (H3), and put in v4's words.
 *
 * @details Reads the registers v4 reads, each at its width; writes the three v4 writes, as
 * setpci's masked writes did; and puts their values in v4's words, and writes in setpci's
 * notation. libpci reads a device's configuration space from /sys/bus/pci/devices/ADDRESS/config,
 * where the kernel gives it to root, and finds the device's capabilities in it. Each read is done
 * afresh, as v4 ran setpci for each one: libpci looks for the capability again, then reads the
 * register, so a device that went away reads as unreadable, never as an old value. It is needed
 * because the lock is made of these registers, and egpuctl must never act on a value a device
 * doesn't hold. It is used by link to check, lock and unlock the link, by status and the lock
 * record to show and check it, and by clock to check that the link is locked.
 *
 * @par Reads and writes
 * A read opens the config file read-only. Only pcie_write(), which link --lock and link --unlock
 * call, has libpci open it for writing, for that one write; status, clock and a plan never do. A
 * plan shows the writes it would make instead, in setpci's notation (pcie_write_text()).
 *
 * @see pcie.c, pcie_regs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_PCIE_H
#define EGPUCTL_PCIE_H

#include <stddef.h>
#include <stdint.h>

// For PCI_ADDRESS_SIZE.
#include "args.h"

/**
 * @brief The registers egpuctl uses, each in one place and of one width (H2).
 *
 * @details v4's names for them, in setpci's notation, are in brackets; pcie_reg_name() gives them.
 */
enum pcie_reg {
    /** Vendor ID [VENDOR_ID.w]. */
    PCIE_REG_VENDOR_ID,
    /** PCI Express Capabilities [CAP_EXP+02.w]. */
    PCIE_REG_CAPABILITIES,
    /** Link Capabilities [CAP_EXP+0c.l]. */
    PCIE_REG_LINK_CAPABILITIES,
    /** Link Control [CAP_EXP+10.w]. */
    PCIE_REG_LINK_CONTROL,
    /** Link Status [CAP_EXP+12.w]. */
    PCIE_REG_LINK_STATUS,
    /** Link Control 2 [CAP_EXP+30.w]. */
    PCIE_REG_LINK_CONTROL_2,
    /** L1 PM Substates Control 1 [ECAP_L1PM+08.l]. */
    PCIE_REG_L1SS_CONTROL_1,
};

/** @brief How many registers enum pcie_reg names. */
constexpr unsigned PCIE_REG_COUNT = PCIE_REG_L1SS_CONTROL_1 + 1;

/** @brief How reading or writing a register ended. */
enum pcie_status {
    /** Read, or written. */
    PCIE_OK,
    /** The device answers, but hasn't the register's capability. */
    PCIE_ABSENT,
    /**
     * The device doesn't answer: the read failed or gave all ones, which is what a device that
     * is gone gives (H3); or its capability is malformed.
     */
    PCIE_UNREADABLE,
    /** pcie_write() only: the register was read, but writing it failed. */
    PCIE_WRITE_FAILED,
};

/**
 * @brief Reads the register @p reg of the device at @p address.
 *
 * @details Finds the register's capability afresh, then reads the register at its width (H2). A
 * device that doesn't answer gives all ones, and so does a read libpci couldn't make, so all ones
 * is never taken for a value (H3). It is needed so that egpuctl only ever acts on a value the
 * device holds now. It is used for every register egpuctl looks at: in link's checks and steps,
 * in status, and when the lock record is checked.
 *
 * @param[in]  address  The device's PCI address.
 * @param[in]  reg      The register.
 * @param[out] value    Receives the register's value; 0 unless the read worked.
 *
 * @retval PCIE_OK          The value is in @p value.
 * @retval PCIE_ABSENT      The device answers, but hasn't the register's capability.
 * @retval PCIE_UNREADABLE  @p address isn't a PCI address, the device doesn't answer, or its
 *                          capability is malformed.
 */
[[nodiscard]] enum pcie_status pcie_read(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t *value);

/**
 * @brief Writes the bits in @p mask of the register @p reg, as v4's setpci REG=VALUE:MASK did.
 *
 * @details Reads the register, then writes it back at its width with the bits in @p mask from
 * @p value and the others as they were (H2); bits past its width don't count. A register that
 * can't be read isn't written (H3). Only the three registers v4 writes can be written: Link
 * Control, Link Control 2 and L1 PM Substates Control 1; any other is left alone. It is needed so
 * that each write changes only the field it means to, on a device that still answers, and so
 * that a write the kernel refuses, which setpci never noticed, is reported. It is used for every
 * register write of link --lock and link --unlock: ASPM, L1 substates, the lock and the retrain.
 *
 * @param[in]  address  The device's PCI address.
 * @param[in]  reg      Link Control, Link Control 2 or L1 PM Substates Control 1.
 * @param[in]  value    The bits to write.
 * @param[in]  mask     Which bits of @p value to write.
 * @param[out] written  Receives the value written, as the lock record keeps it; 0 if none was.
 *
 * @retval PCIE_OK            The register was written with @p written.
 * @retval PCIE_ABSENT        Not written: the device hasn't the register's capability.
 * @retval PCIE_UNREADABLE    Not written: the device doesn't answer, as pcie_read() reports it.
 * @retval PCIE_WRITE_FAILED  The write failed, or @p reg isn't one egpuctl writes.
 *
 * @warning Changes the system: the device acts on the new value at once.
 */
[[nodiscard]] enum pcie_status pcie_write(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask, uint32_t *written);

/**
 * @brief Gives the name of @p reg in setpci's notation, as v4 wrote it, such as "CAP_EXP+30.w".
 *
 * @details Returns the name kept in the table of registers, next to the register's place and
 * width. It is needed so that the tests can name a register as v4 did. It is used by the unit
 * tests, which check the table, and by their driver, which reads a register named on its command
 * line.
 *
 * @param[in] reg  The register.
 *
 * @return The name, a string that lives as long as the program.
 */
[[nodiscard]] const char *pcie_reg_name(enum pcie_reg reg);

/**
 * @brief Closes libpci, which the first read or write opened.
 *
 * @details Frees what libpci holds, if it was opened; a read after it opens libpci again. It is
 * needed so that nothing of libpci's is left held once a command has read its last register. It
 * is used at the end of link and status, and by clock before it runs nvidia-smi.
 */
void pcie_close(void);

/**
 * @brief Gives the field @p mask of @p value, shifted down to bit 0.
 *
 * @details Masks @p value and shifts the result right past the zero bits below the mask; a mask
 * of 0 gives 0. It is needed to read the fields pcie_regs.h names, such as a Device/Port Type or
 * a link speed, without a shift written by hand at each use. It is used wherever a field of a
 * register is judged or shown.
 *
 * @param[in] value  The register's value.
 * @param[in] mask   The field: one of the masks in pcie_regs.h.
 *
 * @return The field's value.
 */
[[nodiscard]] unsigned pcie_field(uint32_t value, uint32_t mask);

/** @brief Size of every text the functions below write, its NUL included: each one fits. */
constexpr size_t PCIE_TEXT_SIZE = 64;

// ---- Writes, as v4 asked setpci for them: REG=VALUE:MASK changes only the bits in MASK (H2).

/**
 * @brief Gives what a masked write leaves in a register that holds @p old.
 *
 * @details Takes the bits in @p mask from @p value and the others from @p old, as setpci's
 * REG=VALUE:MASK does (H2). It is needed so that a plan shows what each write would leave, by
 * the same rule pcie_write() writes by. It is used by pcie_write(), and when a plan shows a write.
 *
 * @param[in] old    What the register holds.
 * @param[in] value  The bits to write.
 * @param[in] mask   Which bits of @p value to write.
 *
 * @return What the register holds after the write.
 */
[[nodiscard]] uint32_t pcie_masked(uint32_t old, uint32_t value, uint32_t mask);

/**
 * @brief Writes @p value of the register @p reg in hexadecimal, as setpci shows it.
 *
 * @details Writes 4 lowercase digits for a 16-bit register and 8 for a 32-bit one, with leading
 * zeros. It is needed so that a plan shows values as v4's setpci calls had them. It is used when
 * a plan shows what a register holds and what a write would leave there.
 *
 * @param[out] text   Receives the digits.
 * @param[in]  reg    The register, for its width.
 * @param[in]  value  The value.
 */
void pcie_hex(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value);

/**
 * @brief Writes a masked write of @p reg in setpci's notation, as v4 passed it to setpci.
 *
 * @details Writes the register's name, then @p value and @p mask with as many digits as the
 * register has: "CAP_EXP+30.w=0024:002f". It is needed so that a plan, and a warning about a
 * write that wasn't made, name the write as v4 did. It is used for each register write that link
 * --lock or link --unlock would make, or couldn't make.
 *
 * @param[out] text   Receives the write.
 * @param[in]  reg    The register.
 * @param[in]  value  The bits to write.
 * @param[in]  mask   Which bits of @p value to write.
 */
void pcie_write_text(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask);

// ---- v4's words for register values.

/**
 * @brief Writes a link speed in v4's words, as v4's gen_name(): "16GT/s (Gen4)".
 *
 * @details Names the generations 1 to 5; any other speed is "unknown (N)". It is needed so that
 * every message shows a speed as v4 did. It is used for the speed to lock at, the speed a link
 * trained at, the highest speeds of the GPU and the port, and a link's target speed.
 *
 * @param[out] text   Receives the words.
 * @param[in]  speed  The speed as its generation, as a link speed field holds it.
 */
void pcie_speed_text(char text[static PCIE_TEXT_SIZE], unsigned speed);

/**
 * @brief Writes a Device/Port Type in v4's words, as v4's type_name(): "switch downstream port".
 *
 * @details Names the five types the path can hold; any other is "port type N". It is needed for
 * the message that stops link when the port above the GPU isn't a switch downstream port. It is
 * used in link's checks.
 *
 * @param[out] text  Receives the words.
 * @param[in]  type  The Device/Port Type field.
 */
void pcie_type_text(char text[static PCIE_TEXT_SIZE], unsigned type);

/**
 * @brief Writes the link's speed and width in v4's words, as v4's link_line(): "16GT/s (Gen4) x4".
 *
 * @details Takes the Current Link Speed and the Negotiated Link Width from @p link_status. It is
 * needed to show the link as v4 did. It is used through pcie_link_words(), and by the unit tests,
 * which give it every value.
 *
 * @param[out] text         Receives the words.
 * @param[in]  link_status  Link Status, as read.
 */
void pcie_link_text(char text[static PCIE_TEXT_SIZE], uint32_t link_status);

/**
 * @brief Writes Link Control 2 in v4's words, as v4's lnkctl2_line().
 *
 * @details Gives the Target Link Speed, and whether autonomous speed changes are on: "target
 * 16GT/s (Gen4), autonomous speed changes OFF". It is needed to show whether the lock holds, as
 * v4 did. It is used through pcie_lnkctl2_words(), and by the unit tests, which give it every
 * value.
 *
 * @param[out] text            Receives the words.
 * @param[in]  link_control_2  Link Control 2, as read.
 */
void pcie_lnkctl2_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control_2);

/**
 * @brief Writes ASPM Control in Link Control in v4's words, as v4's aspm_line(): "ASPM off".
 *
 * @details Names each value the field can hold: off, L0s, L1, or L0s+L1. It is needed to show
 * whether ASPM is off, as v4 did. It is used through pcie_aspm_words(), and by the unit tests,
 * which give it every value.
 *
 * @param[out] text          Receives the words.
 * @param[in]  link_control  Link Control, as read.
 */
void pcie_aspm_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control);

/**
 * @brief Writes the enable bits of L1 PM Substates Control 1 in v4's words, as v4's l1ss_line().
 *
 * @details Gives "L1 substates off" when none of the four is on, otherwise "L1 substates ON
 * (0xf)" with the bits that are. It is needed to show whether L1 substates are off, as v4 did. It
 * is used through pcie_l1ss_words(), and by the unit tests, which give it every value.
 *
 * @param[out] text       Receives the words.
 * @param[in]  control_1  L1 PM Substates Control 1, as read.
 */
void pcie_l1ss_text(char text[static PCIE_TEXT_SIZE], uint32_t control_1);

// ---- A device's registers, read and put in v4's words, as v4's helper functions do.

/**
 * @brief Reads the Device/Port Type of the device at @p address, as v4's port_type().
 *
 * @details Reads PCI Express Capabilities and takes its Device/Port Type field. It is needed to
 * check that the port above the GPU is a switch downstream port, where the lock goes, and to find
 * the links on the path. It is used in link's checks, before link --lock's steps that write
 * (H1), and when link --lock turns off ASPM on each link.
 *
 * @param[in]  address  The device's PCI address.
 * @param[out] type     Receives the Device/Port Type; set only on success.
 *
 * @retval true   The type is in @p type.
 * @retval false  The register can't be read.
 */
[[nodiscard]] bool pcie_port_type(const char address[static PCI_ADDRESS_SIZE], unsigned *type);

/**
 * @brief Reads the Max Link Speed of the device at @p address, as v4's max_gen().
 *
 * @details Reads Link Capabilities and takes its Max Link Speed field. It is needed to check that
 * the link can run at the speed asked for, and to know each end's default target. It is used in
 * link's checks, and by link --unlock.
 *
 * @param[in] address  The device's PCI address.
 *
 * @return The speed as its generation, or 0 if it can't be read, which v4 showed as "unknown (0)".
 */
[[nodiscard]] unsigned pcie_max_speed(const char address[static PCI_ADDRESS_SIZE]);

/**
 * @brief Reads the Current Link Speed of the device at @p address, as v4's cur_gen().
 *
 * @details Reads Link Status and takes its Current Link Speed field. It is needed to check the
 * speed the link trained at. It is used by link --lock after the retrain and after the driver
 * loaded, and by link --unlock to say the speed the link stays at.
 *
 * @param[in] address  The device's PCI address.
 *
 * @return The speed as its generation, or 0 if it can't be read, which v4 showed as "unknown (0)".
 */
[[nodiscard]] unsigned pcie_current_speed(const char address[static PCI_ADDRESS_SIZE]);

/**
 * @brief Writes a Link Status already read in v4's words, or v4's word for one that couldn't be.
 *
 * @details With @p status PCIE_OK, writes as pcie_link_text() does; otherwise "unreadable", as
 * v4's link_line() did. It is needed so that a register read once can be both judged and shown.
 * It is used when link and status show the link, and by pcie_link_line().
 *
 * @param[out] text         Receives the words.
 * @param[in]  status       What pcie_read() returned for Link Status.
 * @param[in]  link_status  What it read.
 */
void pcie_link_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_status);

/**
 * @brief Writes a Link Control 2 already read in v4's words, or v4's words for one that couldn't
 * be.
 *
 * @details With @p status PCIE_OK, writes as pcie_lnkctl2_text() does; otherwise "LnkCtl2
 * unreadable", as v4's lnkctl2_line() did. It is needed so that a register read once can be both
 * judged and shown. It is used when link and status show the port and the GPU, when status finds
 * the lock lost, and by pcie_lnkctl2_line().
 *
 * @param[out] text            Receives the words.
 * @param[in]  status          What pcie_read() returned for Link Control 2.
 * @param[in]  link_control_2  What it read.
 */
void pcie_lnkctl2_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_control_2);

/**
 * @brief Writes the ASPM Control of a Link Control already read in v4's words, or v4's words for
 * one that couldn't be.
 *
 * @details With @p status PCIE_OK, writes as pcie_aspm_text() does; otherwise "ASPM ?", as v4's
 * aspm_line() did. It is needed so that a register read once can be both judged and shown. It is
 * used when link and status show the port and the GPU, and by pcie_aspm_line().
 *
 * @param[out] text          Receives the words.
 * @param[in]  status        What pcie_read() returned for Link Control.
 * @param[in]  link_control  What it read.
 */
void pcie_aspm_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_control);

/**
 * @brief Writes an L1 PM Substates Control 1 already read in v4's words, or v4's words for one
 * that couldn't be.
 *
 * @details With @p status PCIE_OK, writes as pcie_l1ss_text() does; otherwise "no L1 substates",
 * v4's words for a device without the capability, which it also used for one that doesn't answer.
 * It is needed so that a register read once can be both judged and shown. It is used when link
 * and status show the port and the GPU, and by pcie_l1ss_line().
 *
 * @param[out] text       Receives the words.
 * @param[in]  status     What pcie_read() returned for L1 PM Substates Control 1.
 * @param[in]  control_1  What it read.
 */
void pcie_l1ss_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t control_1);

/**
 * @brief Reads Link Status of the device at @p address and writes it in v4's words, as v4's
 * link_line().
 *
 * @details Reads the register afresh and writes as pcie_link_words() does. It is needed where a
 * register is only shown, not judged. It is used by the unit tests' driver and the fuzzer, which
 * compare v4's words with the registers of a fake device; egpuctl itself shows Link Status
 * through pcie_link_words().
 *
 * @param[out] text     Receives the words.
 * @param[in]  address  The device's PCI address.
 */
void pcie_link_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE]);

/**
 * @brief Reads Link Control 2 of the device at @p address and writes it in v4's words, as v4's
 * lnkctl2_line().
 *
 * @details Reads the register afresh and writes as pcie_lnkctl2_words() does. It is needed where
 * a register is only shown, not judged. It is used by the unit tests' driver and the fuzzer,
 * which compare v4's words with the registers of a fake device; egpuctl itself shows Link Control
 * 2 through pcie_lnkctl2_words().
 *
 * @param[out] text     Receives the words.
 * @param[in]  address  The device's PCI address.
 */
void pcie_lnkctl2_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE]);

/**
 * @brief Reads ASPM Control of the device at @p address and writes it in v4's words, as v4's
 * aspm_line().
 *
 * @details Reads Link Control afresh and writes as pcie_aspm_words() does. It is needed where a
 * register is only shown, not judged. It is used when link --lock shows each link once ASPM is
 * off, and by the unit tests' driver and the fuzzer.
 *
 * @param[out] text     Receives the words.
 * @param[in]  address  The device's PCI address.
 */
void pcie_aspm_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE]);

/**
 * @brief Reads the L1 substates of the device at @p address and writes them in v4's words, as
 * v4's l1ss_line().
 *
 * @details Reads L1 PM Substates Control 1 afresh and writes as pcie_l1ss_words() does. It is
 * needed where a register is only shown, not judged. It is used when link --lock shows each link
 * once L1 substates are off, and by the unit tests' driver and the fuzzer.
 *
 * @param[out] text     Receives the words.
 * @param[in]  address  The device's PCI address.
 */
void pcie_l1ss_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE]);

#endif
