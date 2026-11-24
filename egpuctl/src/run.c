// run.c - the run command, in v4's order and with v4's lines. See run.h.
//
// v4's checks, then its five steps, with what egpuctl adds: the run lock before anything else
// (H7); the target checked again before each step's writes, before the retrain and before step
// 4's writes (H1); Ctrl+C and termination signals held from the lock's first write until the
// driver is checked (R3); the journal synced before the retrain too (R4); and the lock record of
// how the run ended. A dry run goes through all five steps and shows each write instead of
// making it.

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
#include "runlock.h"
#include "sysfs.h"
#include "texts.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

static constexpr unsigned STEPS = 5;

static constexpr char DEVICES[] = "/sys/bus/pci/devices";
static constexpr char MODULES_FOLDER[] = "/sys/module";
static constexpr char THUNDERBOLT_CLX[] = "/sys/module/thunderbolt/parameters/clx";

// What v4's grep looked for in the kernel log: the NVIDIA driver's first message
static constexpr char DRIVER_LOADING[] = "NVRM: loading NVIDIA";

// v4's udevadm settle: --timeout=10 before the checks, --timeout=30 once the driver is loaded.
// udevadm gives up at its own timeout; egpuctl's limits leave it time to start and to end (R1).
static const char *const SETTLE[] = { "settle", "--timeout=10", nullptr };
static constexpr unsigned SETTLE_LIMIT = 15;
static const char *const SETTLE_AFTER_LOAD[] = { "settle", "--timeout=30", nullptr };
static constexpr unsigned SETTLE_AFTER_LOAD_LIMIT = 35;

// The file that keeps a device out of runtime suspend, what does it, and what v4's echo wrote
// there; and the file that tells the device's power state, and the one of a device at work
static constexpr char POWER_CONTROL[] = "power/control";
static constexpr char AWAKE[] = "on";
static constexpr char AWAKE_LINE[] = "on\n";
static constexpr char POWER_STATE[] = "power_state";
static constexpr char FULL_POWER[] = "D0";

// v4's wait_training(): Link Training polled every 0.1 s, 40 times at most, so about 4 s (R1).
// Then its sleeps after the retrain, and its sleep 2 once udev has settled after the driver's
// load. All in milliseconds.
static constexpr unsigned TRAINING_POLLS = 40;
static constexpr long TRAINING_POLL_INTERVAL = 100;
static constexpr long AFTER_RETRAIN = 100;
static constexpr long AFTER_TRAINING = 300;
static constexpr long AFTER_SETTLE = 2000;

// R3: the signals held from the lock until the driver is checked, Ctrl+C and those that ask a
// program to end, by the names a message gives them
static const struct {
    int number;
    const char *name;
} HELD_SIGNALS[] = {
    { SIGINT, "SIGINT" }, { SIGTERM, "SIGTERM" }, { SIGHUP, "SIGHUP" }, { SIGQUIT, "SIGQUIT" },
};

// What step 4 passes to modprobe for each module, in v4's load order (NV_MODULES): the first
// with runtime D3 off. --ignore-install, as the block file makes every other load fail. The
// module's name comes second.
static const char *const MODULES[][4] = {
    { "--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00", nullptr },
    { "--ignore-install", "nvidia_modeset", nullptr },
    { "--ignore-install", "nvidia_drm", nullptr },
    { "--ignore-install", "nvidia_uvm", nullptr },
};

// modprobe loads a module within a second or two; the NVIDIA driver takes a few more, as it
// starts the GPU. One stuck in the driver is abandoned at the limit (R1).
static constexpr unsigned MODPROBE_LIMIT = 60;

// What step 5 passes to nvidia-smi: persistence mode on, whatever CLOCKS is; low's graphics
// clocks; and the queries for low's power limit and p0's clocks, each answered with a number on
// a line. p0 pins the graphics clocks from the lower of their maximum and P0_LOWEST_CLOCK, in
// MHz, up to their maximum.
static const char *const PERSISTENCE[] = { "-pm", "1", nullptr };
static const char *const LOW_CLOCKS[] = { "-lgc", "210,1000", nullptr };
static constexpr char MIN_POWER_QUERY[] = "--query-gpu=power.min_limit";
static constexpr char MAX_GRAPHICS_QUERY[] = "--query-gpu=clocks.max.graphics";
static constexpr char MAX_MEMORY_QUERY[] = "--query-gpu=clocks.max.memory";
static constexpr char QUERY_FORMAT[] = "--format=csv,noheader,nounits";
static constexpr unsigned P0_LOWEST_CLOCK = 2000;

// nvidia-smi's first call wakes the GPU's firmware, which takes a few seconds; a call that hangs
// in the driver is stopped at the limit (R1).
static constexpr unsigned SMI_LIMIT = 60;

// The largest number egpuctl takes from nvidia-smi, far above any clock in MHz or power in W
static constexpr unsigned NUMBER_MAX = 999999999;

// The record's text is a message, its result line's text.
static_assert(OUTPUT_MESSAGE_SIZE <= JSON_STRING_SIZE, "a message must fit the lock record");

// What the run was asked to do, the eGPU it found, and the lock it wrote
static struct {
    bool dry_run;
    bool force;
    unsigned gen;
    enum clocks clocks;
    struct egpu egpu;
    long long inode;          // of the GPU's sysfs folder at the checks, for H1
    bool locked;              // step 3 wrote Link Control 2 on the port and the GPU
    uint32_t port_lnkctl2;    // what it last wrote there, for the lock record
    uint32_t gpu_lnkctl2;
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

// v4's udevadm settle --timeout=N >/dev/null 2>&1 || true: lets udev finish what is under way.
// How it ends doesn't matter; without udevadm, nothing happens.
static void settle(const char *const args[], unsigned limit)
{
    if (program_installed(PROGRAM_UDEVADM)) {
        static struct program_result settled;   // static: it's over 8 KB
        (void)program_run(PROGRAM_UDEVADM, args, PROGRAM_DISCARD, limit, &settled);
    }
}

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

// ---- the lock record

// TEXT into a buffer of SIZE bytes; the record's buffers fit what goes into them.
static void copy(char *to, size_t size, const char *text)
{
    (void)snprintf(to, size, "%s", text);
}

// The lock record of this run, which ends with CODE and TEXT, as its result line gives them:
// output_fail()'s hook from step 1 on, and the run's last word when it succeeds. A record that
// can't be written is a warning; the run's own result stands.
static void record_run(enum result_code code, const char *text)
{
    static struct record record;   // static: it's over 2 KB
    record = (struct record){
        .has_gpu = true,
        .inode = run.inode,
        .gen = run.gen,
        .ok = code == RESULT_DONE,
        .has_lnkctl2 = run.locked,
        .port_lnkctl2 = run.port_lnkctl2,
        .gpu_lnkctl2 = run.gpu_lnkctl2,
    };
    struct timespec now = {};
    (void)clock_gettime(CLOCK_REALTIME, &now);
    record.time = now.tv_sec;
    (void)clock_gettime(CLOCK_BOOTTIME, &now);   // seconds since boot, suspend included
    record.uptime = now.tv_sec;
    copy(record.version, sizeof record.version, EGPUCTL_VERSION);
    copy(record.gpu, sizeof record.gpu, run.egpu.gpu);
    copy(record.port, sizeof record.port, run.egpu.port);
    copy(record.clocks, sizeof record.clocks, args_clocks_name(run.clocks));
    copy(record.code, sizeof record.code, result_name(code));
    copy(record.text, sizeof record.text, text);
    const int error = record_write(&record);
    if (error != 0) {
        output_warn(TXT_RECORD_WRITE_FAILED, RECORD_FILE, strerror(error));
    }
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

// v4's checks, in its order, after its preflight and udevadm settle: everything before the
// first write. A failure stops the run with nothing changed (H5), and leaves the lock record as
// it was.
static void check(const struct args *args)
{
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

// When the target is checked again (H1): before a write of steps 1 to 3, or before step 4's
// writes, once the driver is loaded
enum moment {
    BEFORE_LOAD,
    AFTER_LOAD,
};

// H1: right before the run writes, the target is still what the checks found. The GPU is in
// the same sysfs folder, so it hasn't gone away or come back since: the box drops and comes
// back while it starts, and then puts new devices at the same addresses, with their registers
// as they start out. The GPU answers with NVIDIA's vendor ID, it is still below the same port,
// and that port is still a switch downstream port, unless --force. A dry run reads the same.
// Before the load, a failure says the box is to settle first; after it, the lock is lost, so
// the failure says to reboot.
static void check_target(enum moment moment)
{
    const bool loaded = moment == AFTER_LOAD;
    long long inode = 0;
    if (!record_inode(run.egpu.gpu, &inode) || inode != run.inode) {
        if (loaded) {
            output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_RUN_GPU_GONE_LOADED, run.egpu.gpu);
        }
        output_fail(RESULT_GPU_CHANGED, TXT_RUN_GPU_GONE, run.egpu.gpu);
    }
    uint32_t vendor = 0;
    if (pcie_read(run.egpu.gpu, PCIE_REG_VENDOR_ID, &vendor) != PCIE_OK
        || vendor != EGPU_VENDOR_NVIDIA) {
        if (loaded) {
            output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_RUN_GPU_LOST_AFTER_LOAD);
        }
        output_fail(RESULT_GPU_CHANGED, TXT_RUN_GPU_SILENT, run.egpu.gpu);
    }
    static struct egpu now;   // static: it's over 4 KB
    const bool same_port =
        egpu_find(run.egpu.gpu, &now) == EGPU_FOUND && strcmp(now.port, run.egpu.port) == 0;
    if (!loaded) {
        if (!same_port) {
            output_fail(RESULT_GPU_CHANGED, TXT_RUN_PORT_MOVED, run.egpu.port, run.egpu.gpu);
        }
        check_port();
        return;
    }
    unsigned type = 0;
    if (!same_port || !pcie_port_type(run.egpu.port, &type)
        || (type != PCIE_PORT_TYPE_DOWNSTREAM && !run.force)) {
        output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_RUN_PORT_CHANGED_LOADED, run.egpu.port,
                    run.egpu.gpu);
    }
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
// with what the register holds and what the write would leave there (H6). WRITTEN gets what the
// write left, or in a dry run would leave.
[[nodiscard]] static bool write_register_value(const char address[static PCI_ADDRESS_SIZE],
                                               enum pcie_reg reg, uint32_t value, uint32_t mask,
                                               uint32_t *written)
{
    char write[PCIE_TEXT_SIZE];
    pcie_write_text(write, reg, value, mask);
    uint32_t old = 0;
    *written = 0;
    const enum pcie_status status = run.dry_run ? read_register(address, reg, &old)
                                                : pcie_write(address, reg, value, mask, written);
    if (status != PCIE_OK) {
        output_warn(TXT_RUN_CANNOT_WRITE, address, write, why_not_written(status));
        return false;
    }
    if (!run.dry_run) {
        return true;
    }
    const uint32_t result = pcie_masked(old, value, mask);
    *written = result;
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

// The same, for a write whose value the run doesn't keep
[[nodiscard]] static bool write_register(const char address[static PCI_ADDRESS_SIZE],
                                         enum pcie_reg reg, uint32_t value, uint32_t mask)
{
    uint32_t written = 0;
    return write_register_value(address, reg, value, mask, &written);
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

// v4's keep_awake(), in step 1 and again in step 4: every device on the path, then every
// function of the GPU, the GPU itself again among them, as in v4. Then each device on the path
// must be in D0; what it is in depends on these writes, so a dry run can't tell.
static void keep_path_awake(void)
{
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

// v4's step 1
static void keep_awake(void)
{
    output_step(1, STEPS, run.dry_run ? TXT_RUN_STEP_AWAKE TXT_DRY_RUN_STEP : TXT_RUN_STEP_AWAKE);
    check_target(BEFORE_LOAD);
    keep_path_awake();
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
    check_target(BEFORE_LOAD);
    each_link(aspm_off_link);
    if (!run.dry_run) {
        each_link(report_link);
    }
}

// ---- step 3: the lock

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

// R3: from the first Link Control 2 write until the driver is checked, Ctrl+C and the signals
// that ask a program to end are held, so none of them stops the run halfway through the lock or
// the driver's load. The signals blocked before, which release_signals() puts back:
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

// A signal held since the lock began stops the run here, before what comes next: the driver's
// load at the end of step 3, the clocks once the driver is LOADED and checked. One that egpuctl
// ignores, as under nohup, or that was blocked before the lock, would not have stopped it, so
// it doesn't now.
static void stop_if_held(bool loaded)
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
            if (loaded) {
                output_fail(RESULT_INTERRUPTED, TXT_RUN_INTERRUPTED_LOADED, HELD_SIGNALS[i].name);
            }
            output_fail(RESULT_INTERRUPTED, TXT_RUN_INTERRUPTED, HELD_SIGNALS[i].name);
        }
    }
}

// The driver is checked: the signals act as they did before the lock.
static void release_signals(void)
{
    (void)sigprocmask(SIG_SETMASK, &mask_before_lock, nullptr);
}

// What the lock writes to Link Control 2: target speed GEN, hardware autonomous speed changes
// off, under PCIE_LINK_CONTROL_2_LOCK
[[nodiscard]] static uint32_t lock_value(void)
{
    return PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE | run.gen;
}

// The lock's writes: Link Control 2 on the port, then on the GPU. A write that fails stops the
// run, as in v4. The lock record keeps what they wrote.
static void write_lock(void)
{
    if (!write_register_value(run.egpu.port, PCIE_REG_LINK_CONTROL_2, lock_value(),
                              PCIE_LINK_CONTROL_2_LOCK, &run.port_lnkctl2)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.port);
    }
    if (!write_register_value(run.egpu.gpu, PCIE_REG_LINK_CONTROL_2, lock_value(),
                              PCIE_LINK_CONTROL_2_LOCK, &run.gpu_lnkctl2)) {
        output_fail(RESULT_WRITE_FAILED, TXT_RUN_LNKCTL2_FAILED, run.egpu.gpu);
    }
    run.locked = true;
}

// Retrain Link on the port, once the target is checked again (H1): the link trains anew, at
// the speed Link Control 2 now sets. A write that fails stops the run, as in v4.
static void retrain(void)
{
    check_target(BEFORE_LOAD);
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
// termination signals are held from here on (R3), and one that came stops the run at the end of
// this step. The journal is synced before the retrain (R4), so a reset there still leaves a
// trace. A dry run shows the writes, and what the run would then check.
static void lock_link(void)
{
    char speed[PCIE_TEXT_SIZE];
    pcie_speed_text(speed, run.gen);
    output_step(3, STEPS, run.dry_run ? TXT_RUN_STEP_LOCK TXT_DRY_RUN_STEP : TXT_RUN_STEP_LOCK,
                speed);
    check_target(BEFORE_LOAD);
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
    stop_if_held(false);
}

// ---- step 4: the driver

// v4's load_mod(): modprobe --ignore-install NAME [PARAMETER], its stdout and stderr kept. The
// module is loaded when its folder is in /sys/module, as v4 judged it, and modprobe ended by
// itself, within its time limit (R1). Otherwise what modprobe printed, if anything, is a
// warning, as v4 gave it: all of it, in one.
[[nodiscard]] static bool load_module(const char *const args[])
{
    static struct program_result loaded;   // static: it's over 8 KB
    (void)program_run(PROGRAM_MODPROBE, args, PROGRAM_STDOUT_STDERR, MODPROBE_LIMIT, &loaded);
    char folder[SYSFS_PATH_SIZE];
    if ((loaded.end == PROGRAM_EXITED || loaded.end == PROGRAM_SIGNALED)
        && sysfs_path(folder, "%s/%s", MODULES_FOLDER, args[1])
        && sysfs_kind(folder, true) == SYSFS_DIRECTORY) {
        return true;
    }
    if (loaded.length > 0) {
        if (loaded.cut) {
            output_warn("%s" TXT_OUTPUT_CUT, loaded.output);
        } else {
            output_warn("%s", loaded.output);
        }
    }
    return false;
}

// v4: Link Control 2 of the port and of the GPU must still hold the lock; where the driver
// changed it, the lock is written again. A write that fails only warns, as in v4. The lock
// record keeps what it wrote.
static void restore_lock(void)
{
    const struct {
        const char *address;
        uint32_t *written;
    } locked[] = {
        { run.egpu.port, &run.port_lnkctl2 },
        { run.egpu.gpu, &run.gpu_lnkctl2 },
    };
    for (size_t i = 0; i < ARRAY_SIZE(locked); i++) {
        uint32_t value = 0;
        if (pcie_read(locked[i].address, PCIE_REG_LINK_CONTROL_2, &value) != PCIE_OK) {
            output_warn(TXT_RUN_LNKCTL2_UNREADABLE, locked[i].address);
            continue;
        }
        if ((value & PCIE_LINK_CONTROL_2_LOCK) != lock_value()) {
            output_warn(TXT_RUN_LNKCTL2_CHANGED, locked[i].address);
            uint32_t written = 0;
            if (write_register_value(locked[i].address, PCIE_REG_LINK_CONTROL_2, lock_value(),
                                     PCIE_LINK_CONTROL_2_LOCK, &written)) {
                *locked[i].written = written;
            }
        }
    }
}

// v4: where the driver turned ASPM on again, on the port or the GPU, ASPM and L1 substates go
// off again on every real link of the path, as in step 2
static void aspm_off_again(void)
{
    const char *const devices[] = { run.egpu.port, run.egpu.gpu };
    for (size_t i = 0; i < ARRAY_SIZE(devices); i++) {
        uint32_t control = 0;
        if (pcie_read(devices[i], PCIE_REG_LINK_CONTROL, &control) == PCIE_OK
            && (control & PCIE_LINK_CONTROL_ASPM_CONTROL) != 0) {
            output_warn(TXT_RUN_ASPM_BACK, devices[i]);
            each_link(aspm_off_link);
            return;
        }
    }
}

// v4's checks once the driver is loaded: the GPU must still answer, and a link above GEN is a
// warning; then the link as it is now
static void check_driver(void)
{
    if (!link_alive(&run.egpu)) {
        output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_RUN_GPU_LOST_AFTER_LOAD);
    }
    const unsigned current = pcie_current_speed(run.egpu.gpu);
    if (current > run.gen) {
        char now[PCIE_TEXT_SIZE];
        pcie_speed_text(now, current);
        output_warn(TXT_RUN_ABOVE_LOCK, now);
    }
    show_state();
}

// v4's step 4: the modules, in its order, the first with runtime D3 off; once udev has settled
// and 2 s more, the path kept awake again, the lock restored and ASPM turned off again where the
// driver changed them, and the GPU checked. The journal is synced first (R4), and the signals
// are still held (R3): one that came stops the run once the driver is checked. Before its
// writes, the target is checked again (H1). A dry run shows the programs it would run.
static void load_driver(void)
{
    if (run.dry_run) {
        output_step(4, STEPS, TXT_RUN_STEP_DRIVER TXT_DRY_RUN_STEP);
        for (size_t i = 0; i < ARRAY_SIZE(MODULES); i++) {
            would_run(PROGRAM_MODPROBE, MODULES[i]);
        }
        if (program_installed(PROGRAM_UDEVADM)) {
            would_run(PROGRAM_UDEVADM, SETTLE_AFTER_LOAD);
        }
        output_info(TXT_RUN_WOULD_CHECK_DRIVER);
        return;
    }
    output_step(4, STEPS, TXT_RUN_STEP_DRIVER);
    output_sync();
    if (!load_module(MODULES[0])) {
        output_fail(RESULT_DRIVER_LOAD_FAILED, TXT_RUN_LOAD_FAILED);
    }
    for (size_t i = 1; i < ARRAY_SIZE(MODULES); i++) {
        if (!load_module(MODULES[i])) {
            output_warn(TXT_RUN_MODULE_FAILED, MODULES[i][1]);
        }
    }
    settle(SETTLE_AFTER_LOAD, SETTLE_AFTER_LOAD_LIMIT);
    pause_for(AFTER_SETTLE);
    check_target(AFTER_LOAD);
    keep_path_awake();
    restore_lock();
    aspm_off_again();
    check_driver();
    stop_if_held(true);
    release_signals();
}

// ---- step 5: the clocks

// nvidia-smi with ARGS, its output discarded, as v4's nvidia-smi ... >/dev/null 2>&1. True if
// it exited with 0.
[[nodiscard]] static bool smi(const char *const args[])
{
    static struct program_result result;   // static: it's over 8 KB
    return program_run(PROGRAM_NVIDIA_SMI, args, PROGRAM_DISCARD, SMI_LIMIT, &result);
}

// TEXT as a number, as v4's regular expressions took them: ^[0-9]+$, or with FRACTION
// ^[0-9]+(\.[0-9]+)?$, rounded up to a whole number, as v4's awk rounded the power limit. In
// decimal, up to NUMBER_MAX (C2). False for anything else.
[[nodiscard]] static bool parse_number(const char *text, bool fraction, unsigned *value)
{
    const char *p = text;
    if (*p < '0' || *p > '9') {
        return false;
    }
    unsigned whole = 0;
    for (; *p >= '0' && *p <= '9'; p++) {
        const unsigned digit = (unsigned)(*p - '0');
        if (whole > (NUMBER_MAX - digit) / 10) {
            return false;
        }
        whole = whole * 10 + digit;
    }
    bool more = false;   // a fraction that isn't 0
    if (fraction && *p == '.') {
        p++;
        if (*p < '0' || *p > '9') {
            return false;
        }
        for (; *p >= '0' && *p <= '9'; p++) {
            more = more || *p != '0';
        }
    }
    if (*p != '\0') {
        return false;
    }
    *value = more ? whole + 1 : whole;
    return true;
}

// v4: $(nvidia-smi --query-gpu=... --format=csv,noheader,nounits 2>/dev/null | head -n1 |
// tr -d ' '), then its regular expression: the first line nvidia-smi printed on stdout, without
// its spaces, as a number (parse_number()). False if it isn't one, or nvidia-smi didn't end by
// itself, within its time limit.
[[nodiscard]] static bool query_number(const char *query, bool fraction, unsigned *value)
{
    static struct program_result result;   // static: it's over 8 KB
    (void)program_run(PROGRAM_NVIDIA_SMI, (const char *const[]){ query, QUERY_FORMAT, nullptr },
                      PROGRAM_STDOUT, SMI_LIMIT, &result);
    if (result.end != PROGRAM_EXITED && result.end != PROGRAM_SIGNALED) {
        return false;
    }
    char line[64];
    size_t length = 0;
    size_t i = 0;
    for (; i < result.length && result.output[i] != '\n'; i++) {
        if (result.output[i] == ' ') {
            continue;
        }
        if (length == sizeof line - 1) {
            return false;   // longer than any number egpuctl takes (C2)
        }
        line[length++] = result.output[i];
    }
    if (i == result.length && result.cut) {
        return false;   // the first line was cut (C2)
    }
    line[length] = '\0';
    return parse_number(line, fraction, value);
}

// v4's low: the graphics clocks limited to 210-1000 MHz, then the power limit set to its
// minimum, rounded up to whole watts
static void limit_clocks(void)
{
    if (smi(LOW_CLOCKS)) {
        output_info(TXT_RUN_LOW_CLOCKS);
    } else {
        output_warn(TXT_RUN_LOW_CLOCKS_FAILED);
    }
    unsigned watts = 0;
    if (!query_number(MIN_POWER_QUERY, true, &watts)) {
        output_warn(TXT_RUN_MIN_POWER_UNREADABLE);
        return;
    }
    char limit[16];
    (void)snprintf(limit, sizeof limit, "%u", watts);
    if (smi((const char *const[]){ "-pl", limit, nullptr })) {
        output_info(TXT_RUN_MIN_POWER, watts);
    } else {
        output_warn(TXT_RUN_MIN_POWER_FAILED);
    }
}

// v4's p0: the graphics clocks pinned from the lower of their maximum and P0_LOWEST_CLOCK up to
// their maximum, the memory clock at its maximum; both maximums read first
static void pin_clocks(void)
{
    unsigned graphics = 0;
    unsigned memory = 0;
    const bool have_graphics = query_number(MAX_GRAPHICS_QUERY, false, &graphics);
    const bool have_memory = query_number(MAX_MEMORY_QUERY, false, &memory);
    if (!have_graphics || !have_memory) {
        output_warn(TXT_RUN_MAX_CLOCKS_UNREADABLE);
        return;
    }
    const unsigned lowest = graphics < P0_LOWEST_CLOCK ? graphics : P0_LOWEST_CLOCK;
    char range[32];
    (void)snprintf(range, sizeof range, "%u,%u", lowest, graphics);
    if (smi((const char *const[]){ "-lgc", range, nullptr })) {
        output_info(TXT_RUN_P0_CLOCKS, lowest, graphics);
    } else {
        output_warn(TXT_RUN_P0_CLOCKS_FAILED);
    }
    (void)snprintf(range, sizeof range, "%u,%u", memory, memory);
    if (smi((const char *const[]){ "-lmc", range, nullptr })) {
        output_info(TXT_RUN_MEMORY_CLOCK, memory);
    } else {
        output_warn(TXT_RUN_MEMORY_CLOCK_FAILED);
    }
}

// What a dry run says of step 5. The values low and p0 set come from nvidia-smi once the driver
// is loaded, so it says them in words.
static void plan_clocks(void)
{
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

// v4's set_clocks(), step 5: persistence mode on, then the clocks CLOCKS asks for
static void set_clocks(void)
{
    output_step(5, STEPS, run.dry_run ? TXT_RUN_STEP_CLOCKS TXT_DRY_RUN_STEP : TXT_RUN_STEP_CLOCKS,
                args_clocks_name(run.clocks));
    if (!program_installed(PROGRAM_NVIDIA_SMI)) {
        output_warn(TXT_RUN_SMI_MISSING);
        return;
    }
    if (run.dry_run) {
        plan_clocks();
        return;
    }
    if (!smi(PERSISTENCE)) {
        output_warn(TXT_RUN_PERSISTENCE_FAILED);
    }
    switch (run.clocks) {
    case CLOCKS_NONE:
        output_info(TXT_RUN_DEFAULT_CLOCKS);
        break;
    case CLOCKS_LOW:
        limit_clocks();
        break;
    case CLOCKS_P0:
        pin_clocks();
        break;
    }
}

// ---- the end

// v4's end: "Setup finished", then the journal synced; here with the lock record between them.
// On a terminal, v4's closing text; with --json, the result line.
static void finish(void)
{
    const char *clocks = args_clocks_name(run.clocks);
    char done[OUTPUT_MESSAGE_SIZE];
    (void)snprintf(done, sizeof done, TXT_RUN_DONE, run.gen, clocks);
    output_info(TXT_RUN_DONE, run.gen, clocks);
    output_on_fail(nullptr);   // the run has succeeded
    record_run(RESULT_DONE, done);
    output_sync();
    pcie_close();
    // v4: [[ -t 1 ]], so its text shows only to a person
    if (isatty(STDOUT_FILENO) == 1) {
        char speed[PCIE_TEXT_SIZE];
        pcie_speed_text(speed, run.gen);
        output_closing(TXT_RUN_READY, speed);
    }
    output_done(TXT_RUN_DONE, run.gen, clocks);
}

void run_command(const struct args *args)
{
    run.dry_run = args->dry_run;
    run.force = args->force;
    run.gen = args->gen;
    run.clocks = args->clocks;

    host_preflight();
    if (!run.dry_run) {
        runlock_take();
    }
    // v4: udevadm settle --timeout=10, so that a box plugged in just now has finished appearing
    settle(SETTLE, SETTLE_LIMIT);
    check(args);
    show_before();
    // From step 1 on, the run changes the system, so however it ends goes into the lock record.
    if (!run.dry_run) {
        output_on_fail(record_run);
    }
    keep_awake();
    aspm_off();
    lock_link();
    load_driver();
    set_clocks();
    if (!run.dry_run) {
        finish();
        return;
    }
    output_info(TXT_RUN_WOULD_RECORD, RECORD_FILE);
    pcie_close();
    output_closing(TXT_DRY_RUN_CLOSING);
    output_done(TXT_DRY_RUN_DONE);
}
