/**
 * @file status.c
 * @brief Implementation of status.h: the status command and its result line.
 *
 * @details Implements status.h. Each part of status has its function here: the records and
 * whether they still apply, the driver autoload blocks and nvidia-smi's numbers; the eGPU's link
 * is read and shown by link.c. What each part found is kept in one place, so that the result
 * line's JSON is written from it at the end. It runs for egpuctl status.
 *
 * @see status.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "status.h"

#include "egpu.h"
#include "host.h"
#include "json.h"
#include "link.h"
#include "nvidia.h"
#include "output.h"
#include "pcie_regs.h"
#include "program.h"
#include "record.h"
#include "texts.h"

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/**
 * @brief What became of the last link or clock command that wrote its record: lock.state and
 * clock.state in JSON.
 */
enum lock_state {
    /** No record: no such command in this boot wrote one. */
    LOCK_NONE,
    /** A record that can't be read. */
    LOCK_UNREADABLE,
    /**
     * The last link or clock command failed; for link that is --lock, as an unlock that fails
     * writes no record.
     */
    LOCK_FAILED,
    /**
     * The last link command locked the link, and the lock still applies; or the last clock command
     * succeeded, and the GPU is still the same one.
     */
    LOCK_APPLIES,
    /**
     * The last link command locked the link, but since then the GPU has gone away or come back, or
     * Link Control 2 of the port or the GPU no longer holds the lock or can't be read; or the last
     * clock command succeeded, but the GPU has gone away or come back since.
     */
    LOCK_LOST,
    /** The last link command unlocked the link. */
    LOCK_UNLOCKED,
};

/** @brief The states' names in the JSON, by enum lock_state. */
static const char *const lock_names[] = {
    [LOCK_NONE] = "none",
    [LOCK_UNREADABLE] = "unreadable",
    [LOCK_FAILED] = "failed",
    [LOCK_APPLIES] = "applies",
    [LOCK_LOST] = "lost",
    [LOCK_UNLOCKED] = "unlocked",
};
static_assert(ARRAY_SIZE(lock_names) == LOCK_UNLOCKED + 1, "a name for every state");

/**
 * @brief Everything status found, for the result line.
 *
 * @details Static, as it is over 8 KB.
 */
static struct {
    /** What became of the last link command. */
    enum lock_state lock;
    /** The lock record, when lock is neither LOCK_NONE nor LOCK_UNREADABLE. */
    struct record record;
    /** What became of the last clock command. */
    enum lock_state clock;
    /** The clock record, when clock is neither LOCK_NONE nor LOCK_UNREADABLE. */
    struct clock_record clock_record;
    /** Whether supergfxd, which fights over the eGPU, is enabled or running. */
    bool supergfxd;
    /** Whether the boot blacklist is active. */
    bool boot_blacklist;
    /** Whether the block file is in place. */
    bool block_file;
    /** What modprobe says of the block, where the block file has its line. */
    enum host_block block;
    /** Whether the nvidia module is loaded. */
    bool driver_loaded;
    /** The eGPU and its path. */
    struct egpu egpu;
    /** Its link's registers. */
    struct link_state link;
    /** Whether the GPU answers on the bus. */
    bool alive;
    /** Whether numbers holds nvidia-smi's values. */
    bool has_numbers;
    /** nvidia-smi's values. */
    struct nvidia_numbers numbers;
} found;

/** @brief What nvidia-smi printed; static, as it is 64 KB. */
static struct program_result smi;

/**
 * @brief Shows the lock record: what the last link command in this boot did, and whether its lock
 * still applies.
 *
 * @details Reads the lock record, says what that command did and, for a lock, checks with
 * record_applies() that the GPU, and Link Control 2 of the port and the GPU, are still as the lock
 * left them. It is needed so that the user sees whether the link is still locked. It is used first
 * in status.
 *
 * @param[out] record  Receives the record, when there is one that can be read.
 *
 * @return What became of the last link command.
 */
[[nodiscard]] static enum lock_state show_lock(struct record *record)
{
    switch (record_read(record)) {
    case RECORD_MISSING:
        output_info(TXT_RECORD_NONE);
        return LOCK_NONE;
    case RECORD_UNREADABLE:
        output_warn(TXT_RECORD_UNREADABLE, RECORD_FILE);
        return LOCK_UNREADABLE;
    case RECORD_READ:
        break;
    }
    if (!record->ok) {
        output_warn(TXT_RECORD_FAILED, record->uptime, record->text);
        return LOCK_FAILED;
    }
    output_info(TXT_RECORD_DONE, record->text, record->uptime);
    if (record->unlock) {
        // An unlock's record claims no lock, so there is none to check: the link's lines below show
        // what Link Control 2 holds.
        return LOCK_UNLOCKED;
    }
    const char *device = nullptr;
    char now[PCIE_TEXT_SIZE] = "";
    switch (record_applies(record, &device, now)) {
    case RECORD_APPLIES:
        output_info(TXT_RECORD_APPLIES);
        return LOCK_APPLIES;
    case RECORD_GPU_CHANGED:
        output_warn(TXT_RECORD_GPU_CHANGED);
        return LOCK_LOST;
    case RECORD_LNKCTL2_CHANGED:
        output_warn(TXT_RECORD_LNKCTL2_CHANGED, device, now);
        return LOCK_LOST;
    }
    // Not reached: -Wswitch makes sure every verdict is handled above.
    return LOCK_LOST;
}

/**
 * @brief Shows the clock record: what the last clock command in this boot set, and whether it
 * still applies.
 *
 * @details Reads the record and checks that the GPU is still the one the clocks were set on: a
 * replug brings the GPU back in a new sysfs folder, with the driver's defaults. Without a record
 * it shows nothing, as the lock's line says what the lock left the clocks at. It is needed so
 * that the user sees whether the clocks are still set. It is used in status, right after
 * show_lock().
 *
 * @param[out] record  Receives the record, when there is one that can be read.
 *
 * @return What became of the last clock command.
 */
[[nodiscard]] static enum lock_state show_clock(struct clock_record *record)
{
    switch (clock_record_read(record)) {
    case RECORD_MISSING:
        return LOCK_NONE;
    case RECORD_UNREADABLE:
        output_warn(TXT_CLOCK_RECORD_UNREADABLE, CLOCK_RECORD_FILE);
        return LOCK_UNREADABLE;
    case RECORD_READ:
        break;
    }
    if (!record->ok) {
        output_warn(TXT_CLOCK_RECORD_FAILED, record->uptime, record->text);
        return LOCK_FAILED;
    }
    output_info(TXT_RECORD_DONE, record->text, record->uptime);
    long long inode = 0;
    if (!record_inode(record->gpu, &inode) || inode != record->inode) {
        output_warn(TXT_CLOCK_RECORD_GPU_CHANGED);
        return LOCK_LOST;
    }
    return LOCK_APPLIES;
}

/**
 * @brief Shows the "Driver autoload blocks", and whether the driver is loaded.
 *
 * @details Checks the boot blacklist, the block file and, where the file has its line, whether
 * modprobe runs it, as without the softdep file it skips the line for a module with a softdep; then
 * whether the nvidia module is loaded. What it finds goes in found. It is needed because the blocks
 * are what keep the driver from loading before the link is locked. It is used in status, after the
 * conflicts.
 */
static void show_blocks(void)
{
    found.boot_blacklist = host_boot_blacklist_active();
    if (found.boot_blacklist) {
        output_info(TXT_STATUS_BLACKLIST_ACTIVE);
    } else {
        output_info(TXT_STATUS_BLACKLIST_INACTIVE);
    }
    found.block_file = host_block_file_active();
    if (found.block_file) {
        output_info(TXT_STATUS_BLOCK_IN_PLACE, HOST_BLOCK_FILE);
        found.block = host_check_block();
        if (found.block == HOST_BLOCK_WORKS) {
            output_info(TXT_HOST_BLOCK_WORKS);
        }
    } else {
        output_info(TXT_STATUS_BLOCK_MISSING);
    }
    found.driver_loaded = host_driver_loaded();
    if (found.driver_loaded) {
        output_info(TXT_STATUS_DRIVER_LOADED);
    } else {
        output_info(TXT_STATUS_DRIVER_NOT_LOADED);
    }
}

/**
 * @brief Shows nvidia-smi's numbers, status's last lines, when it is safe to run it.
 *
 * @details Runs nvidia-smi only for a GPU that answers and whose link is locked. Waking a GPU
 * whose link isn't locked can change the link's speed, which resets the computer, and one that
 * doesn't answer would keep nvidia-smi waiting; for either it says why instead. It is needed for
 * the link, P-state, clocks and power the driver reports. It is used last in status, when the
 * driver is loaded and nvidia-smi is installed.
 */
static void show_numbers(void)
{
    if (!found.alive) {
        output_warn(TXT_STATUS_SMI_SKIPPED, TXT_STATUS_SMI_NOT_ANSWERING);
        return;
    }
    if (!link_locked(&found.link)) {
        output_warn(TXT_STATUS_SMI_SKIPPED, TXT_STATUS_SMI_NOT_LOCKED);
        return;
    }
    const bool exited_0 = nvidia_query(&smi);
    program_show_output(&smi);
    found.has_numbers = exited_0 && nvidia_parse(smi.output, &found.numbers);
}

// ---- The result line's data (status.h).

/**
 * @brief Adds a field of a register to the JSON, or null if the register couldn't be read.
 *
 * @details It is needed because every register status puts in its JSON may have failed to read.
 * It is used for each number of the link and the ports.
 *
 * @param[in,out] json  The JSON being written.
 * @param[in]     name  The key.
 * @param[in]     reg   The register, as link_read() read it.
 * @param[in]     mask  The field's bits in the register.
 */
static void add_field(struct json *json, const char *name, const struct link_register *reg, uint32_t mask)
{
    if (reg->status == PCIE_OK) {
        json_add_int(json, name, pcie_field(reg->value, mask));
    } else {
        json_add_null(json, name);
    }
}

/**
 * @brief Adds "lock" to the JSON: the lock record and what became of it.
 *
 * @details An unlock's record has neither a generation nor clocks, so both are null. It is needed
 * so that the tray can show the last link command. It is used first in add_found().
 *
 * @param[in,out] json  The JSON being written.
 */
static void add_lock(struct json *json)
{
    const struct record *record = &found.record;
    json_begin_object(json, "lock");
    json_add_string(json, "state", lock_names[found.lock]);
    if (found.lock != LOCK_NONE && found.lock != LOCK_UNREADABLE) {
        json_add_bool(json, "ok", record->ok);
        json_add_string(json, "code", record->code);
        json_add_string(json, "text", record->text);
        if (record->unlock) {
            json_add_null(json, "gen");
            json_add_null(json, "clocks");
        } else {
            json_add_int(json, "gen", record->gen);
            json_add_string(json, "clocks", record->clocks);
        }
        json_add_int(json, "time", record->time);
        json_add_int(json, "uptime", record->uptime);
        if (record->has_gpu) {
            json_add_string(json, "gpu", record->gpu);
        } else {
            json_add_null(json, "gpu");
        }
    }
    json_end_object(json);
}

/**
 * @brief Adds "clock" to the JSON: the clock record and what became of it, as "lock" has the
 * lock record.
 *
 * @details Only a record of clock --lock low holds the two clocks, those it locked or was to lock,
 * so memory and graphics are null for none. It is needed so that the tray can show the last clock
 * command. It is used in add_found(), after add_lock().
 *
 * @param[in,out] json  The JSON being written.
 */
static void add_clock(struct json *json)
{
    const struct clock_record *record = &found.clock_record;
    json_begin_object(json, "clock");
    json_add_string(json, "state", lock_names[found.clock]);
    if (found.clock != LOCK_NONE && found.clock != LOCK_UNREADABLE) {
        json_add_bool(json, "ok", record->ok);
        json_add_string(json, "code", record->code);
        json_add_string(json, "text", record->text);
        json_add_string(json, "clocks", record->clocks);
        if (record->memory != 0) {
            json_add_int(json, "memory", record->memory);
            json_add_int(json, "graphics", record->graphics);
        } else {
            json_add_null(json, "memory");
            json_add_null(json, "graphics");
        }
        json_add_int(json, "time", record->time);
        json_add_int(json, "uptime", record->uptime);
        json_add_string(json, "gpu", record->gpu);
    }
    json_end_object(json);
}

/**
 * @brief Adds one device of "ports" to the JSON: its address, target speed, autonomous speed
 * changes, ASPM and L1 substates.
 *
 * @details It is needed so that the tray can show what each end of the link is set to. It is
 * used in add_found(), for the port, then the GPU.
 *
 * @param[in,out] json     The JSON being written, inside the "ports" array.
 * @param[in]     address  The device's PCI address.
 * @param[in]     device   Its registers, as link_read() read them.
 */
static void add_port(struct json *json, const char *address, const struct link_device *device)
{
    const struct link_register *control_2 = &device->control_2;
    json_begin_object(json, nullptr);
    json_add_string(json, "address", address);
    add_field(json, "target_speed", control_2, PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED);
    if (control_2->status == PCIE_OK) {
        json_add_bool(json, "autonomous", (control_2->value & PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE) == 0);
    } else {
        json_add_null(json, "autonomous");
    }
    add_field(json, "aspm", &device->control, PCIE_LINK_CONTROL_ASPM_CONTROL);
    add_field(json, "l1ss", &device->l1ss, PCIE_L1_PM_SUBSTATES_ENABLES);
    json_end_object(json);
}

/**
 * @brief Adds everything status found to the JSON, in the order status.h lists it.
 *
 * @details It is needed for the result line of status --json. It is used once, at the end of
 * status.
 *
 * @param[in,out] json  The JSON of the result line.
 */
static void add_found(struct json *json)
{
    add_lock(json);
    add_clock(json);

    json_begin_array(json, "conflicts");
    if (found.supergfxd) {
        json_add_string(json, nullptr, "supergfxd");
    }
    json_end_array(json);

    json_begin_object(json, "blocks");
    json_add_bool(json, "boot_blacklist", found.boot_blacklist);
    json_add_bool(json, "modprobe_block", found.block_file);
    if (found.block_file && found.block != HOST_BLOCK_UNKNOWN) {
        json_add_bool(json, "modprobe_block_works", found.block == HOST_BLOCK_WORKS);
    } else {
        json_add_null(json, "modprobe_block_works");
    }
    json_end_object(json);
    json_add_bool(json, "driver_loaded", found.driver_loaded);

    json_begin_object(json, "gpu");
    json_add_string(json, "address", found.egpu.gpu);
    json_add_bool(json, "answers", found.alive);
    json_end_object(json);

    json_begin_array(json, "path");
    for (size_t i = 0; i < found.egpu.path_length; i++) {
        json_add_string(json, nullptr, found.egpu.path[i]);
    }
    json_end_array(json);

    const struct link_state *link = &found.link;
    json_begin_object(json, "link");
    add_field(json, "speed", &link->status, PCIE_LINK_STATUS_CURRENT_LINK_SPEED);
    add_field(json, "width", &link->status, PCIE_LINK_STATUS_NEGOTIATED_LINK_WIDTH);
    add_field(json, "gpu_max_speed", &link->gpu.capabilities, PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED);
    add_field(json, "port_max_speed", &link->port.capabilities, PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED);
    json_end_object(json);

    json_begin_array(json, "ports");
    add_port(json, found.egpu.port, &link->port);
    add_port(json, found.egpu.gpu, &link->gpu);
    json_end_array(json);

    if (found.has_numbers) {
        json_begin_object(json, "nvidia");
        for (size_t i = 0; i < NVIDIA_VALUES; i++) {
            json_add_string(json, nvidia_value_name((enum nvidia_value)i), found.numbers.values[i]);
        }
        json_end_object(json);
    } else {
        json_add_null(json, "nvidia");
    }
}

void status_command(const struct args *args)
{
    host_preflight();

    output_step(0, 0, TXT_STATUS_STEP_LOCK);
    found.lock = show_lock(&found.record);
    found.clock = show_clock(&found.clock_record);
    found.supergfxd = host_warn_conflicts();

    output_step(0, 0, TXT_STATUS_STEP_BLOCKS);
    show_blocks();

    const enum egpu_result result = egpu_find(args->gpu, &found.egpu);
    if (result != EGPU_FOUND) {
        egpu_fail(result, &found.egpu);
    }

    output_step(0, 0, TXT_STATUS_STEP_LINK);
    char path[EGPU_LIST_SIZE];
    egpu_join(path, found.egpu.path, found.egpu.path_length);
    output_info(TXT_EGPU_PATH, path);
    link_read(&found.egpu, &found.link);
    link_show(&found.egpu, &found.link);
    found.alive = link_alive(&found.egpu);
    if (found.alive) {
        output_info(TXT_STATUS_ANSWERS);
    } else {
        output_warn(TXT_STATUS_NOT_ANSWERING);
    }
    if (found.driver_loaded && program_installed(PROGRAM_NVIDIA_SMI)) {
        show_numbers();
    }
    pcie_close();

    struct json *json = output_done_begin(TXT_STATUS_DONE, found.egpu.gpu);
    add_found(json);
    output_done_end();
}
