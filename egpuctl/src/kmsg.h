/**
 * @file kmsg.h
 * @brief The kernel log, read from /dev/kmsg as dmesg reads it.
 *
 * @details Finds the first record in the kernel log whose message holds a text, and tells when it
 * was logged, in whole seconds since boot. v4 learned when the NVIDIA driver had loaded from the
 * pipeline below, the whole seconds of the first line with that text; egpuctl reads the log
 * itself. It is needed so that, when link --lock finds the driver already loaded, its message can
 * say when it loaded, as v4's did, without running dmesg, grep and sed. It is used for that
 * message alone.
 *
 * @par v4's pipeline
 * v4 ran the pipeline below, then sed took the whole seconds from the time in brackets at the
 * start of the line it found:
 * @verbatim
 *   dmesg | grep -m1 -E 'NVRM: loading NVIDIA' | sed -nE ...
 * @endverbatim
 *
 * @par The records
 * /dev/kmsg gives the log one record per read(). A record is a line such as:
 * @verbatim
 *   6,1234,12345678,-;NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04 ...
 * @endverbatim
 * Its priority, sequence number, time in microseconds since boot and flags, and on some kernels
 * more fields after another comma; then after the ';' the message, in which the kernel writes
 * every byte that isn't printable as a backslash, an x and two hexadecimal digits. Lines that start
 * with a space follow it, the record's dictionary (" SUBSYSTEM=pci"); they aren't messages. The
 * tests' fake /dev/kmsg is a regular file of such lines, which a read() may split anywhere, so the
 * scanner takes the log in pieces of any size.
 *
 * @see kmsg.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_KMSG_H
#define EGPUCTL_KMSG_H

#include <stddef.h>

/**
 * @brief The longest line kept, with room to spare.
 *
 * @details The kernel's longest record, dictionary included, is 8 KiB (CONSOLE_EXT_LOG_MAX). A
 * longer line is no record, and is passed over.
 */
constexpr size_t KMSG_LINE_SIZE = 16384;

/** @brief A record's first line, as kmsg_parse_line() takes it apart. */
struct kmsg_record {
    /** When it was logged, in microseconds since boot. */
    unsigned long long microseconds;
    /** The message, in the line: message_length bytes, not NUL-terminated. */
    const char *message;
    /** The length of the message. */
    size_t message_length;
};

/**
 * @brief Takes @p line apart as a record's first line.
 *
 * @details Reads the priority, the sequence number and the time, each a decimal number followed by
 * a comma, then skips the flags and any more fields up to the first ';', where the message starts.
 * It is needed to find a record's time and message in a line of the log. It is used for every
 * line the scanner reads, and by the unit tests and the fuzzer, which give it any line.
 *
 * @param[in]  line    The line, without its line break; not NUL-terminated.
 * @param[in]  length  Its length in bytes.
 * @param[out] record  Receives the time and the message, which points into @p line; set only on
 *                     success.
 *
 * @retval true   The line is a record's first line.
 * @retval false  It isn't: a dictionary line, or anything else.
 */
[[nodiscard]] bool kmsg_parse_line(const char *line, size_t length, struct kmsg_record *record);

/** @brief A search for the first record whose message holds a text, in a log given in pieces. */
struct kmsg_scan {
    /** The text to look for, NUL-terminated. */
    const char *text;
    /** Its length. */
    size_t text_length;
    /** Whether a record with the text was found. */
    bool found;
    /** When that record was logged, in whole seconds since boot. */
    long long seconds;
    /** The length of the line so far. */
    size_t length;
    /** The line so far didn't fit, so it is passed over. */
    bool too_long;
    /** The line so far. */
    char line[KMSG_LINE_SIZE];
};

/**
 * @brief Begins a search for the first record whose message holds @p text.
 *
 * @details Resets @p scan and sets its text. It is needed because a scan keeps its state from one
 * piece of the log to the next. It is used before the first piece is fed.
 *
 * @param[out] scan  The search.
 * @param[in]  text  The text to look for, NUL-terminated; it must outlive the search.
 */
void kmsg_scan_begin(struct kmsg_scan *scan, const char *text);

/**
 * @brief Feeds the next @p length bytes of the log to the search.
 *
 * @details Gathers the bytes into lines, and looks at each line once it is whole; once a record
 * is found, the rest is ignored. It is needed because a read() may split the log anywhere, as the
 * tests' fake log is read. It is used for every piece of the log read.
 *
 * @param[in,out] scan    The search.
 * @param[in]     data    The bytes; not NUL-terminated.
 * @param[in]     length  How many there are.
 */
void kmsg_scan_feed(struct kmsg_scan *scan, const char *data, size_t length);

/**
 * @brief Ends the search: the log has ended.
 *
 * @details Looks at a last line without a line break too, as grep counts it. It is needed so
 * that a log that ends without a line break is read whole. It is used after the last piece.
 *
 * @param[in,out] scan  The search.
 */
void kmsg_scan_end(struct kmsg_scan *scan);

/**
 * @brief Finds the first record in /dev/kmsg whose message holds @p text, and when it was logged.
 *
 * @details Reads the log from its start, as dmesg does, without waiting for more at its end. It is
 * needed so that link --lock can say when the driver loaded, as v4 did. It is used when link
 * --lock finds the driver already loaded.
 *
 * @param[in]  text     The text to look for, NUL-terminated.
 * @param[out] seconds  Receives when the record was logged, in whole seconds since boot, as dmesg
 *                      shows it; 0 if none was found.
 *
 * @retval true   A record holds @p text.
 * @retval false  None does, or the log can't be read.
 */
[[nodiscard]] bool kmsg_find(const char *text, long long *seconds);

#endif
