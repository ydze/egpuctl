/**
 * @file pcie.c
 * @brief Implementation of pcie.h: registers read and written with libpci, through sysfs only.
 *
 * @details Implements pcie.h with libpci, opened on the first access with its sysfs method alone,
 * so that it never falls back to I/O ports or /dev/mem, past the kernel. A table gives each
 * register's place, offset, width and v4's name; each access finds the register's capability
 * afresh and checks that the register lies in its part of the configuration space. libpci's
 * errors stop egpuctl, and its warnings are dropped, as the reads and writes report every failure
 * themselves. Keeping every register access in this one file is needed so that a review finds
 * each rule (H2, H3) in one place. It runs whenever a command reads, writes or shows a register.
 *
 * @see pcie.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "pcie.h"

#include <stdarg.h>
#include <stdbit.h>
#include <stdio.h>

#include <pci/pci.h>

#include "output.h"
#include "pcie_regs.h"
#include "texts.h"

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/** @brief Where a register lies in a device's configuration space. */
enum place {
    /** The header, at a fixed offset. */
    IN_HEADER,
    /** The PCI Express capability. */
    IN_PCI_EXPRESS,
    /** The L1 PM Substates extended capability. */
    IN_L1_PM_SUBSTATES,
};

/** @brief Where a register lies, how wide it is, and v4's name for it. */
struct reg_info {
    /** The part of the configuration space it lies in. */
    enum place place;
    /** Its offset from the start of that part. */
    unsigned offset;
    /** Its width in bytes: 2 or 4, v4's .w and .l. */
    unsigned width;
    /** Its name in setpci's notation, shown as it is, like the command names; not a text. */
    const char *name;
};

/** @brief One row per register of enum pcie_reg, at its value. */
static const struct reg_info registers[] = {
    [PCIE_REG_VENDOR_ID] = {
        .place = IN_HEADER,
        .offset = PCIE_VENDOR_ID,
        .width = 2,
        .name = "VENDOR_ID.w",
    },
    [PCIE_REG_CAPABILITIES] = {
        .place = IN_PCI_EXPRESS,
        .offset = PCIE_CAPABILITIES,
        .width = 2,
        .name = "CAP_EXP+02.w",
    },
    [PCIE_REG_LINK_CAPABILITIES] = {
        .place = IN_PCI_EXPRESS,
        .offset = PCIE_LINK_CAPABILITIES,
        .width = 4,
        .name = "CAP_EXP+0c.l",
    },
    [PCIE_REG_LINK_CONTROL] = {
        .place = IN_PCI_EXPRESS,
        .offset = PCIE_LINK_CONTROL,
        .width = 2,
        .name = "CAP_EXP+10.w",
    },
    [PCIE_REG_LINK_STATUS] = {
        .place = IN_PCI_EXPRESS,
        .offset = PCIE_LINK_STATUS,
        .width = 2,
        .name = "CAP_EXP+12.w",
    },
    [PCIE_REG_LINK_CONTROL_2] = {
        .place = IN_PCI_EXPRESS,
        .offset = PCIE_LINK_CONTROL_2,
        .width = 2,
        .name = "CAP_EXP+30.w",
    },
    [PCIE_REG_L1SS_CONTROL_1] = {
        .place = IN_L1_PM_SUBSTATES,
        .offset = PCIE_L1_PM_SUBSTATES_CONTROL_1,
        .width = 4,
        .name = "ECAP_L1PM+08.l",
    },
};
static_assert(ARRAY_SIZE(registers) == PCIE_REG_COUNT, "a row for every register");

/** @brief libpci's state, opened by the first read or write; nullptr while it isn't open. */
static struct pci_access *libpci;

/**
 * @brief Stops egpuctl with libpci's error message, as a failure with the result code pci-error.
 *
 * @details Formats libpci's message and fails with it; a message too long for its buffer is cut,
 * and says so (C2). As egpuctl uses libpci, its only error is running out of memory, and libpci
 * expects this handler not to return. It is needed because libpci's own handler would print to
 * stderr and exit by itself, outside egpuctl's output and result codes. Its noreturn is GNU's,
 * not C23's, because libpci's pointer to it has that as part of its type, which clang checks. It
 * is used by libpci when it meets an error.
 *
 * @param[in] format  libpci's printf format.
 * @param[in] ...     Its arguments.
 */
[[gnu::noreturn, gnu::format(printf, 1, 2)]] static void libpci_error(char *format, ...)
{
    char text[512];
    va_list ap;
    va_start(ap, format);
    const int length = vsnprintf(text, sizeof text, format, ap);
    va_end(ap);
    if (length < 0) {
        output_fail(RESULT_PCI_ERROR, TXT_PCIE_LIBPCI_FAILED, TXT_OUTPUT_BAD_MESSAGE);
    }
    // A message too long for the buffer is cut, and says so (C2).
    output_fail(RESULT_PCI_ERROR, (size_t)length < sizeof text ? TXT_PCIE_LIBPCI_FAILED : TXT_PCIE_LIBPCI_FAILED TXT_OUTPUT_CUT, text);
}

/**
 * @brief Drops libpci's warnings.
 *
 * @details libpci warns about a config file it couldn't open, read or write. A read then gives
 * all ones, which pcie_read() reports, and a write fails, which pcie_write() reports, so the
 * warning adds nothing. It is needed because libpci's own handler would print the warning to
 * stderr, which --json keeps for JSON alone. It is used by libpci when it would warn.
 *
 * @param[in] ...  libpci's arguments for its format, unused.
 */
[[gnu::format(printf, 1, 2)]] static void libpci_warning(char *, ...)
{
}

/**
 * @brief Gives libpci's state, opening libpci on the first call.
 *
 * @details Opens libpci with its sysfs method alone, as /sys/bus/pci: left to choose, libpci
 * could fall back to I/O ports or /dev/mem, past the kernel. It isn't opened writeable: a read
 * opens a device's config file read-only, and only a write, pci_write_word() or pci_write_long(),
 * has libpci open it for writing. It is needed so that libpci is set up once, with egpuctl's
 * handlers, before any access. It is used at the start of every read and write.
 *
 * @return libpci's state. Should libpci be out of memory, egpuctl stops instead.
 */
[[nodiscard]] static struct pci_access *session(void)
{
    if (libpci == nullptr) {
        struct pci_access *opened = pci_alloc();
        if (opened == nullptr) {
            output_fail(RESULT_PCI_ERROR, TXT_PCIE_LIBPCI_FAILED, TXT_PCIE_OUT_OF_MEMORY);
        }
        opened->method = PCI_ACCESS_SYS_BUS_PCI;
        opened->writeable = 0;
        opened->error = libpci_error;
        opened->warning = libpci_warning;
        pci_init(opened);
        libpci = opened;
    }
    return libpci;
}

void pcie_close(void)
{
    if (libpci != nullptr) {
        pci_cleanup(libpci);
        libpci = nullptr;
    }
}

/**
 * @brief Gives the value of @p count hexadecimal digits.
 *
 * @details Reads lowercase digits only, as a PCI address that args_is_pci_address() checked has.
 * It is needed to split an address into the numbers libpci takes. It is used by get_device().
 *
 * @param[in] digits  The digits.
 * @param[in] count   How many there are.
 *
 * @return Their value.
 *
 * @pre The digits are lowercase hexadecimal, as args_is_pci_address() checks.
 */
[[nodiscard]] static int hex_value(const char *digits, size_t count)
{
    int value = 0;
    for (size_t i = 0; i < count; i++) {
        const char c = digits[i];
        value = value * 16 + (c <= '9' ? c - '0' : c - 'a' + 10);
    }
    return value;
}

/**
 * @brief Gives libpci's device for @p address.
 *
 * @details Splits the address into its domain, bus, device and function. libpci doesn't look
 * whether the device is there; its config file is opened at the first read. It is needed because
 * libpci names a device by those numbers. It is used at the start of every read and write.
 *
 * @param[in] address  The device's PCI address.
 *
 * @return The device, for pci_free_dev() to free; nullptr if @p address isn't a PCI address.
 */
[[nodiscard]] static struct pci_dev *get_device(const char address[static PCI_ADDRESS_SIZE])
{
    if (!args_is_pci_address(address)) {
        return nullptr;
    }
    return pci_get_dev(session(), hex_value(&address[0], 4), hex_value(&address[5], 2), hex_value(&address[8], 2), hex_value(&address[11], 1));
}

/**
 * @brief Reads @p width bytes at @p pos in the configuration space of @p device.
 *
 * @details libpci gives all ones for a read that failed, the same as a device that doesn't answer
 * gives, so all ones is no value either way (H3). It is needed so that no caller can take all
 * ones for a value. It is used for every register read, and to check whether a device answers.
 *
 * @param[in]  device  The device.
 * @param[in]  pos     The register's offset in the configuration space.
 * @param[in]  width   Its width: 2 or 4 bytes.
 * @param[out] value   Receives the value; set only on success.
 *
 * @retval PCIE_OK          The value is in @p value.
 * @retval PCIE_UNREADABLE  The read gave all ones.
 */
[[nodiscard]] static enum pcie_status read_at(struct pci_dev *device, unsigned pos, unsigned width, uint32_t *value)
{
    uint32_t read;
    uint32_t all_ones;
    if (width == 2) {
        read = pci_read_word(device, (int)pos);
        all_ones = UINT16_MAX;
    } else {
        read = pci_read_long(device, (int)pos);
        all_ones = UINT32_MAX;
    }
    if (read == all_ones) {
        return PCIE_UNREADABLE;
    }
    *value = read;
    return PCIE_OK;
}

/**
 * @brief Finds the capability for @p place: where it starts, and where the part of the
 * configuration space it must lie in ends.
 *
 * @details libpci follows the device's own pointers to the capability, and one that points
 * outside its part, into the header say, is malformed: no register of it is there. A device
 * without the capability is told from one that doesn't answer by its Vendor ID. It is needed so
 * that a register is read only where it can be. It is used for every register outside the
 * header.
 *
 * @param[in]  device  The device.
 * @param[in]  place   IN_PCI_EXPRESS or IN_L1_PM_SUBSTATES.
 * @param[out] start   Receives where the capability starts.
 * @param[out] end     Receives where its part of the configuration space ends.
 *
 * @retval PCIE_OK          The capability starts at @p start, before @p end.
 * @retval PCIE_ABSENT      The device answers, but hasn't the capability.
 * @retval PCIE_UNREADABLE  The device doesn't answer, or the capability lies outside its part.
 */
[[nodiscard]] static enum pcie_status find(struct pci_dev *device, enum place place, unsigned *start, unsigned *end)
{
    const bool extended = place == IN_L1_PM_SUBSTATES;
    const struct pci_cap *cap = extended ? pci_find_cap(device, PCIE_EXT_CAP_ID_L1_PM_SUBSTATES, PCI_CAP_EXTENDED) : pci_find_cap(device, PCIE_CAP_ID_PCI_EXPRESS, PCI_CAP_NORMAL);
    if (cap == nullptr) {
        // Its list of capabilities can't be read either when the device doesn't answer.
        uint32_t vendor;
        return read_at(device, PCIE_VENDOR_ID, 2, &vendor) == PCIE_OK ? PCIE_ABSENT : PCIE_UNREADABLE;
    }
    const unsigned begin = extended ? PCIE_CONFIG_COMPATIBLE_SIZE : PCIE_CONFIG_HEADER_SIZE;
    *start = cap->addr;
    *end = extended ? PCIE_CONFIG_SIZE : PCIE_CONFIG_COMPATIBLE_SIZE;
    return cap->addr >= begin && cap->addr < *end ? PCIE_OK : PCIE_UNREADABLE;
}

/**
 * @brief Finds where @p reg lies in the configuration space of @p device.
 *
 * @details Adds the register's offset to the start of the header, or of its capability, which
 * find() looks for, and checks that the whole register lies in that part. It is needed so that
 * every read and write lands on the register meant. It is used by pcie_read() and pcie_write().
 *
 * @param[in]  device  The device.
 * @param[in]  reg     The register.
 * @param[out] pos     Receives the register's offset in the configuration space; set only on
 *                     success.
 *
 * @retval PCIE_OK          The register is at @p pos.
 * @retval PCIE_ABSENT      The device answers, but hasn't the register's capability.
 * @retval PCIE_UNREADABLE  The device doesn't answer, or the capability is malformed.
 */
[[nodiscard]] static enum pcie_status locate(struct pci_dev *device, enum pcie_reg reg, unsigned *pos)
{
    const struct reg_info *info = &registers[reg];
    unsigned start = 0;
    unsigned end = PCIE_CONFIG_HEADER_SIZE;
    if (info->place != IN_HEADER) {
        const enum pcie_status status = find(device, info->place, &start, &end);
        if (status != PCIE_OK) {
            return status;
        }
    }
    if (start + info->offset + info->width > end) {
        // The capability runs past its part: malformed too.
        return PCIE_UNREADABLE;
    }
    *pos = start + info->offset;
    return PCIE_OK;
}

enum pcie_status pcie_read(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t *value)
{
    *value = 0;
    struct pci_dev *device = get_device(address);
    if (device == nullptr) {
        // Not a PCI address, so no device is there.
        return PCIE_UNREADABLE;
    }
    unsigned pos = 0;
    enum pcie_status status = locate(device, reg, &pos);
    if (status == PCIE_OK) {
        status = read_at(device, pos, registers[reg].width, value);
    }
    pci_free_dev(device);
    return status;
}

/**
 * @brief Tells whether egpuctl writes @p reg: the three registers v4 writes, and nothing else.
 *
 * @details Allows Link Control, Link Control 2 and L1 PM Substates Control 1. It is needed so
 * that a mistake elsewhere can't make egpuctl write a register v4 never wrote. It is used at the
 * start of pcie_write().
 *
 * @param[in] reg  The register.
 *
 * @retval true   egpuctl writes it.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool writable(enum pcie_reg reg)
{
    return reg == PCIE_REG_LINK_CONTROL || reg == PCIE_REG_LINK_CONTROL_2 || reg == PCIE_REG_L1SS_CONTROL_1;
}

enum pcie_status pcie_write(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask, uint32_t *written)
{
    *written = 0;
    if (!writable(reg)) {
        return PCIE_WRITE_FAILED;
    }
    struct pci_dev *device = get_device(address);
    if (device == nullptr) {
        // Not a PCI address, so no device is there.
        return PCIE_UNREADABLE;
    }
    const unsigned width = registers[reg].width;
    unsigned pos = 0;
    uint32_t old = 0;
    enum pcie_status status = locate(device, reg, &pos);
    if (status == PCIE_OK) {
        status = read_at(device, pos, width, &old);
    }
    if (status == PCIE_OK) {
        // libpci opens the config file for writing for this, then closes it with the device.
        // It reports a write the kernel refused, which setpci, and so v4, never noticed. Bits of
        // VALUE and MASK past the register's width don't count, so WRITTEN is what it holds.
        const uint32_t all_ones = width == 2 ? UINT16_MAX : UINT32_MAX;
        const uint32_t result = pcie_masked(old, value, mask) & all_ones;
        const int done = width == 2 ? pci_write_word(device, (int)pos, (u16)result) : pci_write_long(device, (int)pos, result);
        if (done == 0) {
            status = PCIE_WRITE_FAILED;
        } else {
            *written = result;
        }
    }
    pci_free_dev(device);
    return status;
}

const char *pcie_reg_name(enum pcie_reg reg)
{
    return registers[reg].name;
}

unsigned pcie_field(uint32_t value, uint32_t mask)
{
    if (mask == 0) {
        // No field; shifting by 32 bits would be undefined.
        return 0;
    }
    return (value & mask) >> stdc_trailing_zeros(mask);
}

/**
 * @brief Writes a printf-style text into a buffer of PCIE_TEXT_SIZE.
 *
 * @details Formats the text, which always fits. The numbers in v4's words come from fields of 6
 * bits at most, so the longest is "target 2.5GT/s (Gen1), autonomous speed changes OFF", 51
 * characters, and test_pcie puts every value of every field into words. The longest write is
 * "ECAP_L1PM+08.l=ffffffff:ffffffff", 32. It is needed so that every text is built the same way,
 * with the compiler checking each format against its arguments. It is used for every text pcie.h
 * writes.
 *
 * @param[out] text    Receives the text.
 * @param[in]  format  printf format of the text.
 * @param[in]  ...     The format's arguments.
 */
[[gnu::format(printf, 2, 3)]] static void put(char text[static PCIE_TEXT_SIZE], const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    (void)vsnprintf(text, PCIE_TEXT_SIZE, format, ap);
    va_end(ap);
}

// ---- Writes.

uint32_t pcie_masked(uint32_t old, uint32_t value, uint32_t mask)
{
    return (old & ~mask) | (value & mask);
}

/**
 * @brief Gives how many hexadecimal digits a value of @p reg has: two for each byte.
 *
 * @details Gives 4 for a 16-bit register and 8 for a 32-bit one. It is needed to show values with
 * as many digits as setpci does. It is used by pcie_hex() and pcie_write_text().
 *
 * @param[in] reg  The register.
 *
 * @return The number of digits.
 */
[[nodiscard]] static int digits(enum pcie_reg reg)
{
    return (int)registers[reg].width * 2;
}

void pcie_hex(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value)
{
    put(text, "%0*x", digits(reg), value);
}

void pcie_write_text(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask)
{
    put(text, "%s=%0*x:%0*x", registers[reg].name, digits(reg), value, digits(reg), mask);
}

// ---- v4's words for register values.

void pcie_speed_text(char text[static PCIE_TEXT_SIZE], unsigned speed)
{
    static const char *const names[] = {
        [1] = TXT_PCIE_SPEED_GEN1,
        [2] = TXT_PCIE_SPEED_GEN2,
        [3] = TXT_PCIE_SPEED_GEN3,
        [4] = TXT_PCIE_SPEED_GEN4,
        [5] = TXT_PCIE_SPEED_GEN5,
    };
    if (speed < ARRAY_SIZE(names) && names[speed] != nullptr) {
        put(text, "%s", names[speed]);
    } else {
        put(text, TXT_PCIE_SPEED_UNKNOWN, speed);
    }
}

void pcie_type_text(char text[static PCIE_TEXT_SIZE], unsigned type)
{
    switch (type) {
    case PCIE_PORT_TYPE_ENDPOINT:
        put(text, "%s", TXT_PCIE_TYPE_ENDPOINT);
        break;
    case PCIE_PORT_TYPE_LEGACY_ENDPOINT:
        put(text, "%s", TXT_PCIE_TYPE_LEGACY_ENDPOINT);
        break;
    case PCIE_PORT_TYPE_ROOT_PORT:
        put(text, "%s", TXT_PCIE_TYPE_ROOT_PORT);
        break;
    case PCIE_PORT_TYPE_UPSTREAM:
        put(text, "%s", TXT_PCIE_TYPE_UPSTREAM);
        break;
    case PCIE_PORT_TYPE_DOWNSTREAM:
        put(text, "%s", TXT_PCIE_TYPE_DOWNSTREAM);
        break;
    default:
        put(text, TXT_PCIE_TYPE_OTHER, type);
        break;
    }
}

void pcie_link_text(char text[static PCIE_TEXT_SIZE], uint32_t link_status)
{
    char speed[PCIE_TEXT_SIZE];
    pcie_speed_text(speed, pcie_field(link_status, PCIE_LINK_STATUS_CURRENT_LINK_SPEED));
    put(text, TXT_PCIE_LINK, speed, pcie_field(link_status, PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH));
}

void pcie_lnkctl2_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control_2)
{
    char target[PCIE_TEXT_SIZE];
    pcie_speed_text(target, pcie_field(link_control_2, PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED));
    const bool fixed = (link_control_2 & PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE) != 0;
    put(text, TXT_PCIE_LNKCTL2, target, fixed ? TXT_PCIE_AUTONOMOUS_OFF : TXT_PCIE_AUTONOMOUS_ON);
}

void pcie_aspm_text(char text[static PCIE_TEXT_SIZE], uint32_t link_control)
{
    switch (pcie_field(link_control, PCIE_LINK_CONTROL_ASPM_CONTROL)) {
    case PCIE_ASPM_DISABLED:
        put(text, "%s", TXT_PCIE_ASPM_OFF);
        break;
    case PCIE_ASPM_L0S:
        put(text, "%s", TXT_PCIE_ASPM_L0S);
        break;
    case PCIE_ASPM_L1:
        put(text, "%s", TXT_PCIE_ASPM_L1);
        break;
    // PCIE_ASPM_L0S_L1, the last value two bits can hold.
    default:
        put(text, "%s", TXT_PCIE_ASPM_L0S_L1);
        break;
    }
}

void pcie_l1ss_text(char text[static PCIE_TEXT_SIZE], uint32_t control_1)
{
    const uint32_t enabled = control_1 & PCIE_L1_PM_SUBSTATES_ENABLES;
    if (enabled == 0) {
        put(text, "%s", TXT_PCIE_L1SS_OFF);
    } else {
        put(text, TXT_PCIE_L1SS_ON, enabled);
    }
}

// ---- A device's registers, read and put in v4's words.

bool pcie_port_type(const char address[static PCI_ADDRESS_SIZE], unsigned *type)
{
    uint32_t value;
    if (pcie_read(address, PCIE_REG_CAPABILITIES, &value) != PCIE_OK) {
        return false;
    }
    *type = pcie_field(value, PCIE_CAPABILITIES_PORT_TYPE);
    return true;
}

unsigned pcie_max_speed(const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    if (pcie_read(address, PCIE_REG_LINK_CAPABILITIES, &value) != PCIE_OK) {
        return 0;
    }
    return pcie_field(value, PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED);
}

unsigned pcie_current_speed(const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    if (pcie_read(address, PCIE_REG_LINK_STATUS, &value) != PCIE_OK) {
        return 0;
    }
    return pcie_field(value, PCIE_LINK_STATUS_CURRENT_LINK_SPEED);
}

void pcie_link_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_status)
{
    if (status == PCIE_OK) {
        pcie_link_text(text, link_status);
    } else {
        put(text, "%s", TXT_PCIE_LINK_UNREADABLE);
    }
}

void pcie_lnkctl2_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_control_2)
{
    if (status == PCIE_OK) {
        pcie_lnkctl2_text(text, link_control_2);
    } else {
        put(text, "%s", TXT_PCIE_LNKCTL2_UNREADABLE);
    }
}

void pcie_aspm_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t link_control)
{
    if (status == PCIE_OK) {
        pcie_aspm_text(text, link_control);
    } else {
        put(text, "%s", TXT_PCIE_ASPM_UNREADABLE);
    }
}

void pcie_l1ss_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status, uint32_t control_1)
{
    if (status == PCIE_OK) {
        pcie_l1ss_text(text, control_1);
    } else {
        // v4's words for "no such capability" too.
        put(text, "%s", TXT_PCIE_L1SS_NONE);
    }
}

void pcie_link_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    const enum pcie_status status = pcie_read(address, PCIE_REG_LINK_STATUS, &value);
    pcie_link_words(text, status, value);
}

void pcie_lnkctl2_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    const enum pcie_status status = pcie_read(address, PCIE_REG_LINK_CONTROL_2, &value);
    pcie_lnkctl2_words(text, status, value);
}

void pcie_aspm_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    const enum pcie_status status = pcie_read(address, PCIE_REG_LINK_CONTROL, &value);
    pcie_aspm_words(text, status, value);
}

void pcie_l1ss_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    const enum pcie_status status = pcie_read(address, PCIE_REG_L1SS_CONTROL_1, &value);
    pcie_l1ss_words(text, status, value);
}
