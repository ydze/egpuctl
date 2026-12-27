/**
 * @file record.h
 * @brief The lock record and the clock record in /run/egpuctl: what the last link and clock
 * commands in this boot did.
 *
 * @details The lock record, /run/egpuctl/state.json, says what the last link --lock in this boot
 * did, or the last link --unlock; the clock record, /run/egpuctl/clocks.json, what the last clock
 * --lock or clock --unlock set. Each is one JSON object on one line, as json.c writes it, owned by
 * root and readable by all, as below. link --lock writes its record at its end, success or
 * failure, once it has got to step 1; link --unlock writes it once it has unlocked the link; clock
 * at its end, success or failure, once it has asked nvidia-smi to change a clock. A run that stops
 * before then leaves the record as it was, and has changed nothing, unless it is an unlock that got
 * to the port alone and couldn't put it back. A run that a signal ends, such as SIGKILL, or Ctrl+C
 * where link --lock doesn't hold it, leaves the record as it was too, whatever it had changed.
 * status reads both and checks that they still apply, and the tray reads them too. /run is emptied
 * at every boot, so a record is always of this boot. The records are needed so that status and the
 * tray can tell what was done to the link and the clocks in this boot, and whether it still holds.
 *
 * @par The lock record of link --lock
 * @verbatim
 *   {"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0",
 *    "inode":9813,"port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
 *    "text":"Setup finished: Gen4 lock, clocks=none","port_lnkctl2":36,"gpu_lnkctl2":36}
 *
 *   v, version       the interface version, and egpuctl's
 *   time, uptime     when the run ended: Unix time, for the tray; seconds since boot, for status
 *   gpu, inode       the GPU, and the inode number of its sysfs folder, which a replug changes
 *   port             the port above the GPU, which the lock sets too
 *   gen, clocks      the run's GEN; "none", as the lock leaves the clocks at the driver's defaults
 *   ok, code, text   the run's result, as its result line gives it
 *   port_lnkctl2,    Link Control 2 of the port and of the GPU, as the run wrote it
 *   gpu_lnkctl2
 * @endverbatim
 * gpu, inode and port are there once the run has found the GPU; port_lnkctl2 and gpu_lnkctl2
 * once it has written the lock. A run that succeeded has them all.
 *
 * @par The lock record of link --unlock
 * @verbatim
 *   {"v":1,"version":"1.0.0-dev","time":1795433400,"uptime":1903,"gpu":"0000:03:00.0",
 *    "inode":9813,"port":"0000:02:00.0","action":"unlock","ok":true,"code":"done",
 *    "text":"Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0",
 *    "port_lnkctl2":4,"gpu_lnkctl2":5}
 *
 *   action           "unlock"; a lock's record is one without it, or with "lock"
 *   port_lnkctl2,    Link Control 2 as the unlock wrote it
 *   gpu_lnkctl2
 * @endverbatim
 * An unlock's record has every member but gen and clocks, and its ok is always true: only an
 * unlock that succeeded writes it.
 *
 * @par The clock record
 * @verbatim
 *   {"v":1,"version":"1.0.0-dev","time":1795433115,"uptime":1618,"gpu":"0000:03:00.0",
 *    "inode":9813,"clocks":"low","memory":405,"graphics":180,"ok":true,"code":"done",
 *    "text":"Clocks locked low: memory 405 MHz, graphics 180 MHz"}
 *
 *   v, version, time,   as in the lock record, for the clock command
 *   uptime, gpu, inode
 *   clocks              its CLOCKS: "low", or "none" for clock --lock none and clock --unlock
 *   memory, graphics    for low, and only for low: the clocks it locked, or was to lock, in MHz
 *   ok, code, text      its result, as its result line gives it
 * @endverbatim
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

/** @brief The lock record, with the members record.h lists. */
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
 * @details Only a regular file is read, not a link, and only a record that record_parse() takes.
 * It is needed so that status can say what the last link command did. It is used by status.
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
 * @details Every member must be there where record.h says so, of its type and in its range, and
 * only once. Members it doesn't know are passed over, so a later egpuctl with the same
 * interface can add some. It is needed so that status acts only on a record it understands. It is
 * used by record_read(), and by the unit tests and the fuzzer, which give it any text.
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
 * @details The members come in the order record.h shows, with "v" this egpuctl's interface
 * version, those of has_gpu and has_lnkctl2 only if they are set, and for an unlock "action" in
 * place of gen and clocks. It is needed so that the record has one form, which record_parse()
 * reads. It is used by record_write(), and by the unit tests and the fuzzer.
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
 * @details Checks the GPU's sysfs inode first, as a replug brings the GPU back in a new folder, its
 * registers at their defaults, then Link Control 2 of the port and the GPU under the lock's mask,
 * in the order the lock was written. It is needed because a recorded lock can have been lost since,
 * by a replug, a reset or the driver. It is used by status, for the record of a lock that
 * succeeded.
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

/** @brief The clock record, with the members record.h lists. */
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
 * @details Only a regular file is read, not a link, and only a record that clock_record_parse()
 * takes. It is needed so that status can say what the last clock command did. It is used by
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
 * @details Every member must be there, of its type and in its range, and only once; memory and
 * graphics exactly when clocks is "low", from 1 to NVIDIA_CLOCK_MAX; ok exactly when code is
 * "done". Members it doesn't know are passed over. It is needed so that status acts only on a
 * record it understands. It is used by clock_record_read(), and by the unit tests and the fuzzer.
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
 * @details The members come in the order record.h shows, with memory and graphics only for low.
 * It is needed so that the record has one form, which clock_record_parse() reads. It is used by
 * clock_record_write(), and by the unit tests and the fuzzer.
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
