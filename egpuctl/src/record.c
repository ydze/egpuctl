/**
 * @file record.c
 * @brief Implementation of record.h: the lock record and the clock record, read strictly and
 * written whole.
 *
 * @details Implements record.h. A record's line is read member by member with json.c's reader;
 * each member the record knows is checked for its type and range as it is taken, the members
 * seen are kept as bits, and the record is taken only if the members that must come together do.
 * A record is written whole through files.c. Reading strictly is needed because status acts on
 * the record, and the tray shows it: a file that isn't quite a record must read as unreadable,
 * never as half a record. It runs when status reads the records, when link --lock, link --unlock
 * and clock write theirs, and when these check the GPU's sysfs inode (H1).
 *
 * @see record.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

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

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/** @brief The folder of the PCI devices' links in sysfs. */
static constexpr char DEVICES[] = "/sys/bus/pci/devices";

/** @brief The lock record's members, by their names in it; unsigned, as each is a bit below. */
enum member : unsigned {
    /** "v": the interface version. */
    MEMBER_V,
    /** "version": egpuctl's version. */
    MEMBER_VERSION,
    /** "time": when the run ended, in Unix time. */
    MEMBER_TIME,
    /** "uptime": when the run ended, in seconds since boot. */
    MEMBER_UPTIME,
    /** "gpu": the GPU. */
    MEMBER_GPU,
    /** "inode": the inode number of the GPU's sysfs folder. */
    MEMBER_INODE,
    /** "port": the port above the GPU. */
    MEMBER_PORT,
    /** "gen": the run's GEN. */
    MEMBER_GEN,
    /** "clocks": none, as the lock leaves them at the driver's defaults. */
    MEMBER_CLOCKS,
    /** "ok": whether the run succeeded. */
    MEMBER_OK,
    /** "code": its result code. */
    MEMBER_CODE,
    /** "text": its result's text. */
    MEMBER_TEXT,
    /** "port_lnkctl2": the port's Link Control 2, as written. */
    MEMBER_PORT_LNKCTL2,
    /** "gpu_lnkctl2": the GPU's Link Control 2, as written. */
    MEMBER_GPU_LNKCTL2,
    /** "action": lock or unlock; it comes after port in the line. */
    MEMBER_ACTION,
};

/** @brief The lock record's member names, by enum member. */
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

/** @brief The lock record's action for link --lock, which the record may leave out. */
static constexpr char ACTION_LOCK_WORD[] = "lock";

/** @brief The lock record's action for link --unlock. */
static constexpr char ACTION_UNLOCK_WORD[] = "unlock";

/** @brief The clock record's members, by their names in it; unsigned, as each is a bit below. */
enum clock_member : unsigned {
    /** "v": the interface version. */
    CLOCK_MEMBER_V,
    /** "version": egpuctl's version. */
    CLOCK_MEMBER_VERSION,
    /** "time": when the command ended, in Unix time. */
    CLOCK_MEMBER_TIME,
    /** "uptime": when the command ended, in seconds since boot. */
    CLOCK_MEMBER_UPTIME,
    /** "gpu": the GPU. */
    CLOCK_MEMBER_GPU,
    /** "inode": the inode number of the GPU's sysfs folder. */
    CLOCK_MEMBER_INODE,
    /** "clocks": the command's CLOCKS. */
    CLOCK_MEMBER_CLOCKS,
    /** "memory": the memory clock, for low. */
    CLOCK_MEMBER_MEMORY,
    /** "graphics": the graphics clock, for low. */
    CLOCK_MEMBER_GRAPHICS,
    /** "ok": whether the command succeeded. */
    CLOCK_MEMBER_OK,
    /** "code": its result code. */
    CLOCK_MEMBER_CODE,
    /** "text": its result's text. */
    CLOCK_MEMBER_TEXT,
};

/** @brief The clock record's member names, by enum clock_member. */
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

// A record's line always fits: there is room for its text, the longest string in it, even if every
// byte of it takes an escape of 6 characters, and for the rest.
static_assert(JSON_SIZE >= 6 * JSON_STRING_SIZE + 1024, "a record must always fit its line");

/** @brief A member as a bit, so the parser can tell which it has seen. */
#define BIT(member) (1u << (member))

/** @brief The members every lock record has. */
static constexpr unsigned ALWAYS = BIT(MEMBER_V) | BIT(MEMBER_VERSION) | BIT(MEMBER_TIME) | BIT(MEMBER_UPTIME) | BIT(MEMBER_OK) | BIT(MEMBER_CODE) | BIT(MEMBER_TEXT);

/** @brief The members a lock's record has and an unlock's doesn't. */
static constexpr unsigned LOCK_MEMBERS = BIT(MEMBER_GEN) | BIT(MEMBER_CLOCKS);

/** @brief The members a record has once the run found the GPU. */
static constexpr unsigned GPU_MEMBERS = BIT(MEMBER_GPU) | BIT(MEMBER_INODE) | BIT(MEMBER_PORT);

/** @brief The members a record has once the run wrote Link Control 2. */
static constexpr unsigned LNKCTL2_MEMBERS = BIT(MEMBER_PORT_LNKCTL2) | BIT(MEMBER_GPU_LNKCTL2);

/** @brief The members every clock record has. */
static constexpr unsigned CLOCK_ALWAYS = BIT(CLOCK_MEMBER_V) | BIT(CLOCK_MEMBER_VERSION) | BIT(CLOCK_MEMBER_TIME) | BIT(CLOCK_MEMBER_UPTIME) | BIT(CLOCK_MEMBER_GPU) | BIT(CLOCK_MEMBER_INODE) | BIT(CLOCK_MEMBER_CLOCKS) | BIT(CLOCK_MEMBER_OK) | BIT(CLOCK_MEMBER_CODE) | BIT(CLOCK_MEMBER_TEXT);

/** @brief The members a clock record has for low. */
static constexpr unsigned CLOCK_PAIR = BIT(CLOCK_MEMBER_MEMORY) | BIT(CLOCK_MEMBER_GRAPHICS);

/**
 * @brief Tells whether @p text is only printable ASCII.
 *
 * @details It is needed because egpuctl's version is printable ASCII, so any other text means that
 * the line isn't a record. It is used for the version member of both records.
 *
 * @param[in] text  The text, NUL-terminated.
 *
 * @retval true   Every byte is printable ASCII.
 * @retval false  One isn't.
 */
[[nodiscard]] static bool is_printable(const char *text)
{
    for (const char *p = text; *p != '\0'; p++) {
        if (*p < 0x20 || *p > 0x7e) {
            return false;
        }
    }
    return true;
}

/**
 * @brief Tells whether @p text has a result code's form, such as "gpu-lost-after-retrain".
 *
 * @details A code is lowercase letters and hyphens. It is needed so that the tray, which reads
 * the code, gets one of that form. It is used for the code member of both records.
 *
 * @param[in] text  The text, NUL-terminated.
 *
 * @retval true   It has a code's form.
 * @retval false  It doesn't have it.
 */
[[nodiscard]] static bool is_code(const char *text)
{
    for (const char *p = text; *p != '\0'; p++) {
        if ((*p < 'a' || *p > 'z') && *p != '-') {
            return false;
        }
    }
    return true;
}

/**
 * @brief Copies @p text, which mustn't be empty, into a buffer of @p size bytes.
 *
 * @details It is needed so that a word too long for its member is an error, never cut (C2). It is
 * used for every string member but text and action.
 *
 * @param[out] to    Receives the text; set only on success.
 * @param[in]  size  The size of @p to.
 * @param[in]  text  The text, NUL-terminated.
 *
 * @retval true   The text is in @p to.
 * @retval false  It is empty, or doesn't fit.
 */
[[nodiscard]] static bool copy(char *to, size_t size, const char *text)
{
    const size_t length = strlen(text);
    if (length == 0 || length >= size) {
        return false;
    }
    memcpy(to, text, length + 1);
    return true;
}

/**
 * @brief Takes an integer member from @p min to @p max into @p value.
 *
 * @details It is needed for every number in a record. It is used for each integer member of both
 * records.
 *
 * @param[in]  member  The member, as json.c read it.
 * @param[in]  min     The lowest value taken.
 * @param[in]  max     The highest value taken.
 * @param[out] value   Receives the value; set only on success.
 *
 * @retval true   The value is in @p value.
 * @retval false  The member isn't an integer in the range.
 */
[[nodiscard]] static bool take_int(const struct json_member *member, long long min, long long max, long long *value)
{
    if (member->type != JSON_INT || member->number < min || member->number > max) {
        return false;
    }
    *value = member->number;
    return true;
}

/**
 * @brief Takes a text member, any string, into @p text.
 *
 * @details @p text has JSON_STRING_SIZE bytes, as any string read has, so it always fits. It is
 * needed for the result's text, which may be any message. It is used for the text member of both
 * records.
 *
 * @param[in]  member  The member, as json.c read it.
 * @param[out] text    Receives the string; set only on success.
 *
 * @retval true   The string is in @p text.
 * @retval false  The member isn't a string.
 */
[[nodiscard]] static bool take_text(const struct json_member *member, char text[static JSON_STRING_SIZE])
{
    if (member->type != JSON_STRING) {
        return false;
    }
    // It fits: the same size.
    memcpy(text, member->string, strlen(member->string) + 1);
    return true;
}

/**
 * @brief Takes a boolean member into @p flag.
 *
 * @details It is needed for ok. It is used for the ok member of both records.
 *
 * @param[in]  member  The member, as json.c read it.
 * @param[out] flag    Receives the value; set only on success.
 *
 * @retval true   The value is in @p flag.
 * @retval false  The member isn't a boolean.
 */
[[nodiscard]] static bool take_bool(const struct json_member *member, bool *flag)
{
    if (member->type != JSON_BOOL) {
        return false;
    }
    *flag = member->flag;
    return true;
}

/**
 * @brief Takes @p member, the lock record's member @p which, into @p to, a struct record.
 *
 * @details Checks each member for its type and range: an address for gpu and port, 1 to 4 for
 * gen, none for clocks, as the lock leaves them at the driver's defaults, a 16-bit value for each
 * Link Control 2, lock or unlock for action. It is needed so that only a record of the right form
 * is taken. It is given to read_members() by parse().
 *
 * @param[out] to      The struct record that receives the member.
 * @param[in]  which   The member, an enum member.
 * @param[in]  member  The member, as json.c read it.
 *
 * @retval true   The member is in the record.
 * @retval false  It isn't of its type or in its range.
 */
[[nodiscard]] static bool take_lock(void *to, unsigned which, const struct json_member *member)
{
    struct record *record = to;
    static_assert(sizeof record->text == sizeof member->string, "the text holds any string");
    const bool string = member->type == JSON_STRING;
    const char *text = member->string;
    long long number = 0;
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
        return string && args_is_pci_address(text) && copy(record->port, sizeof record->port, text);
    case MEMBER_GEN:
        if (!take_int(member, 1, 4, &number)) {
            return false;
        }
        record->gen = (unsigned)number;
        return true;
    case MEMBER_CLOCKS:
        return string && strcmp(text, args_clocks_name(CLOCKS_NONE)) == 0 && copy(record->clocks, sizeof record->clocks, text);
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
        if (!string || (strcmp(text, ACTION_LOCK_WORD) != 0 && strcmp(text, ACTION_UNLOCK_WORD) != 0)) {
            return false;
        }
        record->unlock = strcmp(text, ACTION_UNLOCK_WORD) == 0;
        return true;
    }
    // Not reached: -Wswitch makes sure every member is taken above.
    return false;
}

/**
 * @brief Reads @p text, one JSON object as json.c writes it, member by member.
 *
 * @details Each member named in @p names goes to @p take_member with its index, which takes it
 * into @p record, or refuses it. A member with another name is passed over, as a later egpuctl
 * with the same interface may add some. It is needed so that both records are read the same way.
 * It is used by parse() and parse_clock_record().
 *
 * @param[in]  text         The line, NUL-terminated.
 * @param[in]  names        The members' names, by index.
 * @param[in]  count        How many there are.
 * @param[in]  take_member  Takes a member into the record, or refuses it.
 * @param[out] record       The record, given to @p take_member.
 * @param[out] seen         Receives the members found, as bits.
 *
 * @retval true   @p text is one such object, and every member was taken.
 * @retval false  It isn't, a member named in @p names comes twice, or @p take_member refused one.
 */
[[nodiscard]] static bool read_members(const char *text, const char *const names[], size_t count, bool (*take_member)(void *record, unsigned which, const struct json_member *member), void *record, unsigned *seen)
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
        // One that a later egpuctl added.
        if (which == count) {
            continue;
        }
        if ((*seen & BIT(which)) != 0 || !take_member(record, which, &member)) {
            return false;
        }
        *seen |= BIT(which);
    }
    return got == JSON_READ_END;
}

/**
 * @brief Turns every control code in @p text but the line break into a '?'.
 *
 * @details status shows a record's text, so no control code in it may reach the terminal. It is
 * used last when either record is read.
 *
 * @param[in,out] text  The text, NUL-terminated.
 */
static void clean_text(char *text)
{
    for (char *p = text; *p != '\0'; p++) {
        if ((*p < 0x20 && *p != '\n') || *p == 0x7f) {
            *p = '?';
        }
    }
}

/**
 * @brief Reads @p text into @p record as record_parse() does, but may leave it half filled when
 * it fails.
 *
 * @details Reads the members, then checks those that must come together: every record's, the
 * GPU's, the two Link Control 2 values, which a run can only have written once it found the GPU,
 * and a lock's GEN and CLOCKS, which an unlock's record doesn't have. ok must be true exactly when
 * the code is "done", and a run that succeeded, a lock or an unlock, has written Link Control 2. It
 * is used by record_parse(), which empties the record when it fails.
 *
 * @param[in]  text    The record's line, NUL-terminated.
 * @param[out] record  Receives the record.
 *
 * @retval true   The record is in @p record.
 * @retval false  @p text isn't a lock record.
 */
[[nodiscard]] static bool parse(const char *text, struct record *record)
{
    unsigned seen = 0;
    if (!read_members(text, member_names, ARRAY_SIZE(member_names), take_lock, record, &seen) || (seen & ALWAYS) != ALWAYS) {
        return false;
    }

    // The GPU's members come together, and so do the two Link Control 2 values, which a run can
    // only have written once it found the GPU.
    const unsigned gpu = seen & GPU_MEMBERS;
    const unsigned lnkctl2 = seen & LNKCTL2_MEMBERS;
    if ((gpu != 0 && gpu != GPU_MEMBERS) || (lnkctl2 != 0 && lnkctl2 != LNKCTL2_MEMBERS) || (lnkctl2 != 0 && gpu == 0)) {
        return false;
    }
    record->has_gpu = gpu != 0;
    record->has_lnkctl2 = lnkctl2 != 0;

    // ok exactly when the code is "done", and a run that succeeded, a lock or an unlock, has
    // written Link Control 2.
    if (record->ok != (strcmp(record->code, result_name(RESULT_DONE)) == 0) || (record->ok && !record->has_lnkctl2)) {
        return false;
    }

    // A lock's record has its GEN and CLOCKS. An unlock's has neither, and is always of one that
    // succeeded.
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

/**
 * @brief Reads @p path, a record's file, into @p text.
 *
 * @details Only a regular file is read, not a link. @p text has the room for a record's line,
 * which json.c builds in JSON_SIZE bytes with its NUL, and its line break. It is needed so that
 * both records are read the same way. It is used by record_read() and clock_record_read().
 *
 * @param[in]  path  The record's file.
 * @param[out] text  Receives its line, without the line break.
 *
 * @retval RECORD_READ        The line is in @p text.
 * @retval RECORD_MISSING     There is no file.
 * @retval RECORD_UNREADABLE  There is one, but it isn't a regular file, can't be read, is too long
 *                            or holds a NUL.
 */
[[nodiscard]] static enum record_status read_file(const char *path, char text[static JSON_SIZE + 1])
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

/**
 * @brief Writes @p json's line, and a line break, as @p path, whole (S6), owned by root and
 * readable by all.
 *
 * @details It is needed so that both records are written the same way. It is used by
 * record_write() and clock_record_write().
 *
 * @param[in] path  The record's file.
 * @param[in] json  The record's line.
 *
 * @return 0, or an error number.
 */
[[nodiscard]] static int write_file(const char *path, const struct json *json)
{
    // Static, as it is 16 KB.
    static char line[JSON_SIZE + 1];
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
    // Static, as it is 16 KB.
    static struct json json;
    if (!record_format(record, &json)) {
        // Not reached: every record fits, as the static_assert above makes sure.
        return EOVERFLOW;
    }
    return write_file(RECORD_FILE, &json);
}

enum record_status record_read(struct record *record)
{
    // Static, as it is 16 KB.
    static char text[JSON_SIZE + 1];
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
    if (!args_is_pci_address(address) || !sysfs_path(path, "%s/%s", DEVICES, address) || stat(path, &st) != 0 || !S_ISDIR(st.st_mode) || st.st_ino > (unsigned long long)LLONG_MAX) {
        return false;
    }
    *inode = (long long)st.st_ino;
    return true;
}

enum record_verdict record_applies(const struct record *record, const char **device, char now[static PCIE_TEXT_SIZE])
{
    *device = nullptr;
    now[0] = '\0';

    // A replug brings the GPU back in a new sysfs folder, with a new inode number, and with its
    // registers at their defaults: no lock.
    long long inode = 0;
    if (!record_inode(record->gpu, &inode) || inode != record->inode) {
        return RECORD_GPU_CHANGED;
    }

    // In the order the lock was written: the port, then the GPU.
    const struct {
        const char *address;
        uint32_t written;
    } locked[] = {
        {
            .address = record->port,
            .written = record->port_lnkctl2,
        },
        {
            .address = record->gpu,
            .written = record->gpu_lnkctl2,
        },
    };
    for (size_t i = 0; i < ARRAY_SIZE(locked); i++) {
        uint32_t value = 0;
        const enum pcie_status status = pcie_read(locked[i].address, PCIE_REG_LINK_CONTROL_2, &value);
        if (status != PCIE_OK || (value & PCIE_LINK_CONTROL_2_LOCK) != (locked[i].written & PCIE_LINK_CONTROL_2_LOCK)) {
            *device = locked[i].address;
            pcie_lnkctl2_words(now, status, value);
            return RECORD_LNKCTL2_CHANGED;
        }
    }
    return RECORD_APPLIES;
}

// ---- The clock record.

/**
 * @brief Takes @p member, the clock record's member @p which, into @p to, a struct clock_record.
 *
 * @details Checks each member for its type and range: an address for gpu, low or none for clocks,
 * and 1 to NVIDIA_CLOCK_MAX for memory and graphics. It is needed so that only a record of the
 * right form is taken. It is given to read_members() by parse_clock_record().
 *
 * @param[out] to      The struct clock_record that receives the member.
 * @param[in]  which   The member, an enum clock_member.
 * @param[in]  member  The member, as json.c read it.
 *
 * @retval true   The member is in the record.
 * @retval false  It isn't of its type or in its range.
 */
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
        return string && args_parse_clocks(text, &clocks) && copy(record->clocks, sizeof record->clocks, text);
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
    // Not reached: -Wswitch makes sure every member is taken above.
    return false;
}

/**
 * @brief Reads @p text into @p record as clock_record_parse() does, but may leave it half filled
 * when it fails.
 *
 * @details Reads the members, then checks that every clock record's are there, that memory and
 * graphics come together exactly for low, and that ok is true exactly when the code is "done". It
 * is used by clock_record_parse(), which empties the record when it fails.
 *
 * @param[in]  text    The record's line, NUL-terminated.
 * @param[out] record  Receives the record.
 *
 * @retval true   The record is in @p record.
 * @retval false  @p text isn't a clock record.
 */
[[nodiscard]] static bool parse_clock_record(const char *text, struct clock_record *record)
{
    unsigned seen = 0;
    if (!read_members(text, clock_member_names, ARRAY_SIZE(clock_member_names), take_clock, record, &seen) || (seen & CLOCK_ALWAYS) != CLOCK_ALWAYS) {
        return false;
    }
    // memory and graphics, together, exactly for low; ok exactly when the code is "done".
    const bool low = strcmp(record->clocks, args_clocks_name(CLOCKS_LOW)) == 0;
    if ((seen & CLOCK_PAIR) != (low ? CLOCK_PAIR : 0) || record->ok != (strcmp(record->code, result_name(RESULT_DONE)) == 0)) {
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
    // Static, as it is 16 KB.
    static struct json json;
    if (!clock_record_format(record, &json)) {
        // Not reached: every record fits, as the static_assert above makes sure.
        return EOVERFLOW;
    }
    return write_file(CLOCK_RECORD_FILE, &json);
}

enum record_status clock_record_read(struct clock_record *record)
{
    // Static, as it is 16 KB.
    static char text[JSON_SIZE + 1];
    enum record_status status = read_file(CLOCK_RECORD_FILE, text);
    if (status == RECORD_READ && !clock_record_parse(text, record)) {
        status = RECORD_UNREADABLE;
    }
    if (status != RECORD_READ) {
        *record = (struct clock_record){};
    }
    return status;
}
