// link.c - the eGPU's link as v4 shows and checks it. See link.h.

#include "link.h"

#include "output.h"
#include "pcie_regs.h"
#include "texts.h"

static void read_register(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg,
                          struct link_register *read)
{
    read->status = pcie_read(address, reg, &read->value);
}

// In v4's order: lnkctl2_line(), aspm_line(), l1ss_line(), then max_gen() for the first line
static void read_device(const char address[static PCI_ADDRESS_SIZE], struct link_device *device)
{
    read_register(address, PCIE_REG_LINK_CONTROL_2, &device->control_2);
    read_register(address, PCIE_REG_LINK_CONTROL, &device->control);
    read_register(address, PCIE_REG_L1SS_CONTROL_1, &device->l1ss);
    read_register(address, PCIE_REG_LINK_CAPABILITIES, &device->capabilities);
}

void link_read(const struct egpu *egpu, struct link_state *state)
{
    read_register(egpu->gpu, PCIE_REG_LINK_STATUS, &state->status);
    read_device(egpu->port, &state->port);
    read_device(egpu->gpu, &state->gpu);
}

// v4's gen_name "$(max_gen DEV)": "unknown (0)" when the register can't be read
static void max_speed_text(char text[static PCIE_TEXT_SIZE], const struct link_device *device)
{
    const struct link_register *capabilities = &device->capabilities;
    pcie_speed_text(text, capabilities->status == PCIE_OK
                              ? pcie_field(capabilities->value,
                                           PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED)
                              : 0);
}

// "$dev: $(lnkctl2_line "$dev"); $(aspm_line "$dev"); $(l1ss_line "$dev")"
static void show_device(const char address[static PCI_ADDRESS_SIZE],
                        const struct link_device *device)
{
    char control_2[PCIE_TEXT_SIZE];
    char aspm[PCIE_TEXT_SIZE];
    char l1ss[PCIE_TEXT_SIZE];
    pcie_lnkctl2_words(control_2, device->control_2.status, device->control_2.value);
    pcie_aspm_words(aspm, device->control.status, device->control.value);
    pcie_l1ss_words(l1ss, device->l1ss.status, device->l1ss.value);
    output_info(TXT_LINK_DEVICE, address, control_2, aspm, l1ss);
}

void link_show(const struct egpu *egpu, const struct link_state *state)
{
    char link[PCIE_TEXT_SIZE];
    char gpu_max[PCIE_TEXT_SIZE];
    char port_max[PCIE_TEXT_SIZE];
    pcie_link_words(link, state->status.status, state->status.value);
    max_speed_text(gpu_max, &state->gpu);
    max_speed_text(port_max, &state->port);
    output_info(TXT_LINK_NOW, link, gpu_max, port_max);
    show_device(egpu->port, &state->port);
    show_device(egpu->gpu, &state->gpu);
}

bool link_alive(const struct egpu *egpu)
{
    uint32_t vendor = 0;
    uint32_t capabilities = 0;
    uint32_t status = 0;
    if (pcie_read(egpu->gpu, PCIE_REG_VENDOR_ID, &vendor) != PCIE_OK
        || vendor != EGPU_VENDOR_NVIDIA
        || pcie_read(egpu->port, PCIE_REG_LINK_CAPABILITIES, &capabilities) != PCIE_OK) {
        return false;
    }
    if ((capabilities & PCIE_LINK_CAPABILITIES_DLL_ACTIVE_REPORTING) == 0) {
        return true;   // the port can't tell, so the GPU's answer has to do
    }
    return pcie_read(egpu->port, PCIE_REG_LINK_STATUS, &status) == PCIE_OK
           && (status & PCIE_LINK_STATUS_DLL_LINK_ACTIVE) != 0;
}

static bool holds_lock(const struct link_device *device)
{
    return device->control_2.status == PCIE_OK
           && (device->control_2.value & PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE) != 0;
}

bool link_locked(const struct link_state *state)
{
    return holds_lock(&state->port) && holds_lock(&state->gpu);
}
