/**
 * @file pcie_driver.c
 * @brief Reads and writes PCI registers through pcie.c and prints what each gave, for the check
 * registers.
 *
 * @details For each address, prints each register egpuctl uses, by setpci's name, with its value
 * as setpci shows it, or why there is none; then pcie.c's words for them. With --write, writes
 * each register, by setpci's name, with VALUE under MASK, both in hex, through pcie_write(), and
 * prints what that gave: the write in setpci's notation and the value written, or absent,
 * unreadable or failed. Its last line is how many more files it has open after pcie_close() than
 * at its start: "files +0", unless libpci leaks one per read or write. It is needed so that the
 * check can see pcie.c and libpci read and write the config files of fake devices, and compare the
 * words for the reference with what the user's computer logged on Nov 22. It runs only from
 * check_registers.py, on fake systems, as CTest's test registers.
 *
 * @par Usage
 * @verbatim
 *   pcie_driver ADDRESS [ADDRESS ...]
 *   pcie_driver --write ADDRESS REG VALUE MASK [ADDRESS REG VALUE MASK ...]
 *
 *   0000:02:00.0 VENDOR_ID.w 8086
 *   0000:02:00.0 CAP_EXP+02.w 0062
 *   ...
 *   0000:02:00.0 ECAP_L1PM+08.l absent
 *   0000:02:00.0 type switch downstream port
 *   0000:02:00.0 max 16GT/s (Gen4)
 *   0000:02:00.0 current 16GT/s (Gen4)
 *   0000:02:00.0 link 16GT/s (Gen4) x4
 *   0000:02:00.0 lnkctl2 target 16GT/s (Gen4), autonomous speed changes on
 *   0000:02:00.0 aspm ASPM off
 *   0000:02:00.0 l1ss no L1 substates
 *   files +0
 *
 *   0000:02:00.0 CAP_EXP+30.w=0024:002f written 0024
 * @endverbatim
 * Exits with 0 once it has printed its lines, and with 2 where --write's arguments don't come in
 * fours, an address is longer than a PCI address, or a register isn't one egpuctl knows.
 *
 * @see pcie.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pcie.h"

/** @brief Every register egpuctl uses, in the order the driver prints them. */
static const enum pcie_reg every_reg[] = { PCIE_REG_VENDOR_ID, PCIE_REG_CAPABILITIES, PCIE_REG_LINK_CAPABILITIES, PCIE_REG_LINK_CONTROL, PCIE_REG_LINK_STATUS, PCIE_REG_LINK_CONTROL_2, PCIE_REG_L1SS_CONTROL_1 };

/** @brief How many registers every_reg holds. */
static constexpr size_t REG_COUNT = sizeof every_reg / sizeof every_reg[0];

/**
 * @brief Counts the files the driver has open, as the entries of /proc/self/fd.
 *
 * @details Counts every entry of the folder, its own descriptor and the folder's "." and ".."
 * included, which cancel out between two counts. It is needed to show that libpci leaves no file
 * open after pcie_close(), so egpuctl hands none on to the programs it runs. It is used at the
 * driver's start and at its end.
 *
 * @return The number of entries, or -1 if the folder can't be opened.
 */
static int open_files(void)
{
    DIR *folder = opendir("/proc/self/fd");
    if (folder == nullptr) {
        return -1;
    }
    int count = 0;
    while (readdir(folder) != nullptr) {
        count++;
    }
    (void)closedir(folder);
    return count;
}

/**
 * @brief Gives the word the driver prints for how a read or a write ended.
 *
 * @details Maps each enum pcie_status to a word of its own. It is needed so that the check can tell
 * why a register gave no value. It is used for every read or write that failed.
 *
 * @param[in] status  How the read or the write ended.
 *
 * @return "ok", "absent", "unreadable" or "failed"; "?" for a value the enum doesn't have.
 */
static const char *status_name(enum pcie_status status)
{
    switch (status) {
    case PCIE_OK:
        return "ok";
    case PCIE_ABSENT:
        return "absent";
    case PCIE_UNREADABLE:
        return "unreadable";
    case PCIE_WRITE_FAILED:
        return "failed";
    }
    return "?";
}

/**
 * @brief Prints each register of the device at @p address, as setpci shows it.
 *
 * @details Reads each register of every_reg through pcie_read() and prints a line with its name
 * and its value, four hexadecimal digits for a 16-bit register and eight for a 32-bit one, as
 * setpci prints them; or why it has none. It is needed so that the check sees each value as
 * libpci read it from the fake config file. It is used for every address given without --write.
 *
 * @param[in] address  The device's PCI address.
 */
static void print_registers(const char address[static PCI_ADDRESS_SIZE])
{
    for (size_t i = 0; i < REG_COUNT; i++) {
        const char *name = pcie_reg_name(every_reg[i]);
        uint32_t value = 0;
        const enum pcie_status status = pcie_read(address, every_reg[i], &value);
        if (status == PCIE_OK) {
            // setpci's name ends with the register's width: .w for 16 bits, .l for 32.
            printf("%s %s %0*x\n", address, name, name[strlen(name) - 1] == 'l' ? 8 : 4, value);
        } else {
            printf("%s %s %s\n", address, name, status_name(status));
        }
    }
}

/**
 * @brief Prints the words for the registers of the device at @p address.
 *
 * @details Prints the port type, the maximum and current speeds, and the link, Link Control 2,
 * ASPM and L1 substates, as egpuctl's lines show them; Link Status and Link Control 2 are read
 * here and put in words as link and status do, the rest through pcie.c's own functions. It is
 * needed so that the check can compare these words, put into egpuctl's lines, with what the user's
 * computer logged on Nov 22. It is used for every address given without --write, after
 * print_registers().
 *
 * @param[in] address  The device's PCI address.
 */
static void print_words(const char address[static PCI_ADDRESS_SIZE])
{
    char text[PCIE_TEXT_SIZE];
    unsigned type = 0;
    if (pcie_port_type(address, &type)) {
        pcie_type_text(text, type);
        printf("%s type %s\n", address, text);
    } else {
        printf("%s type unreadable\n", address);
    }
    pcie_speed_text(text, pcie_max_speed(address));
    printf("%s max %s\n", address, text);
    pcie_speed_text(text, pcie_current_speed(address));
    printf("%s current %s\n", address, text);

    uint32_t value = 0;
    enum pcie_status status = pcie_read(address, PCIE_REG_LINK_STATUS, &value);
    pcie_link_words(text, status, value);
    printf("%s link %s\n", address, text);
    status = pcie_read(address, PCIE_REG_LINK_CONTROL_2, &value);
    pcie_lnkctl2_words(text, status, value);
    printf("%s lnkctl2 %s\n", address, text);

    pcie_aspm_line(text, address);
    printf("%s aspm %s\n", address, text);
    pcie_l1ss_line(text, address);
    printf("%s l1ss %s\n", address, text);
}

/**
 * @brief Copies @p arg into @p address, if it fits a PCI address.
 *
 * @details Copies all of @p arg, or tells that it doesn't fit. It is needed because pcie.c takes
 * an address in a buffer of PCI_ADDRESS_SIZE bytes, and egpuctl never gives it a longer one:
 * args_parse() refuses it. It is used for every address on the command line.
 *
 * @param[out] address  Receives the address.
 * @param[in]  arg      The address as given.
 *
 * @retval true   It fits.
 * @retval false  It is longer than a PCI address.
 */
static bool take_address(char address[static PCI_ADDRESS_SIZE], const char *arg)
{
    return snprintf(address, PCI_ADDRESS_SIZE, "%s", arg) < (int)PCI_ADDRESS_SIZE;
}

/**
 * @brief Makes one write from the command line, and prints what it gave.
 *
 * @details Finds the register by its setpci name, writes VALUE under MASK through pcie_write(),
 * and prints the write in setpci's notation with the value written, or why it wasn't. It is
 * needed so that the check can give pcie.c any write, egpuctl's and others, and compare the
 * config file afterwards (H2, H3). It is used for each group of four arguments after --write.
 *
 * @param[in] args  ADDRESS, REG, VALUE and MASK, VALUE and MASK in hex.
 *
 * @retval true   The write was made, or tried, and its line printed.
 * @retval false  The address is too long, or the register isn't one egpuctl knows.
 */
static bool write_one(char *const args[static 4])
{
    char address[PCI_ADDRESS_SIZE] = "";
    if (!take_address(address, args[0])) {
        return false;
    }
    for (size_t i = 0; i < REG_COUNT; i++) {
        if (strcmp(args[1], pcie_reg_name(every_reg[i])) == 0) {
            const uint32_t value = (uint32_t)strtoul(args[2], nullptr, 16);
            const uint32_t mask = (uint32_t)strtoul(args[3], nullptr, 16);
            uint32_t written = 0;
            const enum pcie_status status = pcie_write(address, every_reg[i], value, mask, &written);
            char write[PCIE_TEXT_SIZE];
            pcie_write_text(write, every_reg[i], value, mask);
            if (status == PCIE_OK) {
                char hex[PCIE_TEXT_SIZE];
                pcie_hex(hex, every_reg[i], written);
                printf("%s %s written %s\n", address, write, hex);
            } else {
                printf("%s %s %s\n", address, write, status_name(status));
            }
            return true;
        }
    }
    return false;
}

/**
 * @brief Reads the registers of each address, or makes each write, then counts the open files.
 *
 * @details Counts the open files, reads or writes as the arguments say, closes libpci with
 * pcie_close(), and prints how many files are open now that weren't at the start. It is needed as
 * the driver's program. It runs once per case of the check registers.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  The addresses, or --write and groups of four.
 *
 * @retval 0  Every address was read, or every write made.
 * @retval 2  Arguments of --write not in fours, an address too long, or a register egpuctl doesn't
 *            know.
 */
int main(int argc, char *argv[])
{
    const int files = open_files();
    if (argc > 1 && strcmp(argv[1], "--write") == 0) {
        if ((argc - 2) % 4 != 0) {
            return 2;
        }
        for (int i = 2; i < argc; i += 4) {
            if (!write_one(&argv[i])) {
                return 2;
            }
        }
    } else {
        for (int i = 1; i < argc; i++) {
            char address[PCI_ADDRESS_SIZE] = "";
            if (!take_address(address, argv[i])) {
                return 2;
            }
            print_registers(address);
            print_words(address);
        }
    }
    pcie_close();
    printf("files %+d\n", open_files() - files);
    return 0;
}
