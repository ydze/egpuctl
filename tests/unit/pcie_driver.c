// pcie_driver.c - reads and writes PCI registers through pcie.c, for check_registers.py.
//
//   pcie_driver ADDRESS [ADDRESS ...]
//   pcie_driver --write ADDRESS REG VALUE MASK [ADDRESS REG VALUE MASK ...]
//
// For each ADDRESS, it prints each register egpuctl uses, by setpci's name, with its value as
// setpci shows it, or why there is none; then v4's words for them:
//
//   0000:02:00.0 VENDOR_ID.w 8086
//   0000:02:00.0 CAP_EXP+02.w 0062
//   ...
//   0000:02:00.0 ECAP_L1PM+08.l absent
//   0000:02:00.0 type switch downstream port
//   0000:02:00.0 max 16GT/s (Gen4)
//   0000:02:00.0 current 16GT/s (Gen4)
//   0000:02:00.0 link 16GT/s (Gen4) x4
//   0000:02:00.0 lnkctl2 target 16GT/s (Gen4), autonomous speed changes on
//   0000:02:00.0 aspm ASPM off
//   0000:02:00.0 l1ss no L1 substates
//
// With --write, it writes each REG, by setpci's name, with VALUE under MASK, both in hex, through
// pcie_write(), and prints what that gave: "0000:02:00.0 CAP_EXP+30.w=0024:002f written 0024",
// with the value written, or absent, unreadable or failed.
//
// Its last line is how many more files it has open after pcie_close() than at its start:
// "files +0", unless libpci leaks one per read or write.

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pcie.h"

static const enum pcie_reg every_reg[] = {
    PCIE_REG_VENDOR_ID, PCIE_REG_CAPABILITIES, PCIE_REG_LINK_CAPABILITIES,
    PCIE_REG_LINK_CONTROL, PCIE_REG_LINK_STATUS, PCIE_REG_LINK_CONTROL_2,
    PCIE_REG_L1SS_CONTROL_1,
};
static constexpr size_t REG_COUNT = sizeof every_reg / sizeof every_reg[0];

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

static void print_registers(const char address[static PCI_ADDRESS_SIZE])
{
    for (size_t i = 0; i < REG_COUNT; i++) {
        const char *name = pcie_reg_name(every_reg[i]);
        uint32_t value = 0;
        const enum pcie_status status = pcie_read(address, every_reg[i], &value);
        if (status == PCIE_OK) {
            // as setpci prints it: 4 hex digits for a .w register, 8 for a .l one
            printf("%s %s %0*x\n", address, name, name[strlen(name) - 1] == 'l' ? 8 : 4, value);
        } else {
            printf("%s %s %s\n", address, name, status_name(status));
        }
    }
}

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
    pcie_link_line(text, address);
    printf("%s link %s\n", address, text);
    pcie_lnkctl2_line(text, address);
    printf("%s lnkctl2 %s\n", address, text);
    pcie_aspm_line(text, address);
    printf("%s aspm %s\n", address, text);
    pcie_l1ss_line(text, address);
    printf("%s l1ss %s\n", address, text);
}

// ARG as an address for pcie.c: false if it is longer than a PCI address, which egpuctl never
// reads
static bool take_address(char address[static PCI_ADDRESS_SIZE], const char *arg)
{
    return snprintf(address, PCI_ADDRESS_SIZE, "%s", arg) < (int)PCI_ADDRESS_SIZE;
}

// One write: ADDRESS REG VALUE MASK, from the command line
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
            const enum pcie_status status =
                pcie_write(address, every_reg[i], value, mask, &written);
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
    return false;   // not a register egpuctl knows
}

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
