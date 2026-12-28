/**
 * @file record.h
 * @brief The lock record and the clock record in /run/egpuctl: what the last link and clock
 * commands in this boot did.
 *
 * @details The lock record, /run/egpuctl/state.json, says what the last link --lock in this boot
 * did, or the last link --unlock; the clock record, /run/egpuctl/clocks.json, what the last clock
 * --lock or clock --unlock set. What they hold and how they are read is in
 * docs/interface/lock-record.md and docs/interface/clock-record.md; when each is written, in
 * docs/commands/lock-record.md, docs/commands/unlock.md and docs/commands/clock.md. The records are
 * needed so that status and the tray can tell what was done to the link and the clocks in this
 * boot, and whether it still holds. They are written at the end of link --lock, link --unlock and
 * clock, and read by status and the tray.
 *
 * @see record.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_RECORD_H
#define EGPUCTL_RECORD_H

#include <stdint.h>

// For PCI_ADDRESS_SIZE.
#include "args.h"
// For JSON_STRING_SIZE.
#include "json.h"
// For PCIE_TEXT_SIZE.
#include "pcie.h"

/** @brief The lock record's file. */
constexpr char RECORD_FILE[] = "/run/egpuctl/state.json";

/** @brief The clock record's file. */
constexpr char CLOCK_RECORD_FILE[] = "/run/egpuctl/clocks.json";

/** @brief Size of the longest version, clocks and code kept, each with its NUL. */
constexpr size_t RECORD_WORD_SIZE = 32;

/** @brief The lock record, member by member (docs/interface/lock-record.md). */
struct record {
    /** egpuctl's version. */
    char version[RECORD_WORD_SIZE];
    /** When the run ended, in Unix time. */
    long long time;
    /** When the run ended, in seconds since boot. */
    long long uptime;
    /** Whether gpu, inode and port are there. */
    bool has_gpu;
    /** The GPU's PCI address. */
    char gpu[PCI_ADDRESS_SIZE];
    /** The inode number of the GPU's sysfs folder. */
    long long inode;
    /** The PCI address of the port above the GPU. */
    char port[PCI_ADDRESS_SIZE];
    /** Whether it is a record of link --unlock, which has neither gen nor clocks. */
    bool unlock;
    /** The run's GEN. */
    unsigned gen;
    /** "none", as the lock leaves the clocks at the driver's defaults. */
    char clocks[RECORD_WORD_SIZE];
    /** Whether the run succeeded. */
    bool ok;
    /** Its result code, such as "done". */
    char code[RECORD_WORD_SIZE];
    /** Its result's text; every control code in it but the line break is a '?'. */
    char text[JSON_STRING_SIZE];
    /** Whether port_lnkctl2 and gpu_lnkctl2 are there. */
    bool has_lnkctl2;
    /** Link Control 2 of the port, as the run wrote it. */
    uint32_t port_lnkctl2;
    /** Link Control 2 of the GPU, as the run wrote it. */
    uint32_t gpu_lnkctl2;
};

/** @brief How reading a record ended. */
enum record_status {
    /** There is none: no run in this boot recorded one. */
    RECORD_MISSING,
    /** A file that isn't a record this egpuctl reads. */
    RECORD_UNREADABLE,
    /** The record was read. */
    RECORD_READ,
};

/**
 * @brief Reads RECORD_FILE into @p record.
 *
 * @details It is needed so that status can say what the last link command did. It is used by
 * status.
 *
 * @param[out] record  Receives the record; empty unless it was read.
 *
 * @retval RECORD_MISSING     There is no record.
 * @retval RECORD_UNREADABLE  There is a file, but not one this egpuctl reads.
 * @retval RECORD_READ        The record is in @p record.
 */
[[nodiscard]] enum record_status record_read(struct record *record);

/**
 * @brief Reads @p text, a record's line, into @p record.
 *
 * @details Takes only what docs/interface/lock-record.md says a record is. It is needed so that
 * status acts only on a record it understands. It is used by record_read(), and is apart from it so
 * that the tests can give it any text.
 *
 * @param[in]  text    The record's line, NUL-terminated.
 * @param[out] record  Receives the record; empty when it fails.
 *
 * @retval true   The record is in @p record.
 * @retval false  @p text isn't a lock record.
 */
[[nodiscard]] bool record_parse(const char *text, struct record *record);

/**
 * @brief Writes @p record as its line into @p json.
 *
 * @details It is needed so that the record has one form, which record_parse() reads
 * (docs/interface/lock-record.md). It is used by record_write(), and is apart from it so that the
 * tests can have it write any record.
 *
 * @param[in]  record  The record.
 * @param[out] json    Receives its line.
 *
 * @retval true   The line is in @p json.
 * @retval false  It doesn't fit, which no record does: even a text made only of escapes fits.
 */
[[nodiscard]] bool record_format(const struct record *record, struct json *json);

/**
 * @brief Writes @p record as RECORD_FILE, whole (S6): its line and a line break, owned by root and
 * readable by all.
 *
 * @details It is needed so that status and the tray see what the run did. It is used at the end
 * of link --lock, and by link --unlock once it has unlocked the link.
 *
 * @param[in] record  The record.
 *
 * @return 0, or an error number.
 *
 * @pre The caller holds the run lock (runlock.h), which has made the folder.
 */
[[nodiscard]] int record_write(const struct record *record);

/** @brief Whether the lock that a successful run recorded still applies. */
enum record_verdict {
    /** The same GPU, and Link Control 2 holds what the run wrote. */
    RECORD_APPLIES,
    /** The GPU went away, or came back with a new sysfs inode. */
    RECORD_GPU_CHANGED,
    /**
     * The same GPU, but Link Control 2 of the port or the GPU no longer holds the lock, as after a
     * reset or where the driver changed it, or can't be read.
     */
    RECORD_LNKCTL2_CHANGED,
};

/**
 * @brief Checks @p record, of a lock that succeeded, against the GPU and the registers now.
 *
 * @details The GPU must be the same one, and then Link Control 2 of the port and of the GPU, in
 * that order, must hold the lock (docs/interface/lock-record.md). It is needed because a recorded
 * lock can have been lost since, by a replug, a reset or the driver. It is used by status, for the
 * record of a lock that succeeded.
 *
 * @param[in]  record  The record, of a lock that succeeded.
 * @param[out] device  For RECORD_LNKCTL2_CHANGED, receives the record's port or GPU; nullptr
 *                     otherwise.
 * @param[out] now     For RECORD_LNKCTL2_CHANGED, receives what that device's Link Control 2
 *                     holds now, in pcie.c's words; empty otherwise.
 *
 * @return Whether the lock still applies, and if not, why.
 */
[[nodiscard]] enum record_verdict record_applies(const struct record *record, const char **device, char now[static PCIE_TEXT_SIZE]);

/**
 * @brief Gives the inode number of the sysfs folder of the device at @p address.
 *
 * @details A replug brings a device back in a new folder, with a new inode number, so the number
 * tells the same device from one that came back. It is needed for the records, which keep it for
 * the GPU, and to check that the target is still the same GPU before a write (H1). It is used in
 * the checks of link --lock, link --unlock and clock, each time link checks the target again, and
 * when status checks a record.
 *
 * @param[in]  address  The device's PCI address.
 * @param[out] inode    Receives the inode number; set only on success.
 *
 * @retval true   The number is in @p inode.
 * @retval false  There is no such device.
 */
[[nodiscard]] bool record_inode(const char address[static PCI_ADDRESS_SIZE], long long *inode);

// ---- The clock record.

/** @brief The clock record, member by member (docs/interface/clock-record.md). */
struct clock_record {
    /** egpuctl's version. */
    char version[RECORD_WORD_SIZE];
    /** When the command ended, in Unix time. */
    long long time;
    /** When the command ended, in seconds since boot. */
    long long uptime;
    /** The GPU's PCI address. */
    char gpu[PCI_ADDRESS_SIZE];
    /** The inode number of the GPU's sysfs folder. */
    long long inode;
    /** The command's CLOCKS: "low" or "none". */
    char clocks[RECORD_WORD_SIZE];
    /** The memory clock in MHz, for low; 0 for none. */
    unsigned memory;
    /** The graphics clock in MHz, for low; 0 for none. */
    unsigned graphics;
    /** Whether the command succeeded. */
    bool ok;
    /** Its result code, such as "done". */
    char code[RECORD_WORD_SIZE];
    /** Its result's text; every control code in it but the line break is a '?'. */
    char text[JSON_STRING_SIZE];
};

/**
 * @brief Reads CLOCK_RECORD_FILE into @p record, as record_read() does for the lock record.
 *
 * @details It is needed so that status can say what the last clock command did. It is used by
 * status.
 *
 * @param[out] record  Receives the record; empty unless it was read.
 *
 * @retval RECORD_MISSING     There is no record.
 * @retval RECORD_UNREADABLE  There is a file, but not one this egpuctl reads.
 * @retval RECORD_READ        The record is in @p record.
 */
[[nodiscard]] enum record_status clock_record_read(struct clock_record *record);

/**
 * @brief Reads @p text, a clock record's line, into @p record, as record_parse() does for the lock
 * record.
 *
 * @details Takes only what docs/interface/clock-record.md says a record is. It is needed so that
 * status acts only on a record it understands. It is used by clock_record_read(), and is apart from
 * it so that the tests can give it any text.
 *
 * @param[in]  text    The record's line, NUL-terminated.
 * @param[out] record  Receives the record; empty when it fails.
 *
 * @retval true   The record is in @p record.
 * @retval false  @p text isn't a clock record.
 */
[[nodiscard]] bool clock_record_parse(const char *text, struct clock_record *record);

/**
 * @brief Writes @p record as its line into @p json, as record_format() does for the lock record.
 *
 * @details It is needed so that the record has one form, which clock_record_parse() reads
 * (docs/interface/clock-record.md). It is used by clock_record_write(), and is apart from it so
 * that the tests can have it write any record.
 *
 * @param[in]  record  The record.
 * @param[out] json    Receives its line.
 *
 * @retval true   The line is in @p json.
 * @retval false  It doesn't fit, which no record does.
 */
[[nodiscard]] bool clock_record_format(const struct clock_record *record, struct json *json);

/**
 * @brief Writes @p record as CLOCK_RECORD_FILE, whole (S6), as record_write() does for the lock
 * record.
 *
 * @details It is needed so that status and the tray see what the clock command set. It is used at
 * the end of clock --lock and clock --unlock, once they have asked nvidia-smi to change a clock.
 *
 * @param[in] record  The record.
 *
 * @return 0, or an error number.
 *
 * @pre The caller holds the run lock (runlock.h), which has made the folder.
 */
[[nodiscard]] int clock_record_write(const struct clock_record *record);

#endif
