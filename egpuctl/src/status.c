// status.c - the status command, in v4's order. See status.h.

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

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// What became of the last lock: lock.state in the JSON; since step 19 also what became of the
// last clock command, clock.state
enum lock_state {
    LOCK_NONE,         // no record: no run in this boot
    LOCK_UNREADABLE,   // a record that can't be read
    LOCK_FAILED,       // the last run failed
    LOCK_APPLIES,      // it locked the link, and the lock still applies; it set the clocks,
                       // and they still apply to the same GPU
    LOCK_LOST,         // it locked the link, but the GPU or its Link Control 2 changed since;
                       // it set the clocks, but the GPU went away or came back since
    LOCK_UNLOCKED,     // since step 20: the last link command unlocked the link
};

static const char *const lock_names[] = {
    [LOCK_NONE] = "none",
    [LOCK_UNREADABLE] = "unreadable",
    [LOCK_FAILED] = "failed",
    [LOCK_APPLIES] = "applies",
    [LOCK_LOST] = "lost",
    [LOCK_UNLOCKED] = "unlocked",
};
static_assert(ARRAY_SIZE(lock_names) == LOCK_UNLOCKED + 1, "a name for every state");

// Everything status found, for the result line
static struct {
    enum lock_state lock;
    struct record record;
    enum lock_state clock;
    struct clock_record clock_record;
    bool supergfxd;
    bool boot_blacklist;
    bool block_file;
    enum host_block block;   // what modprobe says of it, where the block file has its line
    bool driver_loaded;
    struct egpu egpu;
    struct link_state link;
    bool alive;
    bool has_numbers;
    struct nvidia_numbers numbers;
} found;   // static: it's over 8 KB

static struct program_result smi;   // what nvidia-smi printed; static, it's 64 KB

// v4's "Automatic setup" becomes the lock record: what the last run in this boot did, and
// whether its lock still applies; since step 20, or that the link was unlocked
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
        // Since step 20. No danger in a lock that is gone, so nothing to check: the link's lines
        // below show what Link Control 2 holds.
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
    return LOCK_LOST;   // not reached: -Wswitch makes sure every verdict is handled above
}

// The clock record (since step 19): what the last clock command in this boot set, and whether
// it still applies, to the same GPU. Without a record, nothing: the lock's line says what the
// lock left the clocks at.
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
    // A replug brings the GPU back in a new sysfs folder, with the driver's defaults.
    long long inode = 0;
    if (!record_inode(record->gpu, &inode) || inode != record->inode) {
        output_warn(TXT_CLOCK_RECORD_GPU_CHANGED);
        return LOCK_LOST;
    }
    return LOCK_APPLIES;
}

// v4's "Driver autoload blocks"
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
        // New (since step 17): whether modprobe runs it, which v4 took for granted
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

// nvidia-smi's numbers, v4's last lines. v4 ran it whenever the driver was loaded; egpuctl
// doesn't wake a GPU whose link isn't locked, as that can change its speed, which resets the
// laptop, nor one that doesn't answer, which would keep nvidia-smi waiting (Feature parity).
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

// ---- the result line's data (status.h)

// The field MASK of a register, or null if it couldn't be read
static void add_field(struct json *json, const char *name, const struct link_register *reg,
                      uint32_t mask)
{
    if (reg->status == PCIE_OK) {
        json_add_int(json, name, pcie_field(reg->value, mask));
    } else {
        json_add_null(json, name);
    }
}

static void add_lock(struct json *json)
{
    const struct record *record = &found.record;
    json_begin_object(json, "lock");
    json_add_string(json, "state", lock_names[found.lock]);
    if (found.lock != LOCK_NONE && found.lock != LOCK_UNREADABLE) {
        json_add_bool(json, "ok", record->ok);
        json_add_string(json, "code", record->code);
        json_add_string(json, "text", record->text);
        if (record->unlock) {   // since step 20: an unlock has neither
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

// clock in the JSON (since step 19): the clock record, as lock has the lock record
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
        if (record->memory != 0) {   // low: the record has both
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

static void add_port(struct json *json, const char *address, const struct link_device *device)
{
    const struct link_register *control_2 = &device->control_2;
    json_begin_object(json, nullptr);
    json_add_string(json, "address", address);
    add_field(json, "target_speed", control_2, PCIE_LINK_CONTROL_2_TARGET_LINK_SPEED);
    if (control_2->status == PCIE_OK) {
        json_add_bool(json, "autonomous",
                      (control_2->value & PCIE_LINK_CONTROL_2_HW_AUTONOMOUS_SPEED_DISABLE) == 0);
    } else {
        json_add_null(json, "autonomous");
    }
    add_field(json, "aspm", &device->control, PCIE_LINK_CONTROL_ASPM_CONTROL);
    add_field(json, "l1ss", &device->l1ss, PCIE_L1_PM_SUBSTATES_ENABLES);
    json_end_object(json);
}

// In the order status shows them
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
    add_field(json, "gpu_max_speed", &link->gpu.capabilities,
              PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED);
    add_field(json, "port_max_speed", &link->port.capabilities,
              PCIE_LINK_CAPABILITIES_MAX_LINK_SPEED);
    json_end_object(json);

    json_begin_array(json, "ports");
    add_port(json, found.egpu.port, &link->port);
    add_port(json, found.egpu.gpu, &link->gpu);
    json_end_array(json);

    if (found.has_numbers) {
        json_begin_object(json, "nvidia");
        for (size_t i = 0; i < NVIDIA_VALUES; i++) {
            json_add_string(json, nvidia_value_name((enum nvidia_value)i),
                            found.numbers.values[i]);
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
