/**
 * @file test_kmsg.c
 * @brief Unit test of kmsg.c: a record's first line taken apart, and the scanner fed the log in
 * every way a read() could split it.
 *
 * @details Gives kmsg_parse_line() records' first lines as the kernel writes them, with a caller
 * field, a continuation, an empty message, NUL bytes and the largest time, and lines it must
 * refuse; then feeds the scanner logs in pieces of every size and split at every byte, and a log
 * with a line longer than any record in pieces of a few sizes and split around its line breaks.
 * The scanner must find the first record whose message has the text, in whole seconds, and never
 * the text in a dictionary line, in a line that isn't a record or across two lines. It is needed
 * because link --lock tells the user from this time when the driver loaded, and the kernel's log
 * reaches egpuctl in reads of any size, which can split a line anywhere. It runs as CTest's
 * test kmsg; the check lock reads a fake /dev/kmsg through the real path.
 *
 * @see kmsg.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <limits.h>
#include <stdio.h>
#include <string.h>

#include "check.h"
#include "kmsg.h"

/** @brief The scanner; static, as it keeps a line of KMSG_LINE_SIZE bytes. */
static struct kmsg_scan scan;

/**
 * @brief Tells whether @p line is a record's first line, of @p microseconds and @p message.
 *
 * @details It is needed so that each line that must be taken apart is one line of the test. It is
 * used through PARSES().
 *
 * @param[in] line          The line, without its line break.
 * @param[in] length        Its length in bytes.
 * @param[in] microseconds  The time it must give.
 * @param[in] message       The message it must give.
 *
 * @retval true   kmsg_parse_line() took it apart that way.
 * @retval false  It refused it, or gave something else.
 */
static bool parses(const char *line, size_t length, unsigned long long microseconds, const char *message)
{
    struct kmsg_record record;
    return kmsg_parse_line(line, length, &record) && record.microseconds == microseconds && record.message_length == strlen(message) && memcmp(record.message, message, record.message_length) == 0;
}

/**
 * @brief Tells whether kmsg_parse_line() refuses @p line.
 *
 * @details It is needed so that each line that isn't a record's first line is one line of the
 * test. It is used through REFUSED().
 *
 * @param[in] line  The line, NUL-terminated, without its line break.
 *
 * @retval true   It was refused.
 * @retval false  It was taken for a record.
 */
static bool refused(const char *line)
{
    struct kmsg_record record;
    return !kmsg_parse_line(line, strlen(line), &record);
}

/** @brief Checks that @p line is a record's first line, of @p microseconds and @p message. */
#define PARSES(line, microseconds, message) CHECK(parses(line, strlen(line), microseconds, message))

/** @brief Checks that @p line isn't a record's first line. */
#define REFUSED(line) CHECK(refused(line))

/**
 * @brief Scans @p length bytes of @p log for @p text, fed in pieces of @p piece bytes, or split
 * in two after @p split bytes.
 *
 * @details Feeds the scanner the log in pieces of @p piece bytes when @p split is 0, and otherwise
 * in two pieces, then ends the scan. It is needed to feed the log as reads of every size would. It
 * is used by same_scan() for each way of feeding a log.
 *
 * @param[in]  log      The log.
 * @param[in]  length   Its length in bytes.
 * @param[in]  piece    The size of each piece, when @p split is 0.
 * @param[in]  split    Where to split the log in two, or 0.
 * @param[in]  text     The text to look for.
 * @param[out] seconds  Receives the time of the record found, in whole seconds.
 *
 * @retval true   A record with the text was found.
 * @retval false  None was.
 */
static bool scan_log(const char *log, size_t length, size_t piece, size_t split, const char *text, long long *seconds)
{
    kmsg_scan_begin(&scan, text);
    if (split > 0) {
        kmsg_scan_feed(&scan, log, split);
        kmsg_scan_feed(&scan, &log[split], length - split);
    } else {
        for (size_t at = 0; at < length; at += piece) {
            kmsg_scan_feed(&scan, &log[at], length - at < piece ? length - at : piece);
        }
    }
    kmsg_scan_end(&scan);
    *seconds = scan.seconds;
    return scan.found;
}

/**
 * @brief The longest log that check_scan() feeds in pieces of every size and splits at every
 * byte.
 *
 * @details A longer log is fed in pieces of a few sizes, and split around its line breaks, as every
 * size would take too long.
 */
static constexpr size_t SMALL = 2048;

/**
 * @brief Tells whether one way of feeding @p log finds @p text at @p seconds, or doesn't find it.
 *
 * @details Scans with scan_log() and compares; one that differs prints how it was fed, what it
 * found and what it should have. It is needed so that check_scan() can stop at the first way that
 * fails, printing only that one. It is used by check_scan() for each way of feeding a log.
 *
 * @param[in] log      The log.
 * @param[in] length   Its length in bytes.
 * @param[in] piece    The size of each piece, when @p split is 0.
 * @param[in] split    Where to split the log in two, or 0.
 * @param[in] text     The text to look for.
 * @param[in] found    Whether a record with the text must be found.
 * @param[in] seconds  Its time, in whole seconds, if it must.
 *
 * @retval true   The scan found what it must.
 * @retval false  It didn't.
 */
static bool same_scan(const char *log, size_t length, size_t piece, size_t split, const char *text, bool found, long long seconds)
{
    long long got = -1;
    const bool got_found = scan_log(log, length, piece, split, text, &got);
    if (got_found == found && (!found || got == seconds)) {
        return true;
    }
    printf("  pieces of %zu, split at %zu: found %d at %lld s, want %d at %lld s\n", piece, split, got_found, got, found, seconds);
    return false;
}

/**
 * @brief Checks that however @p log is split, the scan finds @p text at @p seconds, or doesn't
 * find it.
 *
 * @details Feeds a log of up to SMALL bytes in pieces of every size and split at every byte; a
 * longer one in pieces of a few sizes, from one byte to the whole log, and split within two bytes
 * of each line break. It counts one check, which fails at the first way that doesn't find what it
 * must. It is needed so that each log is one line of the test. It is used through SCAN(), and
 * directly for the long logs.
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] log      The log.
 * @param[in] length   Its length in bytes.
 * @param[in] text     The text to look for.
 * @param[in] found    Whether a record with the text must be found.
 * @param[in] seconds  Its time, in whole seconds, if it must.
 */
static void check_scan(int line, const char *log, size_t length, const char *text, bool found, long long seconds)
{
    bool ok = true;
    if (length <= SMALL) {
        for (size_t piece = 1; ok && piece <= length + 1; piece++) {
            ok = same_scan(log, length, piece, 0, text, found, seconds);
        }
        for (size_t split = 1; ok && split < length; split++) {
            ok = same_scan(log, length, 0, split, text, found, seconds);
        }
    } else {
        const size_t pieces[] = { 1, 7, 4096, KMSG_LINE_SIZE - 1, KMSG_LINE_SIZE, KMSG_LINE_SIZE + 1, length };
        for (size_t i = 0; ok && i < sizeof pieces / sizeof pieces[0]; i++) {
            ok = same_scan(log, length, pieces[i], 0, text, found, seconds);
        }
        for (size_t i = 0; ok && i < length; i++) {
            if (log[i] == '\n') {
                for (size_t split = i > 2 ? i - 2 : 1; ok && split < i + 3 && split < length; split++) {
                    ok = same_scan(log, length, 0, split, text, found, seconds);
                }
            }
        }
    }
    (void)check_that(ok, line, "kmsg scan");
}

/** @brief Checks the scan of the string literal @p log with check_scan(). */
#define SCAN(log, text, found, seconds) check_scan(__LINE__, log, sizeof (log) - 1, text, found, seconds)

/** @brief The text link --lock looks for: the start of the driver's first message. */
static constexpr char NVRM[] = "NVRM: loading NVIDIA";

/** @brief The start of a log, as the kernel writes it, with a dictionary after one record. */
#define BOOT \
    "6,0,0,-;Linux version 7.2.9-1-MANJARO\n" \
    "6,1,412345,-;pci 0000:00:01.1: [1022:150a] type 01 class 0x060400 PCIe Root Port\n" \
    " SUBSYSTEM=pci\n" \
    " DEVICE=+pci:0000:00:01.1\n"

/** @brief The driver's first message, as it loads. */
#define LOADING "NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04"

/** @brief A log of two records, the first as long as a check needs; make_long_log() writes it. */
static char long_log[3 * KMSG_LINE_SIZE];

/**
 * @brief Writes into long_log a record of @p line_length bytes with NVRM's text in it, at 5 s,
 * then a record with the text at 7 s.
 *
 * @details The first record is filled with 'x' after the driver's message, up to its length. It
 * is needed to show that a line longer than KMSG_LINE_SIZE is passed over whatever it holds, and
 * that one which just fits is read. It is used for each length of the long line.
 *
 * @param[in] line_length  The first record's length, without its line break.
 *
 * @return The log's length in bytes.
 */
static size_t make_long_log(size_t line_length)
{
    static const char head[] = "6,2,5000000,-;";
    static const char tail[] = "6,3,7000000,-;" LOADING "\n";
    memset(long_log, 'x', sizeof long_log);
    memcpy(long_log, head, sizeof head - 1);
    memcpy(&long_log[sizeof head - 1], LOADING, sizeof LOADING - 1);
    long_log[line_length] = '\n';
    memcpy(&long_log[line_length + 1], tail, sizeof tail);
    return line_length + 1 + sizeof tail - 1;
}

/**
 * @brief Runs the test: first lines taken apart, then logs scanned.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test kmsg.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // A record's first line: priority, sequence, microseconds, flags, then after ';' the message.
    // A caller field, as CONFIG_PRINTK_CALLER adds; a ';' in the message; escapes as written.
    PARSES("6,1234,12345678,-;" LOADING, 12345678, LOADING);
    PARSES("6,1,5,-,caller=T1;hello", 5, "hello");
    PARSES("6,1,5,c;cont", 5, "cont");
    PARSES("6,1,5,-;", 5, "");
    PARSES("6,1,5,-;a;b", 5, "a;b");
    PARSES("6,1,5,-;tab\\x09and\\x0anewline", 5, "tab\\x09and\\x0anewline");
    PARSES("0,0,18446744073709551615,-;x", ULLONG_MAX, "x");
    {
        // A NUL is part of the message.
        static const char nul[] = "6,1,5,-;a\0b";
        struct kmsg_record record;
        CHECK(kmsg_parse_line(nul, sizeof nul - 1, &record) && record.message_length == 3 && memcmp(record.message, "a\0b", 3) == 0);
    }
    // Not a record's first line: a dictionary line, no message, no flags, a time past 64 bits,
    // dmesg's form rather than kmsg's.
    REFUSED("");
    REFUSED(" SUBSYSTEM=pci");
    REFUSED(" 6,1,5,-;x");
    REFUSED("6,1,5,-");
    REFUSED("6,1,5;x");
    REFUSED("6,1;x");
    REFUSED("6;x");
    REFUSED("a,1,5,-;x");
    REFUSED("6,,5,-;x");
    REFUSED("6,1,,-;x");
    REFUSED("6,1,-5,-;x");
    REFUSED("6 ,1,5,-;x");
    REFUSED("0,0,18446744073709551616,-;x");
    REFUSED("[    5.123456] " LOADING);

    // The first record with the text, its time in whole seconds, never rounded up: also without a
    // line break at the end, anywhere in the message, after a NUL.
    SCAN(BOOT "6,2,9512345,-;" LOADING "\n", NVRM, true, 9);
    SCAN(BOOT "6,2,12999999,-;" LOADING "\n", NVRM, true, 12);
    SCAN(BOOT "6,2,999999,-;" LOADING "\n", NVRM, true, 0);
    SCAN(BOOT "6,2,9512345,-;" LOADING "\n6,3,99000000,-;" LOADING "\n", NVRM, true, 9);
    SCAN(BOOT "6,2,9512345,-;" LOADING, NVRM, true, 9);
    SCAN(BOOT "6,2,9512345,-;xx" LOADING "xx\n", NVRM, true, 9);
    SCAN("6,2,9512345,-;a\0" LOADING "\n", NVRM, true, 9);
    SCAN("\n\n6,2,9512345,-;" LOADING "\n\n", NVRM, true, 9);

    // No record with the text: in a dictionary line, in a line that isn't a record, cut short,
    // across two lines.
    SCAN("", NVRM, false, 0);
    SCAN("\n", NVRM, false, 0);
    SCAN(BOOT, NVRM, false, 0);
    SCAN(BOOT " " LOADING "\n", NVRM, false, 0);
    SCAN(BOOT LOADING "\n", NVRM, false, 0);
    SCAN(BOOT "[    9.512345] " LOADING "\n", NVRM, false, 0);
    SCAN(BOOT "6,2,9512345,-;NVRM: loading NVIDI\n", NVRM, false, 0);
    SCAN(BOOT "6,2,9512345,-;NVRM: loading\nNVIDIA\n", NVRM, false, 0);
    SCAN(BOOT "6,2,9512345;" LOADING "\n", NVRM, false, 0);

    // A line longer than any record is passed over, whatever it holds, also alone at the end;
    // the longest line kept is read.
    {
        const size_t length = make_long_log(KMSG_LINE_SIZE + 1);
        check_scan(__LINE__, long_log, length, NVRM, true, 7);
        check_scan(__LINE__, long_log, KMSG_LINE_SIZE + 1, NVRM, false, 0);
        const size_t longer = make_long_log(2 * KMSG_LINE_SIZE + 5);
        check_scan(__LINE__, long_log, longer, NVRM, true, 7);
        const size_t fits = make_long_log(KMSG_LINE_SIZE);
        check_scan(__LINE__, long_log, fits, NVRM, true, 5);
        check_scan(__LINE__, long_log, KMSG_LINE_SIZE, NVRM, true, 5);
    }

    return check_summary();
}
