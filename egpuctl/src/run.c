// run.c - the run command, in v4's order and with v4's lines. See run.h.
//
// The five steps are written as v4 has them, but only a dry run gets to them so far, so each
// write shows what it would do instead of doing it. The writes themselves come in step 12 of
// the development plan; libpci is still opened read-only.

#include "run.h"

#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "egpu.h"
#include "host.h"
#include "kmsg.h"
#include "link.h"
#include "output.h"
#include "pcie.h"
#include "pcie_regs.h"
#include "program.h"
#include "sysfs.h"
#include "texts.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

static constexpr unsigned STEPS = 5;

static constexpr char DEVICES[] = "/sys/bus/pci/devices";
static constexpr char THUNDERBOLT_CLX[] = "/sys/module/thunderbolt/parameters/clx";

// What v4's grep looked for in the kernel log: the NVIDIA driver's first message
static constexpr char DRIVER_LOADING[] = "NVRM: loading NVIDIA";

// v4's udevadm settle --timeout=10, which gives up after 10 s itself. egpuctl's own limit
// leaves it time to start and to end (R1).
static const char *const SETTLE[] = { "settle", "--timeout=10", nullptr };
static constexpr unsigned SETTLE_LIMIT = 15;

// The file that keeps a device out of runtime suspend, and what does it
static constexpr char POWER_CONTROL[] = "power/control";
static constexpr char AWAKE[] = "on";

// What step 4 passes to modprobe for each module, in v4's load order (NV_MODULES): the first
// with runtime D3 off. --ignore-install, as the block file makes every other load fail.
static const char *const MODULES[][4] = {
    { "--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00", nullptr },
    { "--ignore-install", "nvidia_modeset", nullptr },
    { "--ignore-install", "nvidia_drm", nullptr },
    { "--ignore-install", "nvidia_uvm", nullptr },
};

// What step 5 passes to nvidia-smi: persistence mode on, whatever CLOCKS is; low's graphics
// clocks. p0 pins the graphics clocks from the lower of their maximum and P0_LOWEST_CLOCK, in
// MHz, up to their maximum.
static const char *const PERSISTENCE[] = { "-pm", "1", nullptr };
static const char *const LOW_CLOCKS[] = { "-lgc", "210,1000", nullptr };
static constexpr unsigned P0_LOWEST_CLOCK = 2000;

// What the run was asked to do, and the eGPU it found
static struct {
    bool dry_run;
    unsigned gen;
    enum clocks clocks;
    struct egpu egpu;
} run;   // static: it's over 4 KB

// In a dry run, what it would have written so far to the port and the GPU. They are the two
// devices the run writes more than once: the port's Link Control in steps 2 and 3, the GPU's
// power/control twice in step 1, as part of the path and as one of the GPU's functions. So each
// write the dry run shows starts from what the run would find. Nothing else it shows is read
// again.
struct planned {
    bool awake;                       // power/control holds "on"
    bool set[PCIE_REG_COUNT];         // value[REG] is what REG would hold
    uint32_t value[PCIE_REG_COUNT];
};
static struct planned planned_port;
static struct planned planned_gpu;

[[nodiscard]] static struct planned *planned_for(const char address[static PCI_ADDRESS_SIZE])
{
    if (strcmp(address, run.egpu.port) == 0) {
        return &planned_port;
    }
    if (strcmp(address, run.egpu.gpu) == 0) {
        return &planned_gpu;
    }
    return nullptr;
}

// ---- the checks

// v4's explain_loaded(): the driver is loaded already, so the link can't be changed safely.
// The message says which block is missing, and when the driver loaded, from the kernel log.
[[noreturn]] static void fail_driver_loaded(void)
{
    char when[sizeof TXT_RUN_LOADED_AT + 24] = "";   // room for any number of seconds
    long long seconds = 0;
    if (kmsg_find(DRIVER_LOADING, &seconds)) {
        (void)snprintf(when, sizeof when, TXT_RUN_LOADED_AT, seconds);
    }
    if (!host_block_file_active()) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_RUN_LOADED_NO_BLOCK, when);
    }
    if (!host_boot_blacklist_active()) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_RUN_LOADED_NO_BLACKLIST, when);
    }
    output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_RUN_LOADED, when);
}

// v4: [[ -L $(dev_path "$GPU")/driver ]]: the GPU is bound to a driver, whichever. v4 named it
// by where the link leads, readlink -f and basename; "" if that can't be read, as in v4.
static void check_unbound(void)
{
    char link[SYSFS_PATH_SIZE];
    if (!sysfs_path(link, "%s/%s/driver", DEVICES, run.egpu.gpu)
        || sysfs_kind(link, false) != SYSFS_LINK) {
        return;
    }
    char name[256] = "";
    (void)sysfs_link_name(link, name, sizeof name);
    char shown[ARGS_SHOWN_SIZE];
    args_show(shown, name);
    output_fail(RESULT_GPU_BOUND, TXT_RUN_GPU_BOUND, shown);
}

// v4: the port above the GPU must be a switch downstream port, unless --force
static void check_port(bool force)
{
    unsigned type = 0;
    if (!pcie_port_type(run.egpu.port, &type)) {
        output_fail(RESULT_PORT_UNREADABLE, TXT_RUN_PORT_UNREADABLE, run.egpu.port);
    }
    if (type != PCIE_PORT_TYPE_DOWNSTREAM && !force) {
        char name[PCIE_TEXT_SIZE];
        pcie_type_text(name, type);
        output_fail(RESULT_NOT_SWITCH_PORT, TXT_RUN_NOT_SWITCH_PORT, run.egpu.port, name);
    }
}

// v4's checks, in its order: everything before the first write. A failure stops the run with
// nothing changed (H5).
static void check(const struct args *args)
{
    host_preflight();

    // v4: udevadm settle --timeout=10 >/dev/null 2>&1 || true, so that a box plugged in just
    // now has finished appearing. How it ends doesn't matter; without udevadm, nothing happens.
    if (program_installed(PROGRAM_UDEVADM)) {
        static struct program_result settled;   // static: it's over 8 KB
        (void)program_run(PROGRAM_UDEVADM, SETTLE, PROGRAM_DISCARD, SETTLE_LIMIT, &settled);
    }

    output_step(0, STEPS,
                run.dry_run ? TXT_RUN_STEP_CHECKS TXT_DRY_RUN_STEP : TXT_RUN_STEP_CHECKS);
    if (host_driver_loaded()) {
        fail_driver_loaded();
    }
    const enum egpu_result found = egpu_find(args->gpu, &run.egpu);
    if (found != EGPU_FOUND) {
        egpu_fail(found, &run.egpu);
    }
    check_unbound();
    check_port(args->force);

    // v4: [[ $clx == Y ]], from cat, which gives "" if the parameter can't be read
    bool clx = false;
    if (sysfs_read_yes_no(THUNDERBOLT_CLX, &clx) == SYSFS_OK && clx) {
        output_warn(TXT_RUN_CLX_ON);
    }
    if (!host_block_file_active()) {
        output_warn(TXT_RUN_NOT_BLOCKED);
    }

    char list[EGPU_LIST_SIZE];
    egpu_join(list, run.egpu.functions, run.egpu.function_count);
    output_info(TXT_RUN_GPU, run.egpu.gpu, list);
    egpu_join(list, run.egpu.path, run.egpu.path_length);
    output_info(TXT_EGPU_PATH, list);

    // v4: (( gen <= $(max_gen "$DSP") && gen <= $(max_gen "$GPU") )), both read first. A speed
    // that can't be read is 0, which no GEN is at or below.
    const unsigned port_max = pcie_max_speed(run.egpu.port);
    const unsigned gpu_max = pcie_max_speed(run.egpu.gpu);
    if (run.gen > port_max || run.gen > gpu_max) {
        output_fail(RESULT_GEN_TOO_HIGH, TXT_RUN_GEN_TOO_HIGH, run.gen);
    }
}

// v4's "Before": show_state(), the link as it is
static void show_before(void)
{
    output_step(0, STEPS,
                run.dry_run ? TXT_RUN_STEP_BEFORE TXT_DRY_RUN_STEP : TXT_RUN_STEP_BEFORE);
    struct link_state before;
    link_read(&run.egpu, &before);
    link_show(&run.egpu, &before);
}

// ---- writes and programs, as a dry run shows them

// REG of the device at ADDRESS, as the run would find it: in a dry run, after the writes it
// planned so far
[[nodiscard]] static enum pcie_status read_register(const char address[static PCI_ADDRESS_SIZE],
                                                    enum pcie_reg reg, uint32_t *value)
{
    const struct planned *planned = planned_for(address);
    if (planned != nullptr && planned->set[reg]) {
        *value = planned->value[reg];
        return PCIE_OK;
    }
    return pcie_read(address, reg, value);
}

// v4's wr DEVICE REG=VALUE:MASK: a write that changes only the bits in MASK (H2), at the
// register's width. It reads the register first, as setpci does; one that can't be read isn't
// written (H3), and a warning says why: false then. A dry run shows the write instead of making
// it, with what the register holds and what the write would leave there (H6).
[[nodiscard]] static bool write_register(const char address[static PCI_ADDRESS_SIZE],
                                         enum pcie_reg reg, uint32_t value, uint32_t mask)
{
    char write[PCIE_TEXT_SIZE];
    pcie_write_text(write, reg, value, mask);
    uint32_t old = 0;
    const enum pcie_status status = read_register(address, reg, &old);
    if (status != PCIE_OK) {
        output_warn(TXT_RUN_CANNOT_WRITE, address, write,
                    status == PCIE_ABSENT ? TXT_RUN_NO_REGISTER : TXT_RUN_NOT_ANSWERING);
        return false;
    }
    const uint32_t result = pcie_masked(old, value, mask);
    char now[PCIE_TEXT_SIZE];
    char then[PCIE_TEXT_SIZE];
    pcie_hex(now, reg, old);
    pcie_hex(then, reg, result);
    output_info(TXT_RUN_WOULD_WRITE, address, write, now, then,
                result == old ? TXT_RUN_NO_CHANGE : "");
    struct planned *planned = planned_for(address);
    if (planned != nullptr) {
        planned->set[reg] = true;
        planned->value[reg] = result;
    }
    return true;
}

// "Would run PROGRAM ARGS ...", with the arguments the run passes. They always fit; were they
// longer, the line would say it was cut (C2).
static void would_run(enum program program, const char *const args[])
{
    char command[PROGRAM_ARGS_SIZE];
    size_t used = 0;
    bool cut = false;
    for (size_t i = 0;; i++) {
        const char *part = i == 0 ? program_name(program) : args[i - 1];
        if (part == nullptr) {
            break;
        }
        const size_t length = strlen(part);
        const size_t space = i > 0 ? 1 : 0;
        if (used + space + length >= sizeof command) {
            cut = true;
            break;
        }
        if (space > 0) {
            command[used++] = ' ';
        }
        memcpy(&command[used], part, length);
        used += length;
    }
    command[used] = '\0';
    if (cut) {
        output_info(TXT_RUN_WOULD_RUN TXT_OUTPUT_CUT, command);
    } else {
        output_info(TXT_RUN_WOULD_RUN, command);
    }
}

// ---- the five steps, as a dry run shows them

// One device's power/control: "on", so it stays out of runtime suspend. Only if it is there
// and egpuctl may write it, as v4's [[ -w ]].
static void keep_device_awake(const char address[static PCI_ADDRESS_SIZE])
{
    char path[SYSFS_PATH_SIZE];
    if (!sysfs_path(path, "%s/%s/%s", DEVICES, address, POWER_CONTROL)
        || faccessat(AT_FDCWD, path, W_OK, AT_EACCESS) != 0) {
        return;
    }
    struct planned *planned = planned_for(address);
    char now[16];
    char shown[ARGS_SHOWN_SIZE];
    const char *old = TXT_RUN_UNREADABLE;
    if (planned != nullptr && planned->awake) {
        old = AWAKE;
    } else if (sysfs_read(path, now, sizeof now) == SYSFS_OK) {
        args_show(shown, now);
        old = shown;
    }
    char write[sizeof POWER_CONTROL + sizeof AWAKE];
    (void)snprintf(write, sizeof write, "%s=%s", POWER_CONTROL, AWAKE);
    output_info(TXT_RUN_WOULD_WRITE, address, write, old, AWAKE,
                strcmp(old, AWAKE) == 0 ? TXT_RUN_NO_CHANGE : "");
    if (planned != nullptr) {
        planned->awake = true;
    }
}

// v4's keep_awake(), step 1: every device on the path, then every function of the GPU, the
// GPU itself again among them, as in v4. The run then warns of each device on the path that
// isn't in D0; what it finds there depends on these writes, so a dry run can't tell.
static void keep_awake(void)
{
    output_step(1, STEPS, TXT_RUN_STEP_AWAKE TXT_DRY_RUN_STEP);
    for (size_t i = 0; i < run.egpu.path_length; i++) {
        keep_device_awake(run.egpu.path[i]);
    }
    for (size_t i = 0; i < run.egpu.function_count; i++) {
        keep_device_awake(run.egpu.functions[i]);
    }
}

// v4's aspm_off_link(): ASPM off on one link, on every function of the device below the port
// first, then on the port, the order the PCIe specification asks for; then the enable bits of
// L1 PM Substates in the same order, on those that have the capability. A write that fails here
// only warns, as in v4.
static void aspm_off_link(const char port[static PCI_ADDRESS_SIZE],
                          const char device[static PCI_ADDRESS_SIZE])
{
    char functions[EGPU_FUNCTIONS_MAX + 1][PCI_ADDRESS_SIZE];
    const size_t count = egpu_functions(device, functions);
    memcpy(functions[count], port, PCI_ADDRESS_SIZE);   // the port last
    for (size_t i = 0; i <= count; i++) {
        (void)write_register(functions[i], PCIE_REG_LINK_CONTROL, PCIE_ASPM_DISABLED,
                             PCIE_LINK_CONTROL_ASPM_CONTROL);
    }
    for (size_t i = 0; i <= count; i++) {
        uint32_t control = 0;
        // v4: if rd "$f" ECAP_L1PM+04.l >/dev/null; then wr ...
        if (read_register(functions[i], PCIE_REG_L1SS_CONTROL_1, &control) == PCIE_OK) {
            (void)write_register(functions[i], PCIE_REG_L1SS_CONTROL_1, 0,
                                 PCIE_L1_PM_SUBSTATES_ENABLES);
        }
    }
}

// v4's each_link aspm_off_link, step 2: every real link on the path, one below a root port or
// a switch downstream port. Between a switch's upstream port and its downstream ports, the link
// is inside the switch. The run then reports each link, as v4's report_link(); in a dry run
// they are as before.
static void aspm_off(void)
{
    output_step(2, STEPS, TXT_RUN_STEP_ASPM TXT_DRY_RUN_STEP);
    for (size_t i = 0; i + 1 < run.egpu.path_length; i++) {
        unsigned type = 0;
        if (pcie_port_type(run.egpu.path[i + 1], &type)
            && (type == PCIE_PORT_TYPE_ROOT_PORT || type == PCIE_PORT_TYPE_DOWNSTREAM)) {
            aspm_off_link(run.egpu.path[i + 1], run.egpu.path[i]);
        }
    }
}

// v4's step 3: Link Control 2 on the port, then on the GPU, target speed GEN with hardware
// autonomous speed changes off; then Retrain Link on the port. The run waits for the link to
// finish training before the retrain, and checks the GPU after it. A write that fails here
// stops the run, as in v4.
static void lock_link(void)
{
    char speed[PCIE_TEXT_SIZE];
    pcie_speed_text(speed, run.gen);
    output_step(3, STEPS, TXT_RUN_STEP_LOCK TXT_DRY_RUN_STEP, speed);
    const uint32_t lock = PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE | run.gen;
    if (!write_register(run.egpu.port, PCIE_REG_LINK_CONTROL_2, lock, PCIE_LINK_CONTROL_2_LOCK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.port);
    }
    if (!write_register(run.egpu.gpu, PCIE_REG_LINK_CONTROL_2, lock, PCIE_LINK_CONTROL_2_LOCK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.gpu);
    }
    if (!write_register(run.egpu.port, PCIE_REG_LINK_CONTROL, PCIE_LINK_CONTROL_RETRAIN_LINK,
                        PCIE_LINK_CONTROL_RETRAIN_LINK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_RETRAIN_FAILED, run.egpu.port);
    }
    output_info(TXT_RUN_WOULD_CHECK_LOCK, speed);
}

// v4's step 4: the modules, in its order. The run then keeps the path awake again, restores
// Link Control 2 and turns ASPM off again where the driver changed them, and checks the GPU.
static void load_driver(void)
{
    output_step(4, STEPS, TXT_RUN_STEP_DRIVER TXT_DRY_RUN_STEP);
    for (size_t i = 0; i < ARRAY_SIZE(MODULES); i++) {
        would_run(PROGRAM_MODPROBE, MODULES[i]);
    }
    output_info(TXT_RUN_WOULD_CHECK_DRIVER);
}

// v4's set_clocks(), step 5. What low and p0 set comes from nvidia-smi, once the driver is
// loaded, so a dry run says it in words.
static void set_clocks(void)
{
    output_step(5, STEPS, TXT_RUN_STEP_CLOCKS TXT_DRY_RUN_STEP, args_clocks_name(run.clocks));
    if (!program_installed(PROGRAM_NVIDIA_SMI)) {
        output_warn(TXT_RUN_SMI_MISSING);
        return;
    }
    would_run(PROGRAM_NVIDIA_SMI, PERSISTENCE);
    switch (run.clocks) {
    case CLOCKS_NONE:
        output_info(TXT_RUN_WOULD_KEEP_CLOCKS);
        break;
    case CLOCKS_LOW:
        would_run(PROGRAM_NVIDIA_SMI, LOW_CLOCKS);
        output_info(TXT_RUN_WOULD_MIN_POWER);
        break;
    case CLOCKS_P0:
        output_info(TXT_RUN_WOULD_PIN_CLOCKS, P0_LOWEST_CLOCK);
        break;
    }
}

void run_command(const struct args *args)
{
    run.dry_run = args->dry_run;
    run.gen = args->gen;
    run.clocks = args->clocks;

    check(args);
    show_before();
    if (!run.dry_run) {
        // The steps that change the system come in steps 12 and 13 of the development plan.
        output_fail(RESULT_NOT_WRITTEN_YET, TXT_NOT_WRITTEN_YET, args->info->name);
    }
    keep_awake();
    aspm_off();
    lock_link();
    load_driver();
    set_clocks();
    pcie_close();

    output_closing(TXT_DRY_RUN_CLOSING);
    output_done(TXT_DRY_RUN_DONE);
}
