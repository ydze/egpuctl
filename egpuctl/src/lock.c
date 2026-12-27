/**
 * @file lock.c
 * @brief Implementation of lock.h: link --lock, its checks and its five steps, and link --unlock,
 * which shares the lock's checks.
 *
 * @details Implements lock.h. link --lock runs its checks, then its five steps, with these around
 * them: the run lock taken before the checks (H7); the target checked again before the writes of
 * steps 1 to 4 and before the retrain (H1); Ctrl+C and termination signals held from the lock's
 * first write until the driver is checked (R3); the journal synced before the retrain, before
 * loading the driver and at the end (R4); and the lock record of how the run ended. Every register
 * write goes through one function, which writes only the bits under its mask (H2), never writes a
 * register it can't read (H3), and in a plan shows the write instead, starting from what the run's
 * earlier writes would have left (H6). link --unlock comes last, and uses the lock's checks, writes
 * and record. It runs for link --lock, link --unlock and their plans.
 *
 * @see lock.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "lock.h"

#include <errno.h>
#include <fcntl.h>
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
#include "signals.h"
#include "sysfs.h"
#include "texts.h"

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/** @brief How many steps link --lock has, as output_step() counts them. */
static constexpr unsigned STEPS = 5;

/**
 * @name Paths
 * The folders of the PCI devices and of the loaded modules in sysfs, and thunderbolt's CLx
 * parameter, which says whether USB4's low-power states are on.
 */
/** @{ */
static constexpr char DEVICES[] = "/sys/bus/pci/devices";
static constexpr char MODULES_FOLDER[] = "/sys/module";
static constexpr char THUNDERBOLT_CLX[] = "/sys/module/thunderbolt/parameters/clx";
/** @} */

/** @brief What the kernel log is searched for: the NVIDIA driver's first message. */
static constexpr char DRIVER_LOADING[] = "NVRM: loading NVIDIA";

/**
 * @name udevadm settle
 * Its arguments, --timeout=10 before the checks and --timeout=30 once the driver is loaded, and
 * egpuctl's time limit of each in seconds. udevadm gives up at its own timeout; egpuctl's limits
 * leave it time to start and to end (R1).
 */
/** @{ */
static const char *const SETTLE[] = { "settle", "--timeout=10", nullptr };
static constexpr unsigned SETTLE_LIMIT = 15;
static const char *const SETTLE_AFTER_LOAD[] = { "settle", "--timeout=30", nullptr };
static constexpr unsigned SETTLE_AFTER_LOAD_LIMIT = 35;
/** @} */

/**
 * @name A device's power files in sysfs
 * The file that can keep a device out of runtime suspend, the value that does so, and the line that
 * writes it; then the file that tells the device's power state, and the state of a device at work.
 */
/** @{ */
static constexpr char POWER_CONTROL[] = "power/control";
static constexpr char AWAKE[] = "on";
static constexpr char AWAKE_LINE[] = "on\n";
static constexpr char POWER_STATE[] = "power_state";
static constexpr char FULL_POWER[] = "D0";
/** @} */

/**
 * @name The waits (H4)
 * wait_training(): Link Training polled every 0.1 s, 40 times at most, so about 4 s (R1). Then
 * the waits after the retrain, and the wait once udev has settled after the driver's load. All
 * but the number of polls in milliseconds.
 */
/** @{ */
static constexpr unsigned TRAINING_POLLS = 40;
static constexpr long TRAINING_POLL_INTERVAL = 100;
static constexpr long AFTER_RETRAIN = 100;
static constexpr long AFTER_TRAINING = 300;
static constexpr long AFTER_SETTLE = 2000;
/** @} */

/**
 * @brief What step 4 passes to modprobe for each module, each after the modules it depends on.
 *
 * @details The first has runtime D3 off. --ignore-install, as the block file makes every other
 * load fail. The module's name comes second.
 */
static const char *const MODULES[][4] = {
    { "--ignore-install", "nvidia", "NVreg_DynamicPowerManagement=0x00", nullptr },
    { "--ignore-install", "nvidia_modeset", nullptr },
    { "--ignore-install", "nvidia_drm", nullptr },
    { "--ignore-install", "nvidia_uvm", nullptr },
};

/**
 * @brief Time limit of modprobe in seconds (R1).
 *
 * @details modprobe loads a module within a second or two; the NVIDIA driver takes a few more, as
 * it starts the GPU. One stuck in the driver is abandoned at the limit.
 */
static constexpr unsigned MODPROBE_LIMIT = 60;

/** @brief What step 5 passes to nvidia-smi: persistence mode on. */
static const char *const PERSISTENCE[] = { "-pm", "1", nullptr };

/**
 * @brief Time limit of nvidia-smi in seconds (R1).
 *
 * @details nvidia-smi's first call wakes the GPU's firmware, which takes a few seconds; a call
 * that hangs in the driver is stopped at the limit.
 */
static constexpr unsigned SMI_LIMIT = 60;

// The record's text is a message, its result line's text.
static_assert(OUTPUT_MESSAGE_SIZE <= JSON_STRING_SIZE, "a message must fit the lock record");

/**
 * @brief What the run was asked to do, the eGPU it found, and the lock it wrote; for link
 * --unlock, what it found and wrote.
 *
 * @details Static, as it is over 4 KB.
 */
static struct {
    /** Whether it is a plan: link --plan lock, or --plan unlock. */
    bool plan;
    /** Whether --force was given: the port above the GPU may be other than a switch's. */
    bool force;
    /** Whether it is link --unlock. */
    bool unlock;
    /** GEN; 0 for --unlock. */
    unsigned gen;
    /** The eGPU. */
    struct egpu egpu;
    /** The inode number of the GPU's sysfs folder at the checks, for H1. */
    long long inode;
    /** For --unlock, the port's Max Link Speed. */
    unsigned port_max;
    /** For --unlock, the GPU's Max Link Speed. */
    unsigned gpu_max;
    /** Whether step 3 wrote Link Control 2 on the port and the GPU, or --unlock on both. */
    bool locked;
    /** What it last wrote to the port's Link Control 2, for the lock record. */
    uint32_t port_lnkctl2;
    /** What it last wrote to the GPU's Link Control 2, for the lock record. */
    uint32_t gpu_lnkctl2;
} run;

/**
 * @brief In a plan, what the run would have written so far to one device.
 *
 * @details The port and the GPU are the two devices the run writes more than once: the port's
 * Link Control in steps 2 and 3, the GPU's power/control twice in step 1, as part of the path and
 * as one of the GPU's functions. So each write the plan shows starts from what the run would
 * find. The run writes nothing else twice, so nothing else is kept.
 */
struct planned {
    /** Whether power/control would hold "on". */
    bool awake;
    /** Whether value holds what each register would hold, by enum pcie_reg. */
    bool set[PCIE_REG_COUNT];
    /** What each register would hold, where set says so. */
    uint32_t value[PCIE_REG_COUNT];
};

/** @brief In a plan, what the port would hold. */
static struct planned planned_port;

/** @brief In a plan, what the GPU would hold. */
static struct planned planned_gpu;

/**
 * @brief Gives what the run would have written so far to the device at @p address, for a plan.
 *
 * @details It is needed because a plan keeps this for the port and the GPU alone, the two devices
 * the run writes more than once. It is used by every write a plan shows, and every read of a
 * register the run would have written.
 *
 * @param[in] address  The device's PCI address.
 *
 * @return planned_port or planned_gpu, or nullptr for any other device.
 */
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

/**
 * @brief Lets udev finish what is under way: udevadm settle, its output discarded.
 *
 * @details How it ends doesn't matter; without udevadm, nothing happens. It is needed so that a
 * box plugged in just now has finished appearing, and the driver's devices have appeared once it
 * is loaded. It is used before the checks of link --lock and after the driver's load.
 *
 * @param[in] args   SETTLE or SETTLE_AFTER_LOAD.
 * @param[in] limit  The time limit, in seconds.
 */
static void settle(const char *const args[], unsigned limit)
{
    if (program_installed(PROGRAM_UDEVADM)) {
        // Static, as it is 64 KB.
        static struct program_result settled;
        (void)program_run(PROGRAM_UDEVADM, args, PROGRAM_DISCARD, limit, &settled);
    }
}

/**
 * @brief Waits @p milliseconds.
 *
 * @details Waits on the monotonic clock, which a change of the system time doesn't move, and a
 * signal that interrupts it doesn't cut it short. It is needed for the waits around the retrain
 * and after the driver's load (H4). It is used in steps 3 and 4.
 *
 * @param[in] milliseconds  How long to wait.
 */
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

// ---- The lock record.

/**
 * @brief Copies @p text into a buffer of @p size bytes.
 *
 * @details The record's buffers fit what goes into them. It is used to fill the record.
 *
 * @param[out] to    Receives the text.
 * @param[in]  size  The size of @p to.
 * @param[in]  text  The text, NUL-terminated.
 */
static void copy(char *to, size_t size, const char *text)
{
    (void)snprintf(to, size, "%s", text);
}

/**
 * @brief Writes the lock record of this run, which ends with @p code and @p text.
 *
 * @details @p code and @p text are as the run's result line gives them. A record that can't be
 * written is a warning; the run's own result stands. It is needed so that status and the tray see
 * what the run did. It is output_fail()'s hook from step 1 on, and is called at the end of a run
 * that succeeds; link --unlock records only an unlock that succeeded.
 *
 * @param[in] code  The run's result.
 * @param[in] text  Its result line's text.
 */
static void record_run(enum result_code code, const char *text)
{
    // Static, as it is over 2 KB.
    static struct record record;
    record = (struct record){
        .has_gpu = true,
        .inode = run.inode,
        .unlock = run.unlock,
        .gen = run.gen,
        .ok = code == RESULT_DONE,
        .has_lnkctl2 = run.locked,
        .port_lnkctl2 = run.port_lnkctl2,
        .gpu_lnkctl2 = run.gpu_lnkctl2,
    };
    struct timespec now = {};
    (void)clock_gettime(CLOCK_REALTIME, &now);
    record.time = now.tv_sec;
    // Seconds since boot, suspend included.
    (void)clock_gettime(CLOCK_BOOTTIME, &now);
    record.uptime = now.tv_sec;
    copy(record.version, sizeof record.version, EGPUCTL_VERSION);
    copy(record.gpu, sizeof record.gpu, run.egpu.gpu);
    copy(record.port, sizeof record.port, run.egpu.port);
    copy(record.clocks, sizeof record.clocks, args_clocks_name(CLOCKS_NONE));
    copy(record.code, sizeof record.code, result_name(code));
    copy(record.text, sizeof record.text, text);
    const int error = record_write(&record);
    if (error != 0) {
        output_warn(TXT_RECORD_WRITE_FAILED, RECORD_FILE, strerror(error));
    }
}

// ---- The checks.

/**
 * @brief Stops the run, as the driver is loaded already, and explains why it loaded.
 *
 * @details The link can't be changed safely once the driver is loaded. The message says which
 * block is missing, and when the driver loaded, from the kernel log; with both blocks in place,
 * whether modprobe gets past the block for apps. It is needed so that the user learns why the
 * driver loaded before the lock. It is used first in the checks, when the driver is loaded.
 */
[[noreturn]] static void fail_driver_loaded(void)
{
    // Room for any number of seconds.
    char when[sizeof TXT_LOCK_LOADED_AT + 24] = "";
    long long seconds = 0;
    if (kmsg_find(DRIVER_LOADING, &seconds)) {
        (void)snprintf(when, sizeof when, TXT_LOCK_LOADED_AT, seconds);
    }
    if (!host_block_file_active()) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_LOCK_LOADED_NO_BLOCK, when);
    }
    if (!host_boot_blacklist_active()) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_LOCK_LOADED_NO_BLACKLIST, when);
    }
    if (host_check_block() == HOST_BLOCK_SKIPPED) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_LOCK_LOADED_SKIPPED, when);
    }
    output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_LOCK_LOADED, when);
}

/**
 * @brief Stops the run if the GPU is bound to any driver, which its driver link in sysfs shows.
 *
 * @details The driver is named by the last part of where the link leads; it is "" if that can't be
 * read, as the link alone says the GPU is bound. It is needed because a driver at work on the GPU
 * could change the link's speed. It is used in the checks of link --lock and link --unlock.
 *
 * @warning Stops the run if the GPU is bound.
 */
static void check_unbound(void)
{
    char link[SYSFS_PATH_SIZE];
    if (!sysfs_path(link, "%s/%s/driver", DEVICES, run.egpu.gpu) || sysfs_kind(link, false) != SYSFS_LINK) {
        return;
    }
    char name[256] = "";
    (void)sysfs_link_name(link, name, sizeof name);
    char shown[ARGS_SHOWN_SIZE];
    args_show(shown, name);
    // A driver at work on the GPU could change the link's speed once it is unlocked.
    if (run.unlock) {
        output_fail(RESULT_GPU_BOUND, TXT_UNLOCK_GPU_BOUND, shown);
    }
    output_fail(RESULT_GPU_BOUND, TXT_LOCK_GPU_BOUND, shown);
}

/**
 * @brief Stops the run unless the port above the GPU is a switch downstream port, or --force was
 * given.
 *
 * @details It is needed because the eGPU sits below its box's switch: a GPU below another kind of
 * port, such as a root port, is most likely not an eGPU. It is used in the checks, and again each
 * time the target is checked before loading the driver.
 *
 * @warning Stops the run if the port's type can't be read, or it isn't a switch downstream port
 * and --force wasn't given.
 */
static void check_port(void)
{
    unsigned type = 0;
    if (!pcie_port_type(run.egpu.port, &type)) {
        output_fail(RESULT_PORT_UNREADABLE, TXT_LOCK_PORT_UNREADABLE, run.egpu.port);
    }
    if (type != PCIE_PORT_TYPE_DOWNSTREAM && !run.force) {
        char name[PCIE_TEXT_SIZE];
        pcie_type_text(name, type);
        output_fail(RESULT_NOT_SWITCH_PORT, TXT_LOCK_NOT_SWITCH_PORT, run.egpu.port, name);
    }
}

/**
 * @brief The checks, after the preflight check and udevadm settle: everything before the first
 * write.
 *
 * @details Checks that the driver isn't loaded, finds the eGPU and keeps its sysfs inode for H1,
 * checks that the GPU is unbound and the port a switch's, warns where thunderbolt.clx is on or the
 * block file is missing or doesn't work, shows the eGPU and its path, and checks that both ends can
 * run at GEN. It is needed so that the run changes nothing unless all of these hold. It is used by
 * lock_command(), before the link is shown.
 *
 * @param[in] args  The command line: the GPU given with --gpu, if any.
 *
 * @warning A failure stops the run with nothing changed (H5), and leaves the lock record as it
 * was.
 */
static void check(const struct args *args)
{
    output_step(0, STEPS, run.plan ? TXT_LOCK_STEP_CHECKS TXT_PLAN_STEP : TXT_LOCK_STEP_CHECKS);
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

    // Only a Y warns: without the parameter, thunderbolt isn't loaded, so it can't use CLx.
    bool clx = false;
    if (sysfs_read_yes_no(THUNDERBOLT_CLX, &clx) == SYSFS_OK && clx) {
        output_warn(TXT_LOCK_CLX_ON);
    }
    if (!host_block_file_active()) {
        output_warn(TXT_LOCK_NOT_BLOCKED);
    } else {
        // Whether modprobe runs it. Its warnings say what is wrong; the driver isn't loaded yet,
        // so the run goes on, as after the warning above.
        (void)host_check_block();
    }

    char list[EGPU_LIST_SIZE];
    egpu_join(list, run.egpu.functions, run.egpu.function_count);
    output_info(TXT_LOCK_GPU, run.egpu.gpu, list);
    egpu_join(list, run.egpu.path, run.egpu.path_length);
    output_info(TXT_EGPU_PATH, list);

    // Both ends must run at GEN. A speed that can't be read is 0, which no GEN is at or below.
    const unsigned port_max = pcie_max_speed(run.egpu.port);
    const unsigned gpu_max = pcie_max_speed(run.egpu.gpu);
    if (run.gen > port_max || run.gen > gpu_max) {
        output_fail(RESULT_GEN_TOO_HIGH, TXT_LOCK_GEN_TOO_HIGH, run.gen);
    }
}

/** @brief When the target is checked again (H1). */
enum moment {
    /** Before a write of steps 1 to 3, or of link --unlock. */
    BEFORE_LOAD,
    /** Before step 4's writes, once the driver is loaded. */
    AFTER_LOAD,
};

/**
 * @brief Checks that the target is still what the checks found, right before the run writes (H1).
 *
 * @details The GPU must be in the same sysfs folder, so it hasn't gone away or come back since:
 * the box drops and comes back while it starts, and then puts new devices at the same addresses,
 * with their registers as they start out. The GPU must answer with NVIDIA's vendor ID, still be
 * below the same port, and that port still a switch downstream port, unless --force. A plan
 * reads the same. It is needed so that the run never writes to a device that took the target's
 * place. It is used before the writes of steps 1 to 4, before the retrain and before the unlock's
 * writes.
 *
 * @param[in] moment  Whether the driver is loaded yet.
 *
 * @warning Stops the run where the target changed: before the load, the failure says to run the
 * command again once the box has settled; after it, the lock is lost, so the failure says to
 * reboot.
 */
static void check_target(enum moment moment)
{
    const bool loaded = moment == AFTER_LOAD;
    long long inode = 0;
    if (!record_inode(run.egpu.gpu, &inode) || inode != run.inode) {
        if (loaded) {
            output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_LOCK_GPU_GONE_LOADED, run.egpu.gpu);
        }
        output_fail(RESULT_GPU_CHANGED, TXT_LOCK_GPU_GONE, run.egpu.gpu);
    }
    uint32_t vendor = 0;
    if (pcie_read(run.egpu.gpu, PCIE_REG_VENDOR_ID, &vendor) != PCIE_OK || vendor != EGPU_VENDOR_NVIDIA) {
        if (loaded) {
            output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_LOCK_GPU_LOST_AFTER_LOAD);
        }
        output_fail(RESULT_GPU_CHANGED, TXT_LOCK_GPU_SILENT, run.egpu.gpu);
    }
    // Static, as it is over 4 KB.
    static struct egpu now;
    const bool same_port = egpu_find(run.egpu.gpu, &now) == EGPU_FOUND && strcmp(now.port, run.egpu.port) == 0;
    if (!loaded) {
        if (!same_port) {
            output_fail(RESULT_GPU_CHANGED, TXT_LOCK_PORT_MOVED, run.egpu.port, run.egpu.gpu);
        }
        check_port();
        return;
    }
    unsigned type = 0;
    if (!same_port || !pcie_port_type(run.egpu.port, &type) || (type != PCIE_PORT_TYPE_DOWNSTREAM && !run.force)) {
        output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_LOCK_PORT_CHANGED_LOADED, run.egpu.port, run.egpu.gpu);
    }
}

/**
 * @brief Shows the link as it is now.
 *
 * @details It is used before the run's changes, at the end of steps 3 and 4, and before and after
 * link --unlock's writes.
 */
static void show_state(void)
{
    struct link_state state;
    link_read(&run.egpu, &state);
    link_show(&run.egpu, &state);
}

/**
 * @brief Shows the step "Before": the link before anything is written.
 *
 * @details It is used by lock_command(), after the checks.
 */
static void show_before(void)
{
    output_step(0, STEPS, run.plan ? TXT_LOCK_STEP_BEFORE TXT_PLAN_STEP : TXT_LOCK_STEP_BEFORE);
    show_state();
}

// ---- Writes: made, or in a plan shown.

/**
 * @brief Reads a register of the device at @p address as the run would find it.
 *
 * @details In a plan, a register the run would have written so far reads as the write would
 * have left it. It is needed so that each write a plan shows starts from what the run would
 * find (H6). It is used before every write, and where step 2 checks for L1 PM Substates.
 *
 * @param[in]  address  The device's PCI address.
 * @param[in]  reg      The register.
 * @param[out] value    Receives its value.
 *
 * @return How reading it ended, as pcie_read() gives it.
 */
[[nodiscard]] static enum pcie_status read_register(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t *value)
{
    const struct planned *planned = planned_for(address);
    if (planned != nullptr && planned->set[reg]) {
        *value = planned->value[reg];
        return PCIE_OK;
    }
    return pcie_read(address, reg, value);
}

/**
 * @brief Gives why a register wasn't written, in TXT_LOCK_CANNOT_WRITE's words.
 *
 * @details It is used for the warning of a write that wasn't made.
 *
 * @param[in] status  How the write, or in a plan the read, ended.
 *
 * @return The reason, a string that lives as long as the program.
 */
[[nodiscard]] static const char *why_not_written(enum pcie_status status)
{
    switch (status) {
    // PCIE_OK: it was written, so not reached.
    case PCIE_OK:
    case PCIE_UNREADABLE:
        return TXT_LOCK_NOT_ANSWERING;
    case PCIE_ABSENT:
        return TXT_LOCK_NO_REGISTER;
    case PCIE_WRITE_FAILED:
        return TXT_LOCK_WRITE_REFUSED;
    }
    // Not reached: -Wswitch makes sure every status is above.
    return TXT_LOCK_NOT_ANSWERING;
}

/**
 * @brief Writes a register, as setpci's `DEVICE REG=VALUE:MASK` would, and keeps what it left.
 *
 * @details A write changes only the bits in @p mask (H2), at the register's width. It reads the
 * register first, as setpci does; one that can't be read isn't written (H3), and a warning says
 * why, as it does for a write that fails. The writes themselves are silent: the steps show the
 * link once they are done. A plan shows each one instead of making it, with what the register
 * holds and what the write would leave there (H6). It is needed so that every write of link --lock
 * and link --unlock is made, or shown, the same way. It is used for each register write.
 *
 * @param[in]  address  The device's PCI address.
 * @param[in]  reg      The register.
 * @param[in]  value    The bits to write.
 * @param[in]  mask     The bits the write may change.
 * @param[out] written  Receives what the write left, or in a plan would leave.
 *
 * @retval true   The register was written, or in a plan would be.
 * @retval false  It wasn't: it can't be read, or the write failed.
 */
[[nodiscard]] static bool write_register_value(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask, uint32_t *written)
{
    char write[PCIE_TEXT_SIZE];
    pcie_write_text(write, reg, value, mask);
    uint32_t old = 0;
    *written = 0;
    const enum pcie_status status = run.plan ? read_register(address, reg, &old) : pcie_write(address, reg, value, mask, written);
    if (status != PCIE_OK) {
        output_warn(TXT_LOCK_CANNOT_WRITE, address, write, why_not_written(status));
        return false;
    }
    if (!run.plan) {
        return true;
    }
    const uint32_t result = pcie_masked(old, value, mask);
    *written = result;
    char now[PCIE_TEXT_SIZE];
    char then[PCIE_TEXT_SIZE];
    pcie_hex(now, reg, old);
    pcie_hex(then, reg, result);
    output_info(TXT_LOCK_WOULD_WRITE, address, write, now, then, result == old ? TXT_LOCK_NO_CHANGE : "");
    struct planned *planned = planned_for(address);
    if (planned != nullptr) {
        planned->set[reg] = true;
        planned->value[reg] = result;
    }
    return true;
}

/**
 * @brief Writes a register as write_register_value() does, for a write whose value the run
 * doesn't keep.
 *
 * @details It is used for the writes of ASPM, L1 PM Substates and Retrain Link.
 *
 * @param[in] address  The device's PCI address.
 * @param[in] reg      The register.
 * @param[in] value    The bits to write.
 * @param[in] mask     The bits the write may change.
 *
 * @retval true   The register was written, or in a plan would be.
 * @retval false  It wasn't.
 */
[[nodiscard]] static bool write_register(const char address[static PCI_ADDRESS_SIZE], enum pcie_reg reg, uint32_t value, uint32_t mask)
{
    uint32_t written = 0;
    return write_register_value(address, reg, value, mask, &written);
}

// ---- Step 1: keep the path awake.

/**
 * @brief Writes "on" to one device's power/control, so it stays out of runtime suspend.
 *
 * @details Only if the file is there and egpuctl may write it; otherwise the device is passed over
 * without a word. A write that fails is a warning, as the lock can still be made. A plan shows
 * the write instead, from what the file holds or what the run would have written there. It is
 * needed so that no device on the path is suspended while the link is locked. It is used for each
 * device on the path and each function of the GPU.
 *
 * @param[in] address  The device's PCI address.
 */
static void keep_device_awake(const char address[static PCI_ADDRESS_SIZE])
{
    char path[SYSFS_PATH_SIZE];
    if (!sysfs_path(path, "%s/%s/%s", DEVICES, address, POWER_CONTROL) || faccessat(AT_FDCWD, path, W_OK, AT_EACCESS) != 0) {
        return;
    }
    if (!run.plan) {
        // "on" and a line break, as echo writes it; the kernel takes it with or without one.
        if (!sysfs_write(path, AWAKE_LINE)) {
            output_warn(TXT_LOCK_AWAKE_FAILED, address);
        }
        return;
    }
    struct planned *planned = planned_for(address);
    char now[16];
    char shown[ARGS_SHOWN_SIZE];
    const char *old = TXT_LOCK_UNREADABLE;
    if (planned != nullptr && planned->awake) {
        old = AWAKE;
    } else if (sysfs_read(path, now, sizeof now) == SYSFS_OK) {
        args_show(shown, now);
        old = shown;
    }
    char write[sizeof POWER_CONTROL + sizeof AWAKE];
    (void)snprintf(write, sizeof write, "%s=%s", POWER_CONTROL, AWAKE);
    output_info(TXT_LOCK_WOULD_WRITE, address, write, old, AWAKE, strcmp(old, AWAKE) == 0 ? TXT_LOCK_NO_CHANGE : "");
    if (planned != nullptr) {
        planned->awake = true;
    }
}

/**
 * @brief Warns for each device on the path that isn't in D0, the state of a device at work.
 *
 * @details A device without a power_state, which older kernels don't have, is passed over. It is
 * needed so that the user sees a device the writes didn't wake. It is used once the path is kept
 * awake, outside a plan.
 */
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
        args_show(shown, status == SYSFS_OK ? state : TXT_LOCK_UNREADABLE);
        output_warn(TXT_LOCK_NOT_D0, address, shown);
    }
}

/**
 * @brief Keeps every device on the path awake, then every function of the GPU.
 *
 * @details The GPU is in both lists, so it comes twice; the second "on" changes nothing. Then it
 * warns of each device on the path that isn't in D0; a plan can't tell, as that depends on these
 * writes. It is used in step 1, and again in step 4 once the driver is loaded.
 */
static void keep_path_awake(void)
{
    for (size_t i = 0; i < run.egpu.path_length; i++) {
        keep_device_awake(run.egpu.path[i]);
    }
    for (size_t i = 0; i < run.egpu.function_count; i++) {
        keep_device_awake(run.egpu.functions[i]);
    }
    if (!run.plan) {
        check_full_power();
    }
}

/**
 * @brief Step 1: the path kept awake, once the target is checked again (H1).
 *
 * @details It is used by lock_command(), first of the steps.
 */
static void keep_awake(void)
{
    output_step(1, STEPS, run.plan ? TXT_LOCK_STEP_AWAKE TXT_PLAN_STEP : TXT_LOCK_STEP_AWAKE);
    check_target(BEFORE_LOAD);
    keep_path_awake();
}

// ---- Step 2: ASPM and L1 substates off.

/**
 * @brief Turns ASPM and L1 substates off on one link.
 *
 * @details ASPM goes off on every function of the device below the port first, then on the port,
 * the order the PCIe specification asks for; then the enable bits of L1 PM Substates in the same
 * order, on those that have the capability. A write that fails here only warns, as the lock can
 * still be made. It is needed so that the links stay out of their low-power states. It is given to
 * each_link() in step 2, and again in step 4 where the driver turned ASPM on.
 *
 * @param[in] port    The port above the link.
 * @param[in] device  The device below it.
 */
static void aspm_off_link(const char port[static PCI_ADDRESS_SIZE], const char device[static PCI_ADDRESS_SIZE])
{
    char functions[EGPU_FUNCTIONS_MAX + 1][PCI_ADDRESS_SIZE];
    const size_t count = egpu_functions(device, functions);
    // The port last.
    memcpy(functions[count], port, PCI_ADDRESS_SIZE);
    for (size_t i = 0; i <= count; i++) {
        (void)write_register(functions[i], PCIE_REG_LINK_CONTROL, PCIE_ASPM_DISABLED, PCIE_LINK_CONTROL_ASPM_CONTROL);
    }
    for (size_t i = 0; i <= count; i++) {
        uint32_t control = 0;
        // Only where it reads: a function without the capability has no L1 substates to turn off.
        if (read_register(functions[i], PCIE_REG_L1SS_CONTROL_1, &control) == PCIE_OK) {
            (void)write_register(functions[i], PCIE_REG_L1SS_CONTROL_1, 0, PCIE_L1_PM_SUBSTATES_ENABLES);
        }
    }
}

/**
 * @brief Shows one link once ASPM and L1 substates are off.
 *
 * @details It is given to each_link() at the end of step 2, outside a plan.
 *
 * @param[in] port    The port above the link.
 * @param[in] device  The device below it.
 */
static void report_link(const char port[static PCI_ADDRESS_SIZE], const char device[static PCI_ADDRESS_SIZE])
{
    char port_aspm[PCIE_TEXT_SIZE];
    char device_aspm[PCIE_TEXT_SIZE];
    char l1ss[PCIE_TEXT_SIZE];
    pcie_aspm_line(port_aspm, port);
    pcie_aspm_line(device_aspm, device);
    pcie_l1ss_line(l1ss, device);
    output_info(TXT_LOCK_LINK, port, device, port_aspm, device_aspm, l1ss);
}

/**
 * @brief Runs @p action for every real link on the path.
 *
 * @details A real link is one below a root port or a switch downstream port; @p action gets that
 * port and the device below it. Between a switch's upstream port and its downstream ports, the
 * link is inside the switch. It is used in step 2, and in step 4 where the driver turned ASPM on.
 *
 * @param[in] action  What to do with each link.
 */
static void each_link(void (*action)(const char port[static PCI_ADDRESS_SIZE], const char device[static PCI_ADDRESS_SIZE]))
{
    for (size_t i = 0; i + 1 < run.egpu.path_length; i++) {
        unsigned type = 0;
        if (pcie_port_type(run.egpu.path[i + 1], &type) && (type == PCIE_PORT_TYPE_ROOT_PORT || type == PCIE_PORT_TYPE_DOWNSTREAM)) {
            action(run.egpu.path[i + 1], run.egpu.path[i]);
        }
    }
}

/**
 * @brief Step 2: ASPM and L1 substates off on every real link of the path, then each link shown.
 *
 * @details In a plan the links are as before, so it shows only the writes. It is used by
 * lock_command(), after step 1.
 */
static void aspm_off(void)
{
    output_step(2, STEPS, run.plan ? TXT_LOCK_STEP_ASPM TXT_PLAN_STEP : TXT_LOCK_STEP_ASPM);
    check_target(BEFORE_LOAD);
    each_link(aspm_off_link);
    if (!run.plan) {
        each_link(report_link);
    }
}

// ---- Step 3: the lock.

/**
 * @brief Waits for the link to finish training.
 *
 * @details Polls the port's Link Training bit every 0.1 s until it is clear, 40 times at most
 * (R1). It is needed because a retrain is to start, and the lock to be checked, only once the link
 * has trained. It is used in step 3, before and after the retrain.
 *
 * @retval true   The link has finished training.
 * @retval false  It was still training, or its Link Status couldn't be read.
 */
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

/**
 * @brief Stops the run if a signal came while it was held (R3).
 *
 * @details From the first Link Control 2 write until the driver is checked, Ctrl+C and the
 * signals that ask a program to end are held (signals.h), so none of them stops the run halfway
 * through the lock or the driver's load. One that came stops the run here, before what comes next:
 * at the end of step 3, the driver's load; at the end of step 4, with the driver loaded and
 * checked, step 5. It is used at the end of steps 3 and 4.
 *
 * @param[in] loaded  Whether the driver is loaded: at the end of step 4.
 *
 * @warning Stops the run if a signal came.
 */
static void stop_if_held(bool loaded)
{
    const char *held = signals_held();
    if (held == nullptr) {
        return;
    }
    if (loaded) {
        output_fail(RESULT_INTERRUPTED, TXT_LOCK_INTERRUPTED_LOADED, held);
    }
    output_fail(RESULT_INTERRUPTED, TXT_LOCK_INTERRUPTED, held);
}

/**
 * @brief Gives what the lock writes to Link Control 2, under PCIE_LINK_CONTROL_2_LOCK.
 *
 * @details It is target speed GEN, with hardware autonomous speed changes off. It is used where
 * the lock is written, and where step 4 checks that it still holds.
 *
 * @return The value.
 */
[[nodiscard]] static uint32_t lock_value(void)
{
    return PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE | run.gen;
}

/**
 * @brief Writes the lock: Link Control 2 on the port, then on the GPU.
 *
 * @details The lock record keeps what they wrote. It is used in step 3.
 *
 * @warning A write that fails stops the run, so the driver doesn't load without the lock.
 */
static void write_lock(void)
{
    if (!write_register_value(run.egpu.port, PCIE_REG_LINK_CONTROL_2, lock_value(), PCIE_LINK_CONTROL_2_LOCK, &run.port_lnkctl2)) {
        output_fail(RESULT_WRITE_FAILED, TXT_LOCK_LNKCTL2_FAILED, run.egpu.port);
    }
    if (!write_register_value(run.egpu.gpu, PCIE_REG_LINK_CONTROL_2, lock_value(), PCIE_LINK_CONTROL_2_LOCK, &run.gpu_lnkctl2)) {
        output_fail(RESULT_WRITE_FAILED, TXT_LOCK_LNKCTL2_FAILED, run.egpu.gpu);
    }
    run.locked = true;
}

/**
 * @brief Sets Retrain Link on the port, once the target is checked again (H1).
 *
 * @details The link trains anew, at the speed Link Control 2 now sets. It is used in step 3,
 * after the lock is written.
 *
 * @warning A write that fails stops the run, so the driver doesn't load on a link that may not be
 * at the lock's speed.
 */
static void retrain(void)
{
    check_target(BEFORE_LOAD);
    if (!write_register(run.egpu.port, PCIE_REG_LINK_CONTROL, PCIE_LINK_CONTROL_RETRAIN_LINK, PCIE_LINK_CONTROL_RETRAIN_LINK)) {
        output_fail(RESULT_WRITE_FAILED, TXT_LOCK_RETRAIN_FAILED, run.egpu.port);
    }
}

/**
 * @brief The checks after the retrain: the GPU must answer, and the link must be at GEN or below,
 * as the lock asks.
 *
 * @details A link below GEN is a warning. It is used at the end of step 3.
 *
 * @param[in] speed  GEN in words, as pcie_speed_text() gives it, such as "16GT/s (Gen4)".
 *
 * @warning Stops the run if the GPU doesn't answer, or the link is above GEN: the lock didn't
 * take.
 */
static void check_lock(const char speed[static PCIE_TEXT_SIZE])
{
    if (!link_alive(&run.egpu)) {
        output_fail(RESULT_GPU_LOST_AFTER_RETRAIN, TXT_LOCK_GPU_LOST);
    }
    const unsigned current = pcie_current_speed(run.egpu.gpu);
    char now[PCIE_TEXT_SIZE];
    pcie_speed_text(now, current);
    if (current > run.gen) {
        output_fail(RESULT_LOCK_NOT_TAKEN, TXT_LOCK_NOT_TAKEN, now);
    }
    if (current < run.gen) {
        output_warn(TXT_LOCK_BELOW_GEN, now, speed);
    }
}

/**
 * @brief Step 3: the lock written, the link retrained, and the GPU checked.
 *
 * @details Link Control 2 on the port, then on the GPU; once the link has finished training,
 * Retrain Link on the port; then the GPU must answer, at GEN or below. Ctrl+C and termination
 * signals are held from here on (R3), and one that came stops the run at the end of this step. The
 * journal is synced before the retrain (R4), so a reset there still leaves a trace. A plan
 * shows the writes, and what the run would then check. It is used by lock_command(), after step 2.
 */
static void lock_link(void)
{
    char speed[PCIE_TEXT_SIZE];
    pcie_speed_text(speed, run.gen);
    output_step(3, STEPS, run.plan ? TXT_LOCK_STEP_LOCK TXT_PLAN_STEP : TXT_LOCK_STEP_LOCK, speed);
    check_target(BEFORE_LOAD);
    if (run.plan) {
        write_lock();
        retrain();
        output_info(TXT_LOCK_WOULD_CHECK_LOCK, speed);
        return;
    }
    signals_hold();
    write_lock();
    if (!wait_training()) {
        output_warn(TXT_LOCK_STILL_TRAINING);
    }
    output_sync();
    retrain();
    pause_for(AFTER_RETRAIN);
    if (!wait_training()) {
        output_warn(TXT_LOCK_TRAINING_TIMEOUT);
    }
    pause_for(AFTER_TRAINING);
    check_lock(speed);
    show_state();
    stop_if_held(false);
}

// ---- Step 4: the driver.

/**
 * @brief Loads one module: `modprobe --ignore-install NAME [PARAMETER]`.
 *
 * @details modprobe's stdout and stderr are kept. The module is loaded when its folder is in
 * /sys/module, which the kernel makes for a module it has loaded, and modprobe ended by itself,
 * within its time limit (R1). Otherwise all that modprobe printed, if anything, goes into one
 * warning, as modprobe printed it. It is used in step 4, for each module.
 *
 * @param[in] args  modprobe's arguments, one row of MODULES.
 *
 * @retval true   The module is loaded.
 * @retval false  It isn't, or modprobe ran past its limit.
 */
[[nodiscard]] static bool load_module(const char *const args[])
{
    // Static, as it is 64 KB.
    static struct program_result loaded;
    (void)program_run(PROGRAM_MODPROBE, args, PROGRAM_STDOUT_STDERR, MODPROBE_LIMIT, &loaded);
    char folder[SYSFS_PATH_SIZE];
    if ((loaded.end == PROGRAM_EXITED || loaded.end == PROGRAM_SIGNALED) && sysfs_path(folder, "%s/%s", MODULES_FOLDER, args[1]) && sysfs_kind(folder, true) == SYSFS_DIRECTORY) {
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

/**
 * @brief Writes the lock again where the driver changed it.
 *
 * @details Link Control 2 of the port and of the GPU must still hold the lock; where the driver
 * changed it, the lock is written again. A write that fails only warns: the driver is loaded
 * already, so stopping would take nothing back. The lock record keeps what it wrote. It is used in
 * step 4, once the driver is loaded.
 */
static void restore_lock(void)
{
    const struct {
        const char *address;
        uint32_t *written;
    } locked[] = {
        {
            .address = run.egpu.port,
            .written = &run.port_lnkctl2,
        },
        {
            .address = run.egpu.gpu,
            .written = &run.gpu_lnkctl2,
        },
    };
    for (size_t i = 0; i < ARRAY_SIZE(locked); i++) {
        uint32_t value = 0;
        if (pcie_read(locked[i].address, PCIE_REG_LINK_CONTROL_2, &value) != PCIE_OK) {
            output_warn(TXT_LOCK_LNKCTL2_UNREADABLE, locked[i].address);
            continue;
        }
        if ((value & PCIE_LINK_CONTROL_2_LOCK) != lock_value()) {
            output_warn(TXT_LOCK_LNKCTL2_CHANGED, locked[i].address);
            uint32_t written = 0;
            if (write_register_value(locked[i].address, PCIE_REG_LINK_CONTROL_2, lock_value(), PCIE_LINK_CONTROL_2_LOCK, &written)) {
                *locked[i].written = written;
            }
        }
    }
}

/**
 * @brief Turns ASPM and L1 substates off again where the driver turned ASPM on.
 *
 * @details Where ASPM is on again on the port or the GPU, ASPM and L1 substates go off again on
 * every real link of the path, as in step 2. It is used in step 4, once the driver is loaded.
 */
static void aspm_off_again(void)
{
    const char *const devices[] = { run.egpu.port, run.egpu.gpu };
    for (size_t i = 0; i < ARRAY_SIZE(devices); i++) {
        uint32_t control = 0;
        if (pcie_read(devices[i], PCIE_REG_LINK_CONTROL, &control) == PCIE_OK && (control & PCIE_LINK_CONTROL_ASPM_CONTROL) != 0) {
            output_warn(TXT_LOCK_ASPM_BACK, devices[i]);
            each_link(aspm_off_link);
            return;
        }
    }
}

/**
 * @brief The checks once the driver is loaded: the GPU must still answer, and a link above GEN is a
 * warning; then the link is shown.
 *
 * @details It is used at the end of step 4.
 *
 * @warning Stops the run if the GPU doesn't answer.
 */
static void check_driver(void)
{
    if (!link_alive(&run.egpu)) {
        output_fail(RESULT_GPU_LOST_AFTER_LOAD, TXT_LOCK_GPU_LOST_AFTER_LOAD);
    }
    const unsigned current = pcie_current_speed(run.egpu.gpu);
    if (current > run.gen) {
        char now[PCIE_TEXT_SIZE];
        pcie_speed_text(now, current);
        output_warn(TXT_LOCK_ABOVE_LOCK, now);
    }
    show_state();
}

/**
 * @brief Step 4: the driver loaded, and what it undid put back.
 *
 * @details Loads the modules, in MODULES's order, the first with runtime D3 off; 2 s after udev has
 * settled, keeps the path awake again, restores the lock and turns ASPM off again where the driver
 * changed them, and checks the GPU. The journal is synced first (R4), and the signals are still
 * held (R3): one that came stops the run once the driver is checked; after that, they act as they
 * did before the lock. Before its writes, the target is checked again (H1). A plan shows the
 * programs it would run. It is used by lock_command(), after step 3.
 *
 * @warning Stops the run if the nvidia module doesn't load.
 */
static void load_driver(void)
{
    if (run.plan) {
        output_step(4, STEPS, TXT_LOCK_STEP_DRIVER TXT_PLAN_STEP);
        for (size_t i = 0; i < ARRAY_SIZE(MODULES); i++) {
            program_would_run(PROGRAM_MODPROBE, MODULES[i]);
        }
        if (program_installed(PROGRAM_UDEVADM)) {
            program_would_run(PROGRAM_UDEVADM, SETTLE_AFTER_LOAD);
        }
        output_info(TXT_LOCK_WOULD_CHECK_DRIVER);
        return;
    }
    output_step(4, STEPS, TXT_LOCK_STEP_DRIVER);
    output_sync();
    if (!load_module(MODULES[0])) {
        output_fail(RESULT_DRIVER_LOAD_FAILED, TXT_LOCK_LOAD_FAILED);
    }
    for (size_t i = 1; i < ARRAY_SIZE(MODULES); i++) {
        if (!load_module(MODULES[i])) {
            output_warn(TXT_LOCK_MODULE_FAILED, MODULES[i][1]);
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
    // The driver is checked: the signals act as they did before the lock.
    signals_release();
}

// ---- Step 5: the clocks.

/**
 * @brief Step 5: persistence mode on, the clocks and the power left at the driver's defaults.
 *
 * @details The command clock sets the clocks, once the link is locked. Without nvidia-smi, or where
 * nvidia-smi fails, this step only warns. A plan shows the program it would run. It is used by
 * lock_command(), after step 4.
 */
static void set_clocks(void)
{
    output_step(5, STEPS, run.plan ? TXT_LOCK_STEP_CLOCKS TXT_PLAN_STEP : TXT_LOCK_STEP_CLOCKS, args_clocks_name(CLOCKS_NONE));
    if (!program_installed(PROGRAM_NVIDIA_SMI)) {
        output_warn(TXT_LOCK_SMI_MISSING);
        return;
    }
    if (run.plan) {
        program_would_run(PROGRAM_NVIDIA_SMI, PERSISTENCE);
        output_info(TXT_LOCK_WOULD_KEEP_CLOCKS);
        return;
    }
    // Its output discarded, as the warning says what matters. Static, as it is 64 KB.
    static struct program_result result;
    if (!program_run(PROGRAM_NVIDIA_SMI, PERSISTENCE, PROGRAM_DISCARD, SMI_LIMIT, &result)) {
        output_warn(TXT_LOCK_PERSISTENCE_FAILED);
    }
    output_info(TXT_LOCK_DEFAULT_CLOCKS);
}

// ---- The end.

/**
 * @brief Ends the run: "Setup finished", then the journal synced, with the lock record between
 * them.
 *
 * @details On a terminal, the closing text follows; with --json, the result line. It is used
 * last in lock_command(), once every step succeeded.
 */
static void finish(void)
{
    const char *clocks = args_clocks_name(CLOCKS_NONE);
    char done[OUTPUT_MESSAGE_SIZE];
    (void)snprintf(done, sizeof done, TXT_LOCK_DONE, run.gen, clocks);
    output_info(TXT_LOCK_DONE, run.gen, clocks);
    // The run has succeeded.
    output_on_fail(nullptr);
    record_run(RESULT_DONE, done);
    output_sync();
    pcie_close();
    // Only on a terminal: the text is for a person, not for the tray or a log.
    if (isatty(STDOUT_FILENO) == 1) {
        char speed[PCIE_TEXT_SIZE];
        pcie_speed_text(speed, run.gen);
        output_closing(TXT_LOCK_READY, speed);
    }
    output_done(TXT_LOCK_DONE, run.gen, clocks);
}

void lock_command(const struct args *args)
{
    run.plan = args->plan;
    run.force = args->force;
    run.gen = args->gen;

    host_preflight();
    if (!run.plan) {
        runlock_take();
    }
    // So that a box plugged in just now has finished appearing.
    settle(SETTLE, SETTLE_LIMIT);
    check(args);
    show_before();
    // From step 1 on, the run changes the system, so however it ends goes into the lock record.
    if (!run.plan) {
        output_on_fail(record_run);
    }
    keep_awake();
    aspm_off();
    lock_link();
    load_driver();
    set_clocks();
    if (!run.plan) {
        finish();
        return;
    }
    output_info(TXT_LOCK_WOULD_RECORD, RECORD_FILE);
    pcie_close();
    output_closing(TXT_PLAN_CLOSING);
    output_done(TXT_PLAN_DONE);
}

// ---- link --unlock.

/**
 * @brief The checks of link --unlock: everything before the first write.
 *
 * @details The driver must not be loaded: at work on the GPU, it could change the speed of an
 * unlocked link, which resets the computer, so only a reboot takes the lock away then. Next it
 * finds the eGPU as the lock does, with the lock's checks of the GPU and the port. The Max Link
 * Speed of both is read here, so one that can't be read stops it before the first write. It is used
 * by unlock_command(), after the run lock is taken.
 *
 * @param[in] args  The command line: the GPU given with --gpu, if any.
 *
 * @warning A failure stops it with nothing changed, and leaves the lock record as it was.
 */
static void check_unlock(const struct args *args)
{
    output_step(0, 0, run.plan ? TXT_LOCK_STEP_CHECKS TXT_PLAN_STEP : TXT_LOCK_STEP_CHECKS);
    if (host_driver_loaded()) {
        output_fail(RESULT_DRIVER_ALREADY_LOADED, TXT_UNLOCK_DRIVER_LOADED);
    }
    const enum egpu_result found = egpu_find(args->gpu, &run.egpu);
    if (found != EGPU_FOUND) {
        egpu_fail(found, &run.egpu);
    }
    // For H1, as in the lock.
    if (!record_inode(run.egpu.gpu, &run.inode)) {
        egpu_fail(EGPU_NOT_FOUND, &run.egpu);
    }
    check_unbound();
    check_port();

    char list[EGPU_LIST_SIZE];
    egpu_join(list, run.egpu.functions, run.egpu.function_count);
    output_info(TXT_LOCK_GPU, run.egpu.gpu, list);
    egpu_join(list, run.egpu.path, run.egpu.path_length);
    output_info(TXT_EGPU_PATH, list);

    run.port_max = pcie_max_speed(run.egpu.port);
    if (run.port_max == 0) {
        output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_NO_MAX, run.egpu.port);
    }
    run.gpu_max = pcie_max_speed(run.egpu.gpu);
    if (run.gpu_max == 0) {
        output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_NO_MAX, run.egpu.gpu);
    }
}

/**
 * @brief Undoes the port's unlock, as the GPU's Link Control 2 couldn't be written once the
 * port's was, then fails.
 *
 * @details Both ends or neither: the port gets back what it held before, under the lock's mask,
 * and the failure says whether it got there. A plan that finds the GPU's register unreadable
 * stops as the lock's does. It is used by unlock_link() where the GPU's write fails.
 *
 * @param[in] port_before  What the port's Link Control 2 held before the unlock.
 */
[[noreturn]] static void undo_unlock(uint32_t port_before)
{
    if (run.plan) {
        output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_FAILED, run.egpu.gpu);
    }
    output_warn(TXT_UNLOCK_GPU_FAILED, run.egpu.gpu, run.egpu.port);
    uint32_t written = 0;
    if (write_register_value(run.egpu.port, PCIE_REG_LINK_CONTROL_2, port_before, PCIE_LINK_CONTROL_2_LOCK, &written)) {
        output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_UNDONE, run.egpu.gpu, run.egpu.port);
    }
    output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_NOT_UNDONE, run.egpu.port, run.egpu.gpu, run.egpu.port);
}

/**
 * @brief The unlock: Link Control 2 of the port, then of the GPU, at the PCIe defaults under the
 * lock's mask.
 *
 * @details The target goes to the device's own Max Link Speed, with hardware autonomous speed
 * changes allowed, as a device starts out. Both or neither (undo_unlock()). There is no retrain:
 * the link keeps its speed until it next trains. From here to the end Ctrl+C and the termination
 * signals are held (R3), the journal is synced before the writes (R4), and the target is checked
 * again right before them (H1). What the port's Link Control 2 holds is read before it is written,
 * for undo_unlock(); how that read ends isn't checked, as a register that can't be read isn't
 * written either (H3). A plan shows the writes. It is used by unlock_command(), after the link is
 * shown.
 *
 * @warning Stops it if the port's write fails, or after undo_unlock() if the GPU's does.
 */
static void unlock_link(void)
{
    output_step(0, 0, run.plan ? TXT_UNLOCK_STEP TXT_PLAN_STEP : TXT_UNLOCK_STEP);
    if (!run.plan) {
        signals_hold();
        output_sync();
    }
    check_target(BEFORE_LOAD);
    uint32_t port_before = 0;
    (void)pcie_read(run.egpu.port, PCIE_REG_LINK_CONTROL_2, &port_before);
    // The two fields are the same bits, so a Max Link Speed never sets bit 5, Hardware Autonomous
    // Speed Disable.
    static_assert(PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED == PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED, "a Max Link Speed fits Target Link Speed");
    if (!write_register_value(run.egpu.port, PCIE_REG_LINK_CONTROL_2, run.port_max, PCIE_LINK_CONTROL_2_LOCK, &run.port_lnkctl2)) {
        output_fail(RESULT_WRITE_FAILED, TXT_UNLOCK_FAILED, run.egpu.port);
    }
    if (!write_register_value(run.egpu.gpu, PCIE_REG_LINK_CONTROL_2, run.gpu_max, PCIE_LINK_CONTROL_2_LOCK, &run.gpu_lnkctl2)) {
        undo_unlock(port_before);
    }
    // Both written, for the record.
    run.locked = true;
    if (!run.plan) {
        show_state();
    }
}

/**
 * @brief Ends link --unlock: the link's speed, the last message, the lock record and the journal's
 * sync; with --json, the result line.
 *
 * @details The link's speed shows where it is below what both ends can do, as nothing retrains
 * it. A signal held since the unlock began is a warning first: the unlock has done all it set out
 * to, so it finishes, and the signal is dropped as egpuctl exits, still holding it. A plan says
 * what it would record instead, and that nothing was changed. It is used last in
 * unlock_command().
 */
static void finish_unlock(void)
{
    if (run.plan) {
        output_info(TXT_UNLOCK_WOULD_RECORD, RECORD_FILE);
        pcie_close();
        output_closing(TXT_PLAN_CLOSING);
        output_done(TXT_PLAN_DONE);
        return;
    }
    const char *held = signals_held();
    if (held != nullptr) {
        output_warn(TXT_UNLOCK_HELD, held);
    }
    const unsigned current = pcie_current_speed(run.egpu.gpu);
    const unsigned full = run.port_max < run.gpu_max ? run.port_max : run.gpu_max;
    if (current != 0 && current < full) {
        char now[PCIE_TEXT_SIZE];
        char can[PCIE_TEXT_SIZE];
        pcie_speed_text(now, current);
        pcie_speed_text(can, full);
        output_info(TXT_UNLOCK_SPEED_STAYS, now, can);
    }
    char done[OUTPUT_MESSAGE_SIZE];
    (void)snprintf(done, sizeof done, TXT_UNLOCK_DONE, run.egpu.port, run.egpu.gpu);
    output_info("%s", done);
    record_run(RESULT_DONE, done);
    output_sync();
    pcie_close();
    output_done("%s", done);
}

void unlock_command(const struct args *args)
{
    run.plan = args->plan;
    run.force = args->force;
    run.unlock = true;

    host_preflight();
    if (!run.plan) {
        runlock_take();
    }
    check_unlock(args);
    output_step(0, 0, run.plan ? TXT_LOCK_STEP_BEFORE TXT_PLAN_STEP : TXT_LOCK_STEP_BEFORE);
    show_state();
    unlock_link();
    finish_unlock();
}
