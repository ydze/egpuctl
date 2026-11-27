// pcie.c - PCI configuration registers through libpci. See pcie.h.

#include "pcie.h"

#include <stdarg.h>
#include <stdbit.h>
#include <stdio.h>

#include <pci/pci.h>

#include "output.h"
#include "pcie_regs.h"
#include "texts.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// Where a register lies
enum place {
    IN_HEADER,            // the header, at a fixed offset
    IN_PCI_EXPRESS,       // the PCI Express capability
    IN_L1_PM_SUBSTATES,   // the L1 PM Substates extended capability
};

// One row per register of enum pcie_reg. The names are setpci's names for the registers,
// shown as they are, like the command names; they aren't texts.
static const struct reg_info {
    enum place place;
    unsigned offset;      // from the start of its place
    unsigned width;       // in bytes: 2 or 4, v4's .w and .l
    const char *name;
} registers[] = {
    [PCIE_REG_VENDOR_ID] = { IN_HEADER, PCIE_VENDOR_ID, 2, "VENDOR_ID.w" },
    [PCIE_REG_CAPABILITIES] = { IN_PCI_EXPRESS, PCIE_CAPABILITIES, 2, "CAP_EXP+02.w" },
    [PCIE_REG_LINK_CAPABILITIES] = { IN_PCI_EXPRESS, PCIE_LINK_CAPABILITIES, 4,
                                     "CAP_EXP+0c.l" },
    [PCIE_REG_LINK_CONTROL] = { IN_PCI_EXPRESS, PCIE_LINK_CONTROL, 2, "CAP_EXP+10.w" },
    [PCIE_REG_LINK_STATUS] = { IN_PCI_EXPRESS, PCIE_LINK_STATUS, 2, "CAP_EXP+12.w" },
    [PCIE_REG_LINK_CONTROL_2] = { IN_PCI_EXPRESS, PCIE_LINK_CONTROL_2, 2, "CAP_EXP+30.w" },
    [PCIE_REG_L1SS_CONTROL_1] = { IN_L1_PM_SUBSTATES, PCIE_L1_PM_SUBSTATES_CONTROL_1, 4,
                                  "ECAP_L1PM+08.l" },
};
static_assert(ARRAY_SIZE(registers) == PCIE_REG_COUNT, "a row for every register");

static struct pci_access *libpci;   // opened by the first read

// libpci's errors. As egpuctl uses it, libpci has only one: running out of memory. libpci
// expects this not to return, so egpuctl stops here, as at any other failure. GNU's noreturn,
// not C23's: libpci's pointer to this has it as part of its type, which clang checks.
[[gnu::noreturn, gnu::format(printf, 1, 2)]]
static void libpci_error(char *format, ...)
{
    char text[512];
    va_list ap;
    va_start(ap, format);
    const int length = vsnprintf(text, sizeof text, format, ap);
    va_end(ap);
    if (length < 0) {
        output_fail(RESULT_PCI_ERROR, TXT_PCIE_LIBPCI_FAILED, TXT_OUTPUT_BAD_MESSAGE);
    }
    // A message too long for TEXT is cut, and says so (C2).
    output_fail(RESULT_PCI_ERROR,
                (size_t)length < sizeof text ? TXT_PCIE_LIBPCI_FAILED
                                             : TXT_PCIE_LIBPCI_FAILED TXT_OUTPUT_CUT,
                text);
}

// libpci's warnings: a config file it couldn't open, read or write. A read then gives all ones,
// which pcie_read() reports, and a write fails, which pcie_write() reports, so the warning adds
// nothing. And it mustn't reach stderr, which --json keeps for JSON alone.
[[gnu::format(printf, 1, 2)]]
static void libpci_warning(char *, ...)
{
}

// libpci, opened on the first read: only through /sys/bus/pci. Left to choose, libpci could
// fall back to I/O ports or /dev/mem, past the kernel. Not writeable: a read opens a device's
// config file read-only, and only a write, pci_write_word() or pci_write_long(), has libpci open
// it for writing.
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

// The value of COUNT hex digits that args_is_pci_address() has checked
[[nodiscard]] static int hex_value(const char *digits, size_t count)
{
    int value = 0;
    for (size_t i = 0; i < count; i++) {
        const char c = digits[i];
        value = value * 16 + (c <= '9' ? c - '0' : c - 'a' + 10);
    }
    return value;
}

// The device at ADDRESS for libpci, from the domain, bus, device and function in it. libpci
// doesn't look whether the device is there; its config file is opened at the first read.
[[nodiscard]] static struct pci_dev *get_device(const char address[static PCI_ADDRESS_SIZE])
{
    if (!args_is_pci_address(address)) {
        return nullptr;
    }
    return pci_get_dev(session(), hex_value(&address[0], 4), hex_value(&address[5], 2),
                       hex_value(&address[8], 2), hex_value(&address[11], 1));
}

// Reads WIDTH bytes at POS. libpci gives all ones for a read that failed, the same as a device
// that doesn't answer gives, so all ones is no value either way (H3).
[[nodiscard]] static enum pcie_status read_at(struct pci_dev *device, unsigned pos,
                                              unsigned width, uint32_t *value)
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

// Finds the capability for PLACE: where it starts, and where the part of the configuration
// space it must lie in ends. libpci follows the device's own pointers to it, and one that
// points outside that part, into the header say, is malformed: no register of it is there.
[[nodiscard]] static enum pcie_status find(struct pci_dev *device, enum place place,
                                           unsigned *start, unsigned *end)
{
    const bool extended = place == IN_L1_PM_SUBSTATES;
    const struct pci_cap *cap =
        extended ? pci_find_cap(device, PCIE_EXT_CAP_ID_L1_PM_SUBSTATES, PCI_CAP_EXTENDED)
                 : pci_find_cap(device, PCIE_CAP_ID_PCI_EXPRESS, PCI_CAP_NORMAL);
    if (cap == nullptr) {
        // Its list of capabilities can't be read either when the device doesn't answer.
        uint32_t vendor;
        return read_at(device, PCIE_VENDOR_ID, 2, &vendor) == PCIE_OK ? PCIE_ABSENT
                                                                       : PCIE_UNREADABLE;
    }
    const unsigned begin = extended ? PCIE_CONFIG_COMPATIBLE_SIZE : PCIE_CONFIG_HEADER_SIZE;
    *start = cap->addr;
    *end = extended ? PCIE_CONFIG_SIZE : PCIE_CONFIG_COMPATIBLE_SIZE;
    return cap->addr >= begin && cap->addr < *end ? PCIE_OK : PCIE_UNREADABLE;
}

// Where REG lies in the device's configuration space: in the header, or in its capability
[[nodiscard]] static enum pcie_status locate(struct pci_dev *device, enum pcie_reg reg,
                                             unsigned *pos)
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
        return PCIE_UNREADABLE;   // the capability runs past its part: malformed too
    }
    *pos = start + info->offset;
    return PCIE_OK;
}

enum pcie_status pcie_read(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg,
                           uint32_t *value)
{
    *value = 0;
    struct pci_dev *device = get_device(address);
    if (device == nullptr) {
        return PCIE_UNREADABLE;   // not a PCI address, so no device is there
    }
    unsigned pos = 0;
    enum pcie_status status = locate(device, reg, &pos);
    if (status == PCIE_OK) {
        status = read_at(device, pos, registers[reg].width, value);
    }
    pci_free_dev(device);
    return status;
}

// The registers egpuctl writes: the three v4 writes, and nothing else
[[nodiscard]] static bool writable(enum pcie_reg reg)
{
    return reg == PCIE_REG_LINK_CONTROL || reg == PCIE_REG_LINK_CONTROL_2
           || reg == PCIE_REG_L1SS_CONTROL_1;
}

enum pcie_status pcie_write(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg,
                            uint32_t value, uint32_t mask, uint32_t *written)
{
    *written = 0;
    if (!writable(reg)) {
        return PCIE_WRITE_FAILED;
    }
    struct pci_dev *device = get_device(address);
    if (device == nullptr) {
        return PCIE_UNREADABLE;   // not a PCI address, so no device is there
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
        const int done = width == 2 ? pci_write_word(device, (int)pos, (u16)result)
                                    : pci_write_long(device, (int)pos, result);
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
        return 0;   // no field; shifting by 32 bits would be undefined
    }
    return (value & mask) >> stdc_trailing_zeros(mask);
}

// Every text fits PCIE_TEXT_SIZE. The numbers in v4's words come from fields of 6 bits at most,
// so the longest is "target 2.5GT/s (Gen1), autonomous speed changes OFF", 51 characters, and
// test_pcie puts every value of every field into words. The longest write is
// "ECAP_L1PM+08.l=ffffffff:ffffffff", 32.
[[gnu::format(printf, 2, 3)]]
static void put(char text[static PCIE_TEXT_SIZE], const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    (void)vsnprintf(text, PCIE_TEXT_SIZE, format, ap);
    va_end(ap);
}

// ---- writes

uint32_t pcie_masked(uint32_t old, uint32_t value, uint32_t mask)
{
    return (old & ~mask) | (value & mask);
}

// Two hex digits for each byte of REG
[[nodiscard]] static int digits(enum pcie_reg reg)
{
    return (int)registers[reg].width * 2;
}

void pcie_hex(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value)
{
    put(text, "%0*x", digits(reg), value);
}

void pcie_write_text(char text[static PCIE_TEXT_SIZE], enum pcie_reg reg, uint32_t value,
                     uint32_t mask)
{
    put(text, "%s=%0*x:%0*x", registers[reg].name, digits(reg), value, digits(reg), mask);
}

// ---- v4's words for register values

void pcie_speed_text(char text[static PCIE_TEXT_SIZE], unsigned speed)
{
    static const char *const names[] = {
        [1] = TXT_PCIE_SPEED_GEN1, [2] = TXT_PCIE_SPEED_GEN2, [3] = TXT_PCIE_SPEED_GEN3,
        [4] = TXT_PCIE_SPEED_GEN4, [5] = TXT_PCIE_SPEED_GEN5,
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
    put(text, TXT_PCIE_LINK, speed,
        pcie_field(link_status, PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH));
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
    default:   // PCIE_ASPM_L0S_L1, the last value two bits can hold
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

// ---- a device's registers, read and put in v4's words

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

void pcie_link_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t link_status)
{
    if (status == PCIE_OK) {
        pcie_link_text(text, link_status);
    } else {
        put(text, "%s", TXT_PCIE_LINK_UNREADABLE);
    }
}

void pcie_lnkctl2_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                        uint32_t link_control_2)
{
    if (status == PCIE_OK) {
        pcie_lnkctl2_text(text, link_control_2);
    } else {
        put(text, "%s", TXT_PCIE_LNKCTL2_UNREADABLE);
    }
}

void pcie_aspm_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t link_control)
{
    if (status == PCIE_OK) {
        pcie_aspm_text(text, link_control);
    } else {
        put(text, "%s", TXT_PCIE_ASPM_UNREADABLE);
    }
}

void pcie_l1ss_words(char text[static PCIE_TEXT_SIZE], enum pcie_status status,
                     uint32_t control_1)
{
    if (status == PCIE_OK) {
        pcie_l1ss_text(text, control_1);
    } else {
        put(text, "%s", TXT_PCIE_L1SS_NONE);   // v4's words for "no such capability" too
    }
}

void pcie_link_line(char text[static PCIE_TEXT_SIZE], const char address[static PCI_ADDRESS_SIZE])
{
    uint32_t value;
    const enum pcie_status status = pcie_read(address, PCIE_REG_LINK_STATUS, &value);
    pcie_link_words(text, status, value);
}

void pcie_lnkctl2_line(char text[static PCIE_TEXT_SIZE],
                       const char address[static PCI_ADDRESS_SIZE])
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
