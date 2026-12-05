// record.c - the lock record, and since step 19 the clock record. See record.h.

#include "record.h"

#include <errno.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>

#include "files.h"
#include "nvidia.h"
#include "output.h"
#include "pcie_regs.h"
#include "sysfs.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

static constexpr char DEVICES[] = "/sys/bus/pci/devices";

// The lock record's members, by their names in it. Unsigned, as each is a bit below.
enum member : unsigned {
    MEMBER_V,
    MEMBER_VERSION,
    MEMBER_TIME,
    MEMBER_UPTIME,
    MEMBER_GPU,
    MEMBER_INODE,
    MEMBER_PORT,
    MEMBER_GEN,
    MEMBER_CLOCKS,
    MEMBER_OK,
    MEMBER_CODE,
    MEMBER_TEXT,
    MEMBER_PORT_LNKCTL2,
    MEMBER_GPU_LNKCTL2,
    MEMBER_ACTION,        // since step 20; it comes after port in the line
};

static const char *const member_names[] = {
    [MEMBER_V] = "v",
    [MEMBER_VERSION] = "version",
    [MEMBER_TIME] = "time",
    [MEMBER_UPTIME] = "uptime",
    [MEMBER_GPU] = "gpu",
    [MEMBER_INODE] = "inode",
    [MEMBER_PORT] = "port",
    [MEMBER_GEN] = "gen",
    [MEMBER_CLOCKS] = "clocks",
    [MEMBER_OK] = "ok",
    [MEMBER_CODE] = "code",
    [MEMBER_TEXT] = "text",
    [MEMBER_PORT_LNKCTL2] = "port_lnkctl2",
    [MEMBER_GPU_LNKCTL2] = "gpu_lnkctl2",
    [MEMBER_ACTION] = "action",
};
static_assert(ARRAY_SIZE(member_names) == MEMBER_ACTION + 1, "a name for every member");

// The lock record's action: link --lock's, which the record may leave out, or link --unlock's
static constexpr char ACTION_LOCK_WORD[] = "lock";
static constexpr char ACTION_UNLOCK_WORD[] = "unlock";

// The clock record's, the same way
enum clock_member : unsigned {
    CLOCK_MEMBER_V,
    CLOCK_MEMBER_VERSION,
    CLOCK_MEMBER_TIME,
    CLOCK_MEMBER_UPTIME,
    CLOCK_MEMBER_GPU,
    CLOCK_MEMBER_INODE,
    CLOCK_MEMBER_CLOCKS,
    CLOCK_MEMBER_MEMORY,
    CLOCK_MEMBER_GRAPHICS,
    CLOCK_MEMBER_OK,
    CLOCK_MEMBER_CODE,
    CLOCK_MEMBER_TEXT,
};

static const char *const clock_member_names[] = {
    [CLOCK_MEMBER_V] = "v",
    [CLOCK_MEMBER_VERSION] = "version",
    [CLOCK_MEMBER_TIME] = "time",
    [CLOCK_MEMBER_UPTIME] = "uptime",
    [CLOCK_MEMBER_GPU] = "gpu",
    [CLOCK_MEMBER_INODE] = "inode",
    [CLOCK_MEMBER_CLOCKS] = "clocks",
    [CLOCK_MEMBER_MEMORY] = "memory",
    [CLOCK_MEMBER_GRAPHICS] = "graphics",
    [CLOCK_MEMBER_OK] = "ok",
    [CLOCK_MEMBER_CODE] = "code",
    [CLOCK_MEMBER_TEXT] = "text",
};
static_assert(ARRAY_SIZE(clock_member_names) == CLOCK_MEMBER_TEXT + 1, "a name for every member");

// A record's line always fits: its text, the longest string in it, even if every byte of it
// took an escape of 6, with room to spare for the rest
static_assert(JSON_SIZE >= 6 * JSON_STRING_SIZE + 1024, "a record must always fit its line");

// Members as bits, so the parser can tell which it has seen
#define BIT(member) (1u << (member))

// What every record has; then what a lock's record has and an unlock's hasn't; what a record
// has once the run found the GPU, and once it wrote Link Control 2
static constexpr unsigned ALWAYS = BIT(MEMBER_V) | BIT(MEMBER_VERSION) | BIT(MEMBER_TIME)
                                   | BIT(MEMBER_UPTIME) | BIT(MEMBER_OK) | BIT(MEMBER_CODE)
                                   | BIT(MEMBER_TEXT);
static constexpr unsigned LOCK_MEMBERS = BIT(MEMBER_GEN) | BIT(MEMBER_CLOCKS);
static constexpr unsigned GPU_MEMBERS = BIT(MEMBER_GPU) | BIT(MEMBER_INODE) | BIT(MEMBER_PORT);
static constexpr unsigned LNKCTL2_MEMBERS = BIT(MEMBER_PORT_LNKCTL2) | BIT(MEMBER_GPU_LNKCTL2);

// What every clock record has, then what it has for low
static constexpr unsigned CLOCK_ALWAYS =
    BIT(CLOCK_MEMBER_V) | BIT(CLOCK_MEMBER_VERSION) | BIT(CLOCK_MEMBER_TIME)
    | BIT(CLOCK_MEMBER_UPTIME) | BIT(CLOCK_MEMBER_GPU) | BIT(CLOCK_MEMBER_INODE)
    | BIT(CLOCK_MEMBER_CLOCKS) | BIT(CLOCK_MEMBER_OK) | BIT(CLOCK_MEMBER_CODE)
    | BIT(CLOCK_MEMBER_TEXT);
static constexpr unsigned CLOCK_PAIR = BIT(CLOCK_MEMBER_MEMORY) | BIT(CLOCK_MEMBER_GRAPHICS);

// Only printable ASCII
[[nodiscard]] static bool is_printable(const char *text)
{
    for (const char *p = text; *p != '\0'; p++) {
        if (*p < 0x20 || *p > 0x7e) {
            return false;
        }
    }
    return true;
}

// A result code's form, such as "gpu-lost-after-retrain"
[[nodiscard]] static bool is_code(const char *text)
{
    for (const char *p = text; *p != '\0'; p++) {
        if ((*p < 'a' || *p > 'z') && *p != '-') {
            return false;
        }
    }
    return true;
}

// Copies TEXT, which mustn't be empty, into a buffer of SIZE bytes. False if it doesn't fit.
[[nodiscard]] static bool copy(char *to, size_t size, const char *text)
{
    const size_t length = strlen(text);
    if (length == 0 || length >= size) {
        return false;
    }
    memcpy(to, text, length + 1);
    return true;
}

// An integer member from MIN to MAX, into VALUE
[[nodiscard]] static bool take_int(const struct json_member *member, long long min,
                                   long long max, long long *value)
{
    if (member->type != JSON_INT || member->number < min || member->number > max) {
        return false;
    }
    *value = member->number;
    return true;
}

// A text member, any string, into TEXT, of JSON_STRING_SIZE bytes as any string read is
[[nodiscard]] static bool take_text(const struct json_member *member,
                                    char text[static JSON_STRING_SIZE])
{
    if (member->type != JSON_STRING) {
        return false;
    }
    memcpy(text, member->string, strlen(member->string) + 1);   // fits: the same size
    return true;
}

// A boolean member into FLAG
[[nodiscard]] static bool take_bool(const struct json_member *member, bool *flag)
{
    if (member->type != JSON_BOOL) {
        return false;
    }
    *flag = member->flag;
    return true;
}

// Takes MEMBER, the lock record's member WHICH, into TO, a struct record. False if it isn't of
// its type and in its range.
[[nodiscard]] static bool take_lock(void *to, unsigned which, const struct json_member *member)
{
    struct record *record = to;
    static_assert(sizeof record->text == sizeof member->string, "the text holds any string");
    const bool string = member->type == JSON_STRING;
    const char *text = member->string;
    long long number = 0;
    enum clocks clocks = CLOCKS_NONE;
    switch ((enum member)which) {
    case MEMBER_V:
        return take_int(member, EGPUCTL_INTERFACE_VERSION, EGPUCTL_INTERFACE_VERSION, &number);
    case MEMBER_VERSION:
        return string && is_printable(text) && copy(record->version, sizeof record->version, text);
    case MEMBER_TIME:
        return take_int(member, 0, LLONG_MAX, &record->time);
    case MEMBER_UPTIME:
        return take_int(member, 0, LLONG_MAX, &record->uptime);
    case MEMBER_GPU:
        return string && args_is_pci_address(text) && copy(record->gpu, sizeof record->gpu, text);
    case MEMBER_INODE:
        return take_int(member, 0, LLONG_MAX, &record->inode);
    case MEMBER_PORT:
        return string && args_is_pci_address(text)
               && copy(record->port, sizeof record->port, text);
    case MEMBER_GEN:
        if (!take_int(member, 1, 4, &number)) {
            return false;
        }
        record->gen = (unsigned)number;
        return true;
    case MEMBER_CLOCKS:
        return string && args_parse_clocks(text, &clocks)
               && copy(record->clocks, sizeof record->clocks, text);
    case MEMBER_OK:
        return take_bool(member, &record->ok);
    case MEMBER_CODE:
        return string && is_code(text) && copy(record->code, sizeof record->code, text);
    case MEMBER_TEXT:
        return take_text(member, record->text);
    case MEMBER_PORT_LNKCTL2:
        if (!take_int(member, 0, UINT16_MAX, &number)) {
            return false;
        }
        record->port_lnkctl2 = (uint32_t)number;
        return true;
    case MEMBER_GPU_LNKCTL2:
        if (!take_int(member, 0, UINT16_MAX, &number)) {
            return false;
        }
        record->gpu_lnkctl2 = (uint32_t)number;
        return true;
    case MEMBER_ACTION:
        if (!string
            || (strcmp(text, ACTION_LOCK_WORD) != 0 && strcmp(text, ACTION_UNLOCK_WORD) != 0)) {
            return false;
        }
        record->unlock = strcmp(text, ACTION_UNLOCK_WORD) == 0;
        return true;
    }
    return false;   // not reached: -Wswitch makes sure every member is taken above
}

// Reads TEXT, one JSON object as json.c writes it, member by member: each named in NAMES, COUNT
// of them, goes to TAKE_MEMBER with its index, which takes it into RECORD, or refuses it. A
// member with another name is passed over, as a later egpuctl with the same interface may add
// some. SEEN gets the members found, as bits. False if TEXT isn't one such object, a member
// comes twice, or TAKE_MEMBER refuses one.
[[nodiscard]] static bool read_members(const char *text, const char *const names[], size_t count,
                                       bool (*take_member)(void *record, unsigned which,
                                                           const struct json_member *member),
                                       void *record, unsigned *seen)
{
    struct json_reader reader;
    struct json_member member;
    json_read_begin(&reader, text);
    *seen = 0;
    enum json_read got = JSON_READ_MEMBER;
    for (;;) {
        got = json_read_member(&reader, &member);
        if (got != JSON_READ_MEMBER) {
            break;
        }
        unsigned which = 0;
        while (which < count && strcmp(member.name, names[which]) != 0) {
            which++;
        }
        if (which == count) {
            continue;   // one that a later egpuctl added
        }
        if ((*seen & BIT(which)) != 0 || !take_member(record, which, &member)) {
            return false;
        }
        *seen |= BIT(which);
    }
    return got == JSON_READ_END;
}

// status shows a record's text, so no control code in it may reach the terminal: each but the
// line break becomes a '?'.
static void clean_text(char *text)
{
    for (char *p = text; *p != '\0'; p++) {
        if ((*p < 0x20 && *p != '\n') || *p == 0x7f) {
            *p = '?';
        }
    }
}

// record_parse(), but RECORD may be left half filled when it fails
[[nodiscard]] static bool parse(const char *text, struct record *record)
{
    unsigned seen = 0;
    if (!read_members(text, member_names, ARRAY_SIZE(member_names), take_lock, record, &seen)
        || (seen & ALWAYS) != ALWAYS) {
        return false;
    }

    // The GPU's members come together, and so do the two Link Control 2 values, which a run
    // can only have written once it found the GPU.
    const unsigned gpu = seen & GPU_MEMBERS;
    const unsigned lnkctl2 = seen & LNKCTL2_MEMBERS;
    if ((gpu != 0 && gpu != GPU_MEMBERS) || (lnkctl2 != 0 && lnkctl2 != LNKCTL2_MEMBERS)
        || (lnkctl2 != 0 && gpu == 0)) {
        return false;
    }
    record->has_gpu = gpu != 0;
    record->has_lnkctl2 = lnkctl2 != 0;

    // ok exactly when the code is "done", and a run that succeeded has written the lock
    if (record->ok != (strcmp(record->code, result_name(RESULT_DONE)) == 0)
        || (record->ok && !record->has_lnkctl2)) {
        return false;
    }

    // A lock's record has its GEN and CLOCKS. An unlock's has neither, and is always of one
    // that succeeded (since step 20).
    const unsigned lock = seen & LOCK_MEMBERS;
    if (record->unlock ? lock != 0 || !record->ok : lock != LOCK_MEMBERS) {
        return false;
    }

    clean_text(record->text);
    return true;
}

bool record_parse(const char *text, struct record *record)
{
    *record = (struct record){};
    if (!parse(text, record)) {
        *record = (struct record){};
        return false;
    }
    return true;
}

// Reads PATH, a record's file, into TEXT, the room for a record's line, which json.c builds in
// JSON_SIZE bytes with its NUL, and its line break. Only a regular file is read, not a link.
[[nodiscard]] static enum record_status read_file(const char *path,
                                                  char text[static JSON_SIZE + 1])
{
    switch (sysfs_read(path, text, JSON_SIZE + 1)) {
    case SYSFS_OK:
        return RECORD_READ;
    case SYSFS_MISSING:
        return RECORD_MISSING;
    case SYSFS_UNREADABLE:
    case SYSFS_TOO_LONG:
    case SYSFS_MALFORMED:
        break;
    }
    return RECORD_UNREADABLE;
}

// Writes JSON's line, and a line break, as PATH, whole (S6): root's and readable by all. 0, or
// an error number.
[[nodiscard]] static int write_file(const char *path, const struct json *json)
{
    static char line[JSON_SIZE + 1];   // static: it's 16 KB
    memcpy(line, json->text, json->length);
    line[json->length] = '\n';
    return files_write(path, line, json->length + 1, &FILES_NEW);
}

bool record_format(const struct record *record, struct json *json)
{
    json_begin(json);
    json_add_int(json, member_names[MEMBER_V], EGPUCTL_INTERFACE_VERSION);
    json_add_string(json, member_names[MEMBER_VERSION], record->version);
    json_add_int(json, member_names[MEMBER_TIME], record->time);
    json_add_int(json, member_names[MEMBER_UPTIME], record->uptime);
    if (record->has_gpu) {
        json_add_string(json, member_names[MEMBER_GPU], record->gpu);
        json_add_int(json, member_names[MEMBER_INODE], record->inode);
        json_add_string(json, member_names[MEMBER_PORT], record->port);
    }
    if (record->unlock) {
        json_add_string(json, member_names[MEMBER_ACTION], ACTION_UNLOCK_WORD);
    } else {
        json_add_int(json, member_names[MEMBER_GEN], record->gen);
        json_add_string(json, member_names[MEMBER_CLOCKS], record->clocks);
    }
    json_add_bool(json, member_names[MEMBER_OK], record->ok);
    json_add_string(json, member_names[MEMBER_CODE], record->code);
    json_add_string(json, member_names[MEMBER_TEXT], record->text);
    if (record->has_lnkctl2) {
        json_add_int(json, member_names[MEMBER_PORT_LNKCTL2], record->port_lnkctl2);
        json_add_int(json, member_names[MEMBER_GPU_LNKCTL2], record->gpu_lnkctl2);
    }
    return json_end(json);
}

int record_write(const struct record *record)
{
    static struct json json;   // static: it's 16 KB
    if (!record_format(record, &json)) {
        return EOVERFLOW;   // not reached: every record fits (see above)
    }
    return write_file(RECORD_FILE, &json);
}

enum record_status record_read(struct record *record)
{
    static char text[JSON_SIZE + 1];   // static: it's 16 KB
    enum record_status status = read_file(RECORD_FILE, text);
    if (status == RECORD_READ && !record_parse(text, record)) {
        status = RECORD_UNREADABLE;
    }
    if (status != RECORD_READ) {
        *record = (struct record){};
    }
    return status;
}

bool record_inode(const char address[static PCI_ADDRESS_SIZE], long long *inode)
{
    char path[SYSFS_PATH_SIZE];
    struct stat st;
    if (!args_is_pci_address(address) || !sysfs_path(path, "%s/%s", DEVICES, address)
        || stat(path, &st) != 0 || !S_ISDIR(st.st_mode)
        || st.st_ino > (unsigned long long)LLONG_MAX) {
        return false;
    }
    *inode = (long long)st.st_ino;
    return true;
}

enum record_verdict record_applies(const struct record *record, const char **device,
                                   char now[static PCIE_TEXT_SIZE])
{
    *device = nullptr;
    now[0] = '\0';

    // A replug brings the GPU back in a new sysfs folder, with a new inode number, and with
    // Link Control 2 as it starts out: no lock.
    long long inode = 0;
    if (!record_inode(record->gpu, &inode) || inode != record->inode) {
        return RECORD_GPU_CHANGED;
    }

    // In the order the lock was written: the port, then the GPU
    const struct {
        const char *address;
        uint32_t written;
    } locked[] = {
        { record->port, record->port_lnkctl2 },
        { record->gpu, record->gpu_lnkctl2 },
    };
    for (size_t i = 0; i < ARRAY_SIZE(locked); i++) {
        uint32_t value = 0;
        const enum pcie_status status =
            pcie_read(locked[i].address, PCIE_REG_LINK_CONTROL_2, &value);
        if (status != PCIE_OK
            || (value & PCIE_LINK_CONTROL_2_LOCK)
                   != (locked[i].written & PCIE_LINK_CONTROL_2_LOCK)) {
            *device = locked[i].address;
            pcie_lnkctl2_words(now, status, value);
            return RECORD_LNKCTL2_CHANGED;
        }
    }
    return RECORD_APPLIES;
}

// ---- the clock record (since step 19)

// Takes MEMBER, the clock record's member WHICH, into TO, a struct clock_record. False if it
// isn't of its type and in its range.
[[nodiscard]] static bool take_clock(void *to, unsigned which, const struct json_member *member)
{
    struct clock_record *record = to;
    static_assert(sizeof record->text == sizeof member->string, "the text holds any string");
    const bool string = member->type == JSON_STRING;
    const char *text = member->string;
    long long number = 0;
    enum clocks clocks = CLOCKS_NONE;
    switch ((enum clock_member)which) {
    case CLOCK_MEMBER_V:
        return take_int(member, EGPUCTL_INTERFACE_VERSION, EGPUCTL_INTERFACE_VERSION, &number);
    case CLOCK_MEMBER_VERSION:
        return string && is_printable(text) && copy(record->version, sizeof record->version, text);
    case CLOCK_MEMBER_TIME:
        return take_int(member, 0, LLONG_MAX, &record->time);
    case CLOCK_MEMBER_UPTIME:
        return take_int(member, 0, LLONG_MAX, &record->uptime);
    case CLOCK_MEMBER_GPU:
        return string && args_is_pci_address(text) && copy(record->gpu, sizeof record->gpu, text);
    case CLOCK_MEMBER_INODE:
        return take_int(member, 0, LLONG_MAX, &record->inode);
    case CLOCK_MEMBER_CLOCKS:
        // clock's CLOCKS: low or none, never v4's p0
        return string && args_parse_clocks(text, &clocks) && clocks != CLOCKS_P0
               && copy(record->clocks, sizeof record->clocks, text);
    case CLOCK_MEMBER_MEMORY:
        if (!take_int(member, 1, NVIDIA_CLOCK_MAX, &number)) {
            return false;
        }
        record->memory = (unsigned)number;
        return true;
    case CLOCK_MEMBER_GRAPHICS:
        if (!take_int(member, 1, NVIDIA_CLOCK_MAX, &number)) {
            return false;
        }
        record->graphics = (unsigned)number;
        return true;
    case CLOCK_MEMBER_OK:
        return take_bool(member, &record->ok);
    case CLOCK_MEMBER_CODE:
        return string && is_code(text) && copy(record->code, sizeof record->code, text);
    case CLOCK_MEMBER_TEXT:
        return take_text(member, record->text);
    }
    return false;   // not reached: -Wswitch makes sure every member is taken above
}

// clock_record_parse(), but RECORD may be left half filled when it fails
[[nodiscard]] static bool parse_clock_record(const char *text, struct clock_record *record)
{
    unsigned seen = 0;
    if (!read_members(text, clock_member_names, ARRAY_SIZE(clock_member_names), take_clock,
                      record, &seen)
        || (seen & CLOCK_ALWAYS) != CLOCK_ALWAYS) {
        return false;
    }
    // memory and graphics, together, exactly for low; ok exactly when the code is "done"
    const bool low = strcmp(record->clocks, args_clocks_name(CLOCKS_LOW)) == 0;
    if ((seen & CLOCK_PAIR) != (low ? CLOCK_PAIR : 0)
        || record->ok != (strcmp(record->code, result_name(RESULT_DONE)) == 0)) {
        return false;
    }
    clean_text(record->text);
    return true;
}

bool clock_record_parse(const char *text, struct clock_record *record)
{
    *record = (struct clock_record){};
    if (!parse_clock_record(text, record)) {
        *record = (struct clock_record){};
        return false;
    }
    return true;
}

bool clock_record_format(const struct clock_record *record, struct json *json)
{
    json_begin(json);
    json_add_int(json, clock_member_names[CLOCK_MEMBER_V], EGPUCTL_INTERFACE_VERSION);
    json_add_string(json, clock_member_names[CLOCK_MEMBER_VERSION], record->version);
    json_add_int(json, clock_member_names[CLOCK_MEMBER_TIME], record->time);
    json_add_int(json, clock_member_names[CLOCK_MEMBER_UPTIME], record->uptime);
    json_add_string(json, clock_member_names[CLOCK_MEMBER_GPU], record->gpu);
    json_add_int(json, clock_member_names[CLOCK_MEMBER_INODE], record->inode);
    json_add_string(json, clock_member_names[CLOCK_MEMBER_CLOCKS], record->clocks);
    if (strcmp(record->clocks, args_clocks_name(CLOCKS_LOW)) == 0) {
        json_add_int(json, clock_member_names[CLOCK_MEMBER_MEMORY], record->memory);
        json_add_int(json, clock_member_names[CLOCK_MEMBER_GRAPHICS], record->graphics);
    }
    json_add_bool(json, clock_member_names[CLOCK_MEMBER_OK], record->ok);
    json_add_string(json, clock_member_names[CLOCK_MEMBER_CODE], record->code);
    json_add_string(json, clock_member_names[CLOCK_MEMBER_TEXT], record->text);
    return json_end(json);
}

int clock_record_write(const struct clock_record *record)
{
    static struct json json;   // static: it's 16 KB
    if (!clock_record_format(record, &json)) {
        return EOVERFLOW;   // not reached: every record fits (see above)
    }
    return write_file(CLOCK_RECORD_FILE, &json);
}

enum record_status clock_record_read(struct clock_record *record)
{
    static char text[JSON_SIZE + 1];   // static: it's 16 KB
    enum record_status status = read_file(CLOCK_RECORD_FILE, text);
    if (status == RECORD_READ && !clock_record_parse(text, record)) {
        status = RECORD_UNREADABLE;
    }
    if (status != RECORD_READ) {
        *record = (struct clock_record){};
    }
    return status;
}
