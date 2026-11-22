// pcie_driver.c - reads PCI registers through pcie.c, for check_registers.py.
//
//   pcie_driver ADDRESS [ADDRESS ...]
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
// Its last line is how many more files it has open after pcie_close() than at its start:
// "files +0", unless libpci leaks one per read.

#include <dirent.h>
#include <stdio.h>
#include <string.h>

#include "pcie.h"

static const enum pcie_reg every_reg[] = {
    PCIE_REG_VENDOR_ID, PCIE_REG_CAPABILITIES, PCIE_REG_LINK_CAPABILITIES,
    PCIE_REG_LINK_CONTROL, PCIE_REG_LINK_STATUS, PCIE_REG_LINK_CONTROL_2,
    PCIE_REG_L1SS_CONTROL_1,
};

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

static void print_registers(const char address[static PCI_ADDRESS_SIZE])
{
    for (size_t i = 0; i < sizeof every_reg / sizeof every_reg[0]; i++) {
        const char *name = pcie_reg_name(every_reg[i]);
        uint32_t value = 0;
        switch (pcie_read(address, every_reg[i], &value)) {
        case PCIE_OK:
            // as setpci prints it: 4 hex digits for a .w register, 8 for a .l one
            printf("%s %s %0*x\n", address, name, name[strlen(name) - 1] == 'l' ? 8 : 4, value);
            break;
        case PCIE_ABSENT:
            printf("%s %s absent\n", address, name);
            break;
        case PCIE_UNREADABLE:
            printf("%s %s unreadable\n", address, name);
            break;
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

int main(int argc, char *argv[])
{
    const int files = open_files();
    for (int i = 1; i < argc; i++) {
        char address[PCI_ADDRESS_SIZE] = "";
        if (snprintf(address, sizeof address, "%s", argv[i]) >= (int)sizeof address) {
            return 2;   // longer than a PCI address, which egpuctl never reads
        }
        print_registers(address);
        print_words(address);
    }
    pcie_close();
    printf("files %+d\n", open_files() - files);
    return 0;
}
