// run.c - the run command, in v4's order and with v4's lines. See run.h.
//
// The checks, then steps 1 to 3, the lock, as v4 has them, with three additions: the target is
// checked again before each step's writes and before the retrain (H1), Ctrl+C and termination
// signals are held during the lock (R3), and the journal is synced before the retrain (R4).
// Steps 4 and 5, which load the driver, come in step 13 of the development plan; until then a
// run stops after step 3. A dry run goes through all five steps and shows each write instead
// of making it.

#include "run.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "egpu.h"
#include "host.h"
#include "kmsg.h"
#include "link.h"
#include "output.h"
#include "pcie.h"
#include "pcie_regs.h"
#include "program.h"
#include "record.h"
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

// The file that keeps a device out of runtime suspend, what does it, and what v4's echo wrote
// there; and the file that tells the device's power state, and the one of a device at work
static constexpr char POWER_CONTROL[] = "power/control";
static constexpr char AWAKE[] = "on";
static constexpr char AWAKE_LINE[] = "on\n";
static constexpr char POWER_STATE[] = "power_state";
static constexpr char FULL_POWER[] = "D0";

// v4's wait_training(): Link Training polled every 0.1 s, 40 times at most, so about 4 s (R1).
// Then its sleeps after the retrain. All in milliseconds.
static constexpr unsigned TRAINING_POLLS = 40;
static constexpr long TRAINING_POLL_INTERVAL = 100;
static constexpr long AFTER_RETRAIN = 100;
static constexpr long AFTER_TRAINING = 300;

// R3: the signals held during the lock, Ctrl+C and those that ask a program to end, by the
// names a message gives them
static const struct {
    int number;
    const char *name;
} HELD_SIGNALS[] = {
    { SIGINT, "SIGINT" }, { SIGTERM, "SIGTERM" }, { SIGHUP, "SIGHUP" }, { SIGQUIT, "SIGQUIT" },
};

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
    bool force;
    unsigned gen;
    enum clocks clocks;
    struct egpu egpu;
    long long inode;   // of the GPU's sysfs folder at the checks, for H1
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
static void check_port(void)
{
    unsigned type = 0;
    if (!pcie_port_type(run.egpu.port, &type)) {
        output_fail(RESULT_PORT_UNREADABLE, TXT_RUN_PORT_UNREADABLE, run.egpu.port);
    }
    if (type != PCIE_PORT_TYPE_DOWNSTREAM && !run.force) {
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
    // For H1: a box that drops and comes back brings the GPU back in a new sysfs folder.
    if (!record_inode(run.egpu.gpu, &run.inode)) {
        egpu_fail(EGPU_NOT_FOUND, &run.egpu);
    }
    check_unbound();
    check_port();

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

// H1: right before the run writes, the target is still what the checks found. The GPU is in
// the same sysfs folder, so it hasn't gone away or come back since: the box drops and comes
// back while it starts, and then puts new devices at the same addresses, with their registers
// as they start out. The GPU answers with NVIDIA's vendor ID, it is still below the same port,
// and that port is still a switch downstream port, unless --force. A dry run reads the same.
static void check_target(void)
{
    long long inode = 0;
    if (!record_inode(run.egpu.gpu, &inode) || inode != run.inode) {
        output_fail(RESULT_GPU_CHANGED, TXT_RUN_GPU_GONE, run.egpu.gpu);
    }
    uint32_t vendor = 0;
    if (pcie_read(run.egpu.gpu, PCIE_REG_VENDOR_ID, &vendor) != PCIE_OK
        || vendor != EGPU_VENDOR_NVIDIA) {
        output_fail(RESULT_GPU_CHANGED, TXT_RUN_GPU_SILENT, run.egpu.gpu);
    }
    static struct egpu now;   // static: it's over 4 KB
    if (egpu_find(run.egpu.gpu, &now) != EGPU_FOUND || strcmp(now.port, run.egpu.port) != 0) {
        output_fail(RESULT_GPU_CHANGED, TXT_RUN_PORT_MOVED, run.egpu.port, run.egpu.gpu);
    }
    check_port();
}

// v4's show_state(): the link as it is now
static void show_state(void)
{
    struct link_state state;
    link_read(&run.egpu, &state);
    link_show(&run.egpu, &state);
}

// v4's "Before": the link before anything is written
static void show_before(void)
{
    output_step(0, STEPS,
                run.dry_run ? TXT_RUN_STEP_BEFORE TXT_DRY_RUN_STEP : TXT_RUN_STEP_BEFORE);
    show_state();
}

// ---- writes: made, or in a dry run shown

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

// Why a register wasn't written, in TXT_RUN_CANNOT_WRITE's words
[[nodiscard]] static const char *why_not_written(enum pcie_status status)
{
    switch (status) {
    case PCIE_OK:   // it was written: not reached
    case PCIE_UNREADABLE:
        return TXT_RUN_NOT_ANSWERING;
    case PCIE_ABSENT:
        return TXT_RUN_NO_REGISTER;
    case PCIE_WRITE_FAILED:
        return TXT_RUN_WRITE_REFUSED;
    }
    return TXT_RUN_NOT_ANSWERING;   // not reached: -Wswitch makes sure every status is above
}

// v4's wr DEVICE REG=VALUE:MASK: a write that changes only the bits in MASK (H2), at the
// register's width. It reads the register first, as setpci does; one that can't be read isn't
// written (H3), and a warning says why, as it does for a write that fails: false then. The
// writes themselves are silent, as v4's were. A dry run shows each one instead of making it,
// with what the register holds and what the write would leave there (H6).
[[nodiscard]] static bool write_register(const char address[static PCI_ADDRESS_SIZE],
                                         enum pcie_reg reg, uint32_t value, uint32_t mask)
{
    char write[PCIE_TEXT_SIZE];
    pcie_write_text(write, reg, value, mask);
    uint32_t old = 0;
    const enum pcie_status status = run.dry_run ? read_register(address, reg, &old)
                                                : pcie_write(address, reg, value, mask);
    if (status != PCIE_OK) {
        output_warn(TXT_RUN_CANNOT_WRITE, address, write, why_not_written(status));
        return false;
    }
    if (!run.dry_run) {
        return true;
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

// ---- step 1: keep the path awake

// One device's power/control: "on", so it stays out of runtime suspend. Only if it is there
// and egpuctl may write it, as v4's [[ -w ]]. A dry run shows the write instead.
static void keep_device_awake(const char address[static PCI_ADDRESS_SIZE])
{
    char path[SYSFS_PATH_SIZE];
    if (!sysfs_path(path, "%s/%s/%s", DEVICES, address, POWER_CONTROL)
        || faccessat(AT_FDCWD, path, W_OK, AT_EACCESS) != 0) {
        return;
    }
    if (!run.dry_run) {
        // v4: echo on > "$pc" 2>/dev/null || warn ...
        if (!sysfs_write(path, AWAKE_LINE)) {
            output_warn(TXT_RUN_AWAKE_FAILED, address);
        }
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

// v4: then each device on the path must be in D0, the state of a device at work; one that
// isn't gets a warning. A device without a power_state is passed over, as v4's [[ -r ]].
static void check_full_power(void)
{
    for (size_t i = 0; i < run.egpu.path_length; i++) {
        const char *address = run.egpu.path[i];
        char path[SYSFS_PATH_SIZE];
        char state[16];
        if (!sysfs_path(path, "%s/%s/%s", DEVICES, address, POWER_STATE)) {
            continue;
        }
        const enum sysfs_status status = sysfs_read(path, state, sizeof state);
        if (status == SYSFS_MISSING || (status == SYSFS_OK && strcmp(state, FULL_POWER) == 0)) {
            continue;
        }
        char shown[ARGS_SHOWN_SIZE];
        args_show(shown, status == SYSFS_OK ? state : TXT_RUN_UNREADABLE);
        output_warn(TXT_RUN_NOT_D0, address, shown);
    }
}

// v4's keep_awake(), step 1: every device on the path, then every function of the GPU, the
// GPU itself again among them, as in v4. Then each device on the path must be in D0; what it
// is in depends on these writes, so a dry run can't tell.
static void keep_awake(void)
{
    output_step(1, STEPS, run.dry_run ? TXT_RUN_STEP_AWAKE TXT_DRY_RUN_STEP : TXT_RUN_STEP_AWAKE);
    check_target();
    for (size_t i = 0; i < run.egpu.path_length; i++) {
        keep_device_awake(run.egpu.path[i]);
    }
    for (size_t i = 0; i < run.egpu.function_count; i++) {
        keep_device_awake(run.egpu.functions[i]);
    }
    if (!run.dry_run) {
        check_full_power();
    }
}

// ---- step 2: ASPM and L1 substates off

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

// v4's report_link(): one link once ASPM and L1 substates are off
static void report_link(const char port[static PCI_ADDRESS_SIZE],
                        const char device[static PCI_ADDRESS_SIZE])
{
    char port_aspm[PCIE_TEXT_SIZE];
    char device_aspm[PCIE_TEXT_SIZE];
    char l1ss[PCIE_TEXT_SIZE];
    pcie_aspm_line(port_aspm, port);
    pcie_aspm_line(device_aspm, device);
    pcie_l1ss_line(l1ss, device);
    output_info(TXT_RUN_LINK, port, device, port_aspm, device_aspm, l1ss);
}

// v4's each_link(): ACTION for every real link on the path, one below a root port or a switch
// downstream port, with that port and the device below it. Between a switch's upstream port and
// its downstream ports, the link is inside the switch.
static void each_link(void (*action)(const char port[static PCI_ADDRESS_SIZE],
                                     const char device[static PCI_ADDRESS_SIZE]))
{
    for (size_t i = 0; i + 1 < run.egpu.path_length; i++) {
        unsigned type = 0;
        if (pcie_port_type(run.egpu.path[i + 1], &type)
            && (type == PCIE_PORT_TYPE_ROOT_PORT || type == PCIE_PORT_TYPE_DOWNSTREAM)) {
            action(run.egpu.path[i + 1], run.egpu.path[i]);
        }
    }
}

// v4's step 2: ASPM and L1 substates off on every real link of the path, then each link as it
// is now. In a dry run the links are as before, so it shows only the writes.
static void aspm_off(void)
{
    output_step(2, STEPS, run.dry_run ? TXT_RUN_STEP_ASPM TXT_DRY_RUN_STEP : TXT_RUN_STEP_ASPM);
    check_target();
    each_link(aspm_off_link);
    if (!run.dry_run) {
        each_link(report_link);
    }
}

// ---- step 3: the lock

// v4's sleep: MILLISECONDS on the monotonic clock, which a change of the system time doesn't
// move. A signal that interrupts it doesn't cut it short.
static void pause_for(long milliseconds)
{
    struct timespec until = {};
    (void)clock_gettime(CLOCK_MONOTONIC, &until);
    until.tv_sec += milliseconds / 1000;
    until.tv_nsec += milliseconds % 1000 * 1000000;
    if (until.tv_nsec >= 1000000000) {
        until.tv_sec++;
        until.tv_nsec -= 1000000000;
    }
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &until, nullptr) == EINTR) {
    }
}

// v4's wait_training(): the port's Link Training bit, polled every 0.1 s until it is clear, 40
// times at most (R1). False if the link was still training, or its Link Status couldn't be
// read.
[[nodiscard]] static bool wait_training(void)
{
    for (unsigned i = 0; i < TRAINING_POLLS; i++) {
        uint32_t status = 0;
        if (pcie_read(run.egpu.port, PCIE_REG_LINK_STATUS, &status) != PCIE_OK) {
            return false;
        }
        if ((status & PCIE_LINK_STATUS_LINK_TRAINING) == 0) {
            return true;
        }
        pause_for(TRAINING_POLL_INTERVAL);
    }
    return false;
}

// R3: from the first Link Control 2 write until the lock is checked, Ctrl+C and the signals
// that ask a program to end are held, so none of them stops the run halfway through the lock.
// The signals blocked before, which release_signals() puts back:
static sigset_t mask_before_lock;

static void hold_signals(void)
{
    sigset_t held;
    (void)sigemptyset(&held);
    for (size_t i = 0; i < ARRAY_SIZE(HELD_SIGNALS); i++) {
        (void)sigaddset(&held, HELD_SIGNALS[i].number);
    }
    (void)sigprocmask(SIG_BLOCK, &held, &mask_before_lock);
}

// The lock is checked: a signal held since stops the run here, before anything loads the
// driver. One that egpuctl ignores, as under nohup, or that was blocked before the lock, would
// not have stopped it, so it doesn't now.
static void release_signals(void)
{
    sigset_t pending;
    (void)sigemptyset(&pending);
    (void)sigpending(&pending);
    for (size_t i = 0; i < ARRAY_SIZE(HELD_SIGNALS); i++) {
        const int number = HELD_SIGNALS[i].number;
        struct sigaction action = {};
        (void)sigaction(number, nullptr, &action);
        if (sigismember(&pending, number) == 1 && sigismember(&mask_before_lock, number) == 0
            && action.sa_handler != SIG_IGN) {
            output_fail(RESULT_INTERRUPTED, TXT_RUN_INTERRUPTED, HELD_SIGNALS[i].name);
        }
    }
    (void)sigprocmask(SIG_SETMASK, &mask_before_lock, nullptr);
}

// The lock's writes: Link Control 2 on the port, then on the GPU, target speed GEN with
// hardware autonomous speed changes off. A write that fails stops the run, as in v4.
static void write_lock(void)
{
    const uint32_t lock = PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE | run.gen;
    if (!write_register(run.egpu.port, PCIE_REG_LINK_CONTROL_2, lock, PCIE_LINK_CONTROL_2_LOCK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.port);
    }
    if (!write_register(run.egpu.gpu, PCIE_REG_LINK_CONTROL_2, lock, PCIE_LINK_CONTROL_2_LOCK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.gpu);
    }
}

// Retrain Link on the port, once the target is checked again (H1): the link trains anew, at
// the speed Link Control 2 now sets. A write that fails stops the run, as in v4.
static void retrain(void)
{
    check_target();
    if (!write_register(run.egpu.port, PCIE_REG_LINK_CONTROL, PCIE_LINK_CONTROL_RETRAIN_LINK,
                        PCIE_LINK_CONTROL_RETRAIN_LINK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_RETRAIN_FAILED, run.egpu.port);
    }
}

// v4's checks after the retrain: the GPU must answer (check_alive()), and the link must be at
// GEN or below, as the lock asks. Above GEN, the lock didn't take.
static void check_lock(const char speed[static PCIE_TEXT_SIZE])
{
    if (!link_alive(&run.egpu)) {
        output_fail(RESULT_GPU_LOST_AFTER_RETRAIN, TXT_RUN_GPU_LOST);
    }
    const unsigned current = pcie_current_speed(run.egpu.gpu);
    char now[PCIE_TEXT_SIZE];
    pcie_speed_text(now, current);
    if (current > run.gen) {
        output_fail(RESULT_LOCK_NOT_TAKEN, TXT_RUN_LOCK_NOT_TAKEN, now);
    }
    if (current < run.gen) {
        output_warn(TXT_RUN_BELOW_GEN, now, speed);
    }
}

// v4's step 3: Link Control 2 on the port, then on the GPU; once the link has finished
// training, Retrain Link on the port; then the GPU must answer, at GEN or below. Ctrl+C and
// termination signals are held meanwhile (R3), and the journal is synced before the retrain
// (R4), so a reset there still leaves a trace. A dry run shows the writes, and what the run
// would then check.
static void lock_link(void)
{
    char speed[PCIE_TEXT_SIZE];
    pcie_speed_text(speed, run.gen);
    output_step(3, STEPS, run.dry_run ? TXT_RUN_STEP_LOCK TXT_DRY_RUN_STEP : TXT_RUN_STEP_LOCK,
                speed);
    check_target();
    if (run.dry_run) {
        write_lock();
        retrain();
        output_info(TXT_RUN_WOULD_CHECK_LOCK, speed);
        return;
    }
    hold_signals();
    write_lock();
    if (!wait_training()) {
        output_warn(TXT_RUN_STILL_TRAINING);
    }
    output_sync();
    retrain();
    pause_for(AFTER_RETRAIN);
    if (!wait_training()) {
        output_warn(TXT_RUN_TRAINING_TIMEOUT);
    }
    pause_for(AFTER_TRAINING);
    check_lock(speed);
    show_state();
    release_signals();
}

// ---- steps 4 and 5, so far as a dry run shows them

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
    run.force = args->force;
    run.gen = args->gen;
    run.clocks = args->clocks;

    check(args);
    show_before();
    keep_awake();
    aspm_off();
    lock_link();
    if (!run.dry_run) {
        // Steps 4 and 5, which load the driver, come in step 13 of the development plan.
        output_fail(RESULT_NOT_WRITTEN_YET, TXT_NOT_WRITTEN_YET, args->info->name);
    }
    load_driver();
    set_clocks();
    pcie_close();

    output_closing(TXT_DRY_RUN_CLOSING);
    output_done(TXT_DRY_RUN_DONE);
}
