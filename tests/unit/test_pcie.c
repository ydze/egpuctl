/**
 * @file test_pcie.c
 * @brief Unit test of the parts of pcie.c that don't read a device: the register constants, fields,
 * masked writes, setpci's notation, and the words for every value.
 *
 * @details Checks the register constants of pcie_regs.h against libpci's own, at compile time
 * (C4); then fields, masked writes as setpci makes them, values and writes in setpci's notation,
 * setpci's names for the registers, and the words for every value each field can hold, with every
 * other bit of the register clear and set, against tables of the words written out here. It is
 * needed because egpuctl decides from these values whether the link is locked, writes the lock
 * through these masks, and shows the registers in these words, which the user reads to tell
 * whether the lock holds: a constant or a word wrong here would be wrong everywhere. It runs as
 * CTest's test pcie; the check registers reads and writes registers on fake systems.
 *
 * @see pcie.h
 * @see pcie_regs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

// libpci's names for the same registers, written independently of pcie_regs.h.
#include <pci/header.h>

#include "check.h"
#include "pcie.h"
#include "pcie_regs.h"

// ---- pcie_regs.h agrees with libpci's header. The compiler checks these; a mismatch stops the
// build.

static_assert(PCIE_VENDOR_ID == PCI_VENDOR_ID);
static_assert(PCIE_CAP_ID_PCI_EXPRESS == PCI_CAP_ID_EXP);
static_assert(PCIE_EXT_CAP_ID_L1_PM_SUBSTATES == PCI_EXT_CAP_ID_L1PM);
static_assert(PCIE_CAPABILITIES == PCI_EXP_FLAGS);
static_assert(PCIE_CAPABILITIES_PORT_TYPE == PCI_EXP_FLAGS_TYPE);
static_assert(PCIE_PORT_TYPE_ENDPOINT == PCI_EXP_TYPE_ENDPOINT);
static_assert(PCIE_PORT_TYPE_LEGACY_ENDPOINT == PCI_EXP_TYPE_LEG_END);
static_assert(PCIE_PORT_TYPE_ROOT_PORT == PCI_EXP_TYPE_ROOT_PORT);
static_assert(PCIE_PORT_TYPE_UPSTREAM == PCI_EXP_TYPE_UPSTREAM);
static_assert(PCIE_PORT_TYPE_DOWNSTREAM == PCI_EXP_TYPE_DOWNSTREAM);
static_assert(PCIE_LINK_CAPABILITIES == PCI_EXP_LNKCAP);
static_assert(PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED == PCI_EXP_LNKCAP_SPEED);
static_assert(PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING == PCI_EXP_LNKCAP_DLLA);
static_assert(PCIE_LINK_CONTROL == PCI_EXP_LNKCTL);
static_assert(PCIE_LINK_CONTROL_ASPM_CONTROL == PCI_EXP_LNKCTL_ASPM);
static_assert(PCIE_LINK_CONTROL_RETRAIN_LINK == PCI_EXP_LNKCTL_RETRAIN);
static_assert(PCIE_LINK_STATUS == PCI_EXP_LNKSTA);
static_assert(PCIE_LINK_STATUS_CURRENT_LINK_SPEED == PCI_EXP_LNKSTA_SPEED);
static_assert(PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH == PCI_EXP_LNKSTA_WIDTH);
static_assert(PCIE_LINK_STATUS_LINK_TRAINING == PCI_EXP_LNKSTA_TRAIN);
static_assert(PCIE_LINK_STATUS_DLL_LINK_ACTIVE == PCI_EXP_LNKSTA_DL_ACT);
static_assert(PCIE_LINK_CONTROL_2 == PCI_EXP_LNKCTL2);
static_assert(PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED == PCI_EXP_LNKCTL2_SPEED(0xffff));
static_assert(PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE == PCI_EXP_LNKCTL2_SPEED_DIS);
// The lock's mask, 002f in its writes: target speed and hardware autonomous speed disable.
static_assert(PCIE_LINK_CONTROL_2_LOCK == 0x002f);
static_assert(PCIE_L1_PM_SUBSTATES_CONTROL_1 == PCI_L1PM_SUBSTAT_CTL1);
static_assert(PCIE_L1_PM_SUBSTATES_PCI_PM_L1_2_ENABLE == PCI_L1PM_SUBSTAT_CTL1_PM_L12);
static_assert(PCIE_L1_PM_SUBSTATES_PCI_PM_L1_1_ENABLE == PCI_L1PM_SUBSTAT_CTL1_PM_L11);
static_assert(PCIE_L1_PM_SUBSTATES_ASPM_L1_2_ENABLE == PCI_L1PM_SUBSTAT_CTL1_ASPM_L12);
static_assert(PCIE_L1_PM_SUBSTATES_ASPM_L1_1_ENABLE == PCI_L1PM_SUBSTAT_CTL1_ASPM_L11);
// The mask that turns L1 substates off: the four enable bits.
static_assert(PCIE_L1_PM_SUBSTATES_ENABLES == 0x0000000f);

// ---- The words for each value, written out a second time, apart from pcie.c's

/** @brief The words for each link speed with a name, by the field's value. */
static const char *const speeds[] = { [1] = "2.5GT/s (Gen1)", [2] = "5GT/s (Gen2)", [3] = "8GT/s (Gen3)", [4] = "16GT/s (Gen4)", [5] = "32GT/s (Gen5)" };

/** @brief The words for each Device/Port Type with a name, by the field's value. */
static const char *const types[] = { [0] = "endpoint", [1] = "legacy endpoint", [4] = "root port", [5] = "switch upstream port", [6] = "switch downstream port" };

/** @brief The words for each value of ASPM Control. */
static const char *const aspm_words[] = { "ASPM off", "ASPM L0s", "ASPM L1", "ASPM L0s+L1" };

/** @brief The text pcie.c writes, which each check compares with want. */
static char text[PCIE_TEXT_SIZE];

/**
 * @brief The text pcie.c must write.
 *
 * @details Twice the size of text, so a text that pcie.c had to cut can't match a want cut the
 * same way.
 */
static char want[2 * PCIE_TEXT_SIZE];

/** @brief The words for a speed, as write_speed() writes them. */
static char speed[PCIE_TEXT_SIZE];

/** @brief The length of the longest words pcie.c wrote, which must leave room in their buffer. */
static size_t longest;

/**
 * @brief Writes the words for the speed @p value into speed.
 *
 * @details Writes the words for a speed with a name, or "unknown (N)" for any other value. It is
 * needed because pcie.c's words for a speed appear in the words for the link and for Link
 * Control 2 too. It is used for every speed the test gives but the largest, whose words are written
 * out where it is checked.
 *
 * @param[in] value  The speed field's value.
 */
static void write_speed(unsigned value)
{
    if (value < sizeof speeds / sizeof speeds[0] && speeds[value] != nullptr) {
        (void)snprintf(speed, sizeof speed, "%s", speeds[value]);
    } else {
        (void)snprintf(speed, sizeof speed, "unknown (%u)", value);
    }
}

/**
 * @brief Checks that text is want, and keeps the longest text seen.
 *
 * @details Counts one check for @p line, and if it failed prints the register's value with what
 * pcie.c wrote and what it should have. It is needed so that each check of the words is one line
 * of the test. It is used for all of pcie.c's words; CHECK() checks its values and writes in
 * setpci's notation.
 *
 * @param[in] line   The test's line, which a failure names.
 * @param[in] what   The function checked, as a failure names it.
 * @param[in] value  The register's value the text is for, which a failure shows.
 */
static void same(int line, const char *what, uint32_t value)
{
    const size_t length = strlen(text);
    longest = length > longest ? length : longest;
    if (!check_that(strcmp(text, want) == 0, line, what)) {
        printf("  0x%08x: got [%s], want [%s]\n", value, text, want);
    }
}

/**
 * @brief Gives every bit outside @p mask set.
 *
 * @details It is needed because the words for a field must not depend on the register's other
 * bits: each value is checked again with them all set. It is used for each of pcie.c's functions
 * that takes a whole register, not a field's value.
 *
 * @param[in] mask  The field's bits.
 *
 * @return Every bit outside @p mask.
 */
static uint32_t noise(uint32_t mask)
{
    return ~mask;
}

/**
 * @brief Runs the test: fields, masked writes, setpci's notation, and the words for every value.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test pcie.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // Fields
    CHECK(pcie_field(0x0062, PCIE_CAPABILITIES_PORT_TYPE) == 6);
    CHECK(pcie_field(0x3044, PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH) == 4);
    CHECK(pcie_field(0x3044, PCIE_LINK_STATUS_CURRENT_LINK_SPEED) == 4);
    CHECK(pcie_field(0x3044, PCIE_LINK_STATUS_DLL_LINK_ACTIVE) == 1);
    CHECK(pcie_field(0xffffffff, PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING) == 1);
    CHECK(pcie_field(0xffffffff, 0x80000000) == 1);
    CHECK(pcie_field(0xffffffff, 0xffffffff) == 0xffffffff);
    CHECK(pcie_field(0x12345678, 0) == 0);

    // Masked writes, as setpci makes them: the bits in the mask from the value, the rest kept
    CHECK(pcie_masked(0x0004, 0x0024, 0x002f) == 0x0024);
    CHECK(pcie_masked(0x1045, 0x0024, 0x002f) == 0x1064);
    CHECK(pcie_masked(0xffc0, 0x0024, 0x002f) == 0xffe4);
    CHECK(pcie_masked(0x0043, 0x0000, 0x0003) == 0x0040);
    CHECK(pcie_masked(0x0042, 0x0020, 0x0020) == 0x0062);
    CHECK(pcie_masked(0x0040, 0xffff, 0x0000) == 0x0040);
    CHECK(pcie_masked(0x4000001f, 0x00000000, 0x0000000f) == 0x40000010);
    CHECK(pcie_masked(0xffffffff, 0x00000000, 0xffffffff) == 0x00000000);
    CHECK(pcie_masked(0x12345678, 0xffffffff, 0x00ff00ff) == 0x12ff56ff);

    // Values and writes in setpci's notation, as a plan shows them and setpci takes them
    pcie_hex(text, PCIE_REG_LINK_CONTROL_2, 0x24);
    CHECK(strcmp(text, "0024") == 0);
    pcie_hex(text, PCIE_REG_LINK_CONTROL, 0xffff);
    CHECK(strcmp(text, "ffff") == 0);
    pcie_hex(text, PCIE_REG_L1SS_CONTROL_1, 0xf);
    CHECK(strcmp(text, "0000000f") == 0);
    pcie_hex(text, PCIE_REG_LINK_CAPABILITIES, 0xffffffff);
    CHECK(strcmp(text, "ffffffff") == 0);
    pcie_write_text(text, PCIE_REG_LINK_CONTROL_2, 0x24, 0x2f);
    CHECK(strcmp(text, "CAP_EXP+30.w=0024:002f") == 0);
    pcie_write_text(text, PCIE_REG_LINK_CONTROL, 0x20, 0x20);
    CHECK(strcmp(text, "CAP_EXP+10.w=0020:0020") == 0);
    pcie_write_text(text, PCIE_REG_LINK_CONTROL, 0, 3);
    CHECK(strcmp(text, "CAP_EXP+10.w=0000:0003") == 0);
    pcie_write_text(text, PCIE_REG_L1SS_CONTROL_1, 0, 0xf);
    CHECK(strcmp(text, "ECAP_L1PM+08.l=00000000:0000000f") == 0);
    pcie_write_text(text, PCIE_REG_L1SS_CONTROL_1, 0xffffffff, 0xffffffff);
    CHECK(strcmp(text, "ECAP_L1PM+08.l=ffffffff:ffffffff") == 0);

    // setpci's names; L1 PM Substates Control 1 is at +08, with the enable bits, not at +04, the
    // Capabilities, which only say what the device supports.
    CHECK(strcmp(pcie_reg_name(PCIE_REG_VENDOR_ID), "VENDOR_ID.w") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_CAPABILITIES), "CAP_EXP+02.w") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_LINK_CAPABILITIES), "CAP_EXP+0c.l") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_LINK_CONTROL), "CAP_EXP+10.w") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_LINK_STATUS), "CAP_EXP+12.w") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_LINK_CONTROL_2), "CAP_EXP+30.w") == 0);
    CHECK(strcmp(pcie_reg_name(PCIE_REG_L1SS_CONTROL_1), "ECAP_L1PM+08.l") == 0);

    // pcie_speed_text(): every speed a 4-bit field holds, 0 for one that couldn't be read, and more
    for (unsigned value = 0; value < 64; value++) {
        pcie_speed_text(text, value);
        write_speed(value);
        memcpy(want, speed, sizeof speed);
        same(__LINE__, "pcie_speed_text", value);
    }
    pcie_speed_text(text, 4294967295u);
    memcpy(want, "unknown (4294967295)", sizeof "unknown (4294967295)");
    same(__LINE__, "pcie_speed_text", 4294967295u);

    // pcie_type_text(): every Device/Port Type
    for (unsigned value = 0; value < 64; value++) {
        pcie_type_text(text, value);
        if (value < sizeof types / sizeof types[0] && types[value] != nullptr) {
            (void)snprintf(want, sizeof want, "%s", types[value]);
        } else {
            (void)snprintf(want, sizeof want, "port type %u", value);
        }
        same(__LINE__, "pcie_type_text", value);
    }

    // pcie_link_text(): every speed and width, with every other bit of Link Status clear and set
    for (uint32_t value = 0; value < 0x400; value++) {
        write_speed(value & 0xfu);
        (void)snprintf(want, sizeof want, "%s x%u", speed, value >> 4u);
        pcie_link_text(text, value);
        same(__LINE__, "pcie_link_text", value);
        pcie_link_text(text, value | noise(0x03ff));
        same(__LINE__, "pcie_link_text, other bits set", value | noise(0x03ff));
    }

    // pcie_lnkctl2_text(): every target speed, with autonomous speed changes on and off
    for (uint32_t value = 0; value < 0x40; value++) {
        write_speed(value & 0xfu);
        (void)snprintf(want, sizeof want, "target %s, autonomous speed changes %s", speed, (value & 0x20u) != 0 ? "OFF" : "on");
        pcie_lnkctl2_text(text, value);
        same(__LINE__, "pcie_lnkctl2_text", value);
        pcie_lnkctl2_text(text, value | noise(0x002f));
        same(__LINE__, "pcie_lnkctl2_text, other bits set", value | noise(0x002f));
    }

    // pcie_aspm_text(): every ASPM Control value
    for (uint32_t value = 0; value < 4; value++) {
        (void)snprintf(want, sizeof want, "%s", aspm_words[value]);
        pcie_aspm_text(text, value);
        same(__LINE__, "pcie_aspm_text", value);
        pcie_aspm_text(text, value | noise(0x0003));
        same(__LINE__, "pcie_aspm_text, other bits set", value | noise(0x0003));
    }

    // pcie_l1ss_text(): every combination of the four enable bits
    for (uint32_t value = 0; value < 16; value++) {
        if (value == 0) {
            (void)snprintf(want, sizeof want, "L1 substates off");
        } else {
            (void)snprintf(want, sizeof want, "L1 substates ON (0x%x)", value);
        }
        pcie_l1ss_text(text, value);
        same(__LINE__, "pcie_l1ss_text", value);
        pcie_l1ss_text(text, value | noise(0x000f));
        same(__LINE__, "pcie_l1ss_text, other bits set", value | noise(0x000f));
    }

    // Everything fit, with room to spare
    printf("longest text: %zu characters\n", longest);
    CHECK(longest == strlen("target 2.5GT/s (Gen1), autonomous speed changes OFF"));
    CHECK(longest < PCIE_TEXT_SIZE - 1);

    return check_summary();
}
