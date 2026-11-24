// record.c - the lock record. See record.h.

#include "record.h"

#include <errno.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>

#include "files.h"
#include "output.h"
#include "pcie_regs.h"
#include "sysfs.h"

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

static constexpr char DEVICES[] = "/sys/bus/pci/devices";

// The record's members, by their names in it. Unsigned, as each is a bit below.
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
};
static_assert(ARRAY_SIZE(member_names) == MEMBER_GPU_LNKCTL2 + 1, "a name for every member");

// A record's line always fits: its text, the longest string in it, even if every byte of it
// took an escape of 6, with room to spare for the rest
static_assert(JSON_SIZE >= 6 * JSON_STRING_SIZE + 1024, "a record must always fit its line");

// Members as bits, so the parser can tell which it has seen
#define BIT(member) (1u << (member))

// What every record has, then what it has once the run found the GPU, and once it wrote the lock
static constexpr unsigned ALWAYS = BIT(MEMBER_V) | BIT(MEMBER_VERSION) | BIT(MEMBER_TIME)
                                   | BIT(MEMBER_UPTIME) | BIT(MEMBER_GEN) | BIT(MEMBER_CLOCKS)
                                   | BIT(MEMBER_OK) | BIT(MEMBER_CODE) | BIT(MEMBER_TEXT);
static constexpr unsigned GPU_MEMBERS = BIT(MEMBER_GPU) | BIT(MEMBER_INODE) | BIT(MEMBER_PORT);
static constexpr unsigned LNKCTL2_MEMBERS = BIT(MEMBER_PORT_LNKCTL2) | BIT(MEMBER_GPU_LNKCTL2);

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

// Takes MEMBER, the record's member WHICH, into RECORD. False if it isn't of its type and in
// its range.
[[nodiscard]] static bool take(struct record *record, enum member which,
                               const struct json_member *member)
{
    static_assert(sizeof record->text == sizeof member->string, "the text holds any string");
    const bool string = member->type == JSON_STRING;
    const char *text = member->string;
    long long number = 0;
    enum clocks clocks = CLOCKS_NONE;
    switch (which) {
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
        if (member->type != JSON_BOOL) {
            return false;
        }
        record->ok = member->flag;
        return true;
    case MEMBER_CODE:
        return string && is_code(text) && copy(record->code, sizeof record->code, text);
    case MEMBER_TEXT:
        if (!string) {
            return false;
        }
        memcpy(record->text, text, strlen(text) + 1);   // fits: the same size
        return true;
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
    }
    return false;   // not reached: -Wswitch makes sure every member is taken above
}

// record_parse(), but RECORD may be left half filled when it fails
[[nodiscard]] static bool parse(const char *text, struct record *record)
{
    struct json_reader reader;
    struct json_member member;
    json_read_begin(&reader, text);
    unsigned seen = 0;
    enum json_read got = JSON_READ_MEMBER;
    for (;;) {
        got = json_read_member(&reader, &member);
        if (got != JSON_READ_MEMBER) {
            break;
        }
        size_t which = 0;
        while (which < ARRAY_SIZE(member_names) && strcmp(member.name, member_names[which]) != 0) {
            which++;
        }
        if (which == ARRAY_SIZE(member_names)) {
            continue;   // one that a later egpuctl added
        }
        if ((seen & BIT(which)) != 0 || !take(record, (enum member)which, &member)) {
            return false;
        }
        seen |= BIT(which);
    }
    if (got != JSON_READ_END || (seen & ALWAYS) != ALWAYS) {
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

    // status shows the text, so no control code in it may reach the terminal.
    for (char *p = record->text; *p != '\0'; p++) {
        if ((*p < 0x20 && *p != '\n') || *p == 0x7f) {
            *p = '?';
        }
    }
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
    json_add_int(json, member_names[MEMBER_GEN], record->gen);
    json_add_string(json, member_names[MEMBER_CLOCKS], record->clocks);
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
    // Static: each is 16 KB
    static struct json json;
    static char line[JSON_SIZE + 1];
    if (!record_format(record, &json)) {
        return EOVERFLOW;   // not reached: every record fits (see above)
    }
    memcpy(line, json.text, json.length);
    line[json.length] = '\n';
    return files_write(RECORD_FILE, line, json.length + 1, &FILES_NEW);
}

enum record_status record_read(struct record *record)
{
    // A record's line, which json.c builds in JSON_SIZE bytes with its NUL, and its line break
    static char text[JSON_SIZE + 1];
    switch (sysfs_read(RECORD_FILE, text, sizeof text)) {
    case SYSFS_OK:
        return record_parse(text, record) ? RECORD_READ : RECORD_UNREADABLE;
    case SYSFS_MISSING:
        *record = (struct record){};
        return RECORD_MISSING;
    case SYSFS_UNREADABLE:
    case SYSFS_TOO_LONG:
    case SYSFS_MALFORMED:
        break;
    }
    *record = (struct record){};
    return RECORD_UNREADABLE;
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
