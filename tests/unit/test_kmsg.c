// test_kmsg.c - unit tests for kmsg.c: a record's first line taken apart, and the scanner fed
// the log in every way a read() could split it. check_run.py reads a fake /dev/kmsg through
// the real path.

#include <limits.h>
#include <stdio.h>
#include <string.h>

#include "check.h"
#include "kmsg.h"

static struct kmsg_scan scan;

// LINE is a record's first line, of MICROSECONDS and MESSAGE
static bool parses(const char *line, size_t length, unsigned long long microseconds,
                   const char *message)
{
    struct kmsg_record record;
    return kmsg_parse_line(line, length, &record) && record.microseconds == microseconds
           && record.message_length == strlen(message)
           && memcmp(record.message, message, record.message_length) == 0;
}

static bool refused(const char *line)
{
    struct kmsg_record record;
    return !kmsg_parse_line(line, strlen(line), &record);
}

#define PARSES(line, microseconds, message) \
    CHECK(parses(line, strlen(line), microseconds, message))
#define REFUSED(line) CHECK(refused(line))

// Scans LENGTH bytes of LOG for TEXT, fed as pieces of PIECE bytes, and the rest after SPLIT
// bytes, if SPLIT isn't 0
static bool scan_log(const char *log, size_t length, size_t piece, size_t split,
                     const char *text, long long *seconds)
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

// However LOG is split, the scan must find TEXT at SECONDS, or not find it (FOUND). A log of up
// to SMALL bytes is fed in pieces of every size and split at every byte; a longer one in
// pieces of a few sizes, and split around its lines.
static constexpr size_t SMALL = 2048;

static bool same_scan(const char *log, size_t length, size_t piece, size_t split,
                      const char *text, bool found, long long seconds)
{
    long long got = -1;
    const bool got_found = scan_log(log, length, piece, split, text, &got);
    if (got_found == found && (!found || got == seconds)) {
        return true;
    }
    printf("  pieces of %zu, split at %zu: found %d at %lld s, want %d at %lld s\n", piece, split,
           got_found, got, found, seconds);
    return false;
}

static void check_scan(int line, const char *log, size_t length, const char *text, bool found,
                       long long seconds)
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
        const size_t pieces[] = { 1, 7, 4096, KMSG_LINE_SIZE - 1, KMSG_LINE_SIZE,
                                  KMSG_LINE_SIZE + 1, length };
        for (size_t i = 0; ok && i < sizeof pieces / sizeof pieces[0]; i++) {
            ok = same_scan(log, length, pieces[i], 0, text, found, seconds);
        }
        for (size_t i = 0; ok && i < length; i++) {
            if (log[i] == '\n') {
                for (size_t split = i > 2 ? i - 2 : 1; ok && split < i + 3 && split < length;
                     split++) {
                    ok = same_scan(log, length, 0, split, text, found, seconds);
                }
            }
        }
    }
    (void)check_that(ok, line, "kmsg scan");
}

#define SCAN(log, text, found, seconds) \
    check_scan(__LINE__, log, sizeof (log) - 1, text, found, seconds)

static constexpr char NVRM[] = "NVRM: loading NVIDIA";

// The start of a log, as the kernel writes it, with a dictionary after one record
#define BOOT \
    "6,0,0,-;Linux version 7.2.9-1-MANJARO\n" \
    "6,1,412345,-;pci 0000:00:01.1: [1022:150a] type 01 class 0x060400 PCIe Root Port\n" \
    " SUBSYSTEM=pci\n" \
    " DEVICE=+pci:0000:00:01.1\n"
#define LOADING "NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04"

static char long_log[3 * KMSG_LINE_SIZE];

// A log of a line of LINE_LENGTH bytes with NVRM's text in it, then one with the text at 7 s.
// Gives its length.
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

int main(void)
{
    // A record's first line: priority, sequence, microseconds, flags, then after ';' the message
    PARSES("6,1234,12345678,-;" LOADING, 12345678, LOADING);
    PARSES("6,1,5,-,caller=T1;hello", 5, "hello");                  // with CONFIG_PRINTK_CALLER
    PARSES("6,1,5,c;cont", 5, "cont");
    PARSES("6,1,5,-;", 5, "");
    PARSES("6,1,5,-;a;b", 5, "a;b");                                 // ';' in the message
    PARSES("6,1,5,-;tab\\x09and\\x0anewline", 5, "tab\\x09and\\x0anewline");   // as written
    PARSES("0,0,18446744073709551615,-;x", ULLONG_MAX, "x");
    {
        static const char nul[] = "6,1,5,-;a\0b";   // a NUL is part of the message
        struct kmsg_record record;
        CHECK(kmsg_parse_line(nul, sizeof nul - 1, &record) && record.message_length == 3
              && memcmp(record.message, "a\0b", 3) == 0);
    }
    REFUSED("");
    REFUSED(" SUBSYSTEM=pci");                                       // a dictionary line
    REFUSED(" 6,1,5,-;x");
    REFUSED("6,1,5,-");                                              // no message
    REFUSED("6,1,5;x");                                              // no flags
    REFUSED("6,1;x");
    REFUSED("6;x");
    REFUSED("a,1,5,-;x");
    REFUSED("6,,5,-;x");
    REFUSED("6,1,,-;x");
    REFUSED("6,1,-5,-;x");
    REFUSED("6 ,1,5,-;x");
    REFUSED("0,0,18446744073709551616,-;x");                         // past 64 bits
    REFUSED("[    5.123456] " LOADING);                               // dmesg's form, not kmsg's

    // The first record with the text, in whole seconds as dmesg shows them
    SCAN(BOOT "6,2,9512345,-;" LOADING "\n", NVRM, true, 9);
    SCAN(BOOT "6,2,12999999,-;" LOADING "\n", NVRM, true, 12);
    SCAN(BOOT "6,2,999999,-;" LOADING "\n", NVRM, true, 0);
    SCAN(BOOT "6,2,9512345,-;" LOADING "\n6,3,99000000,-;" LOADING "\n", NVRM, true, 9);
    SCAN(BOOT "6,2,9512345,-;" LOADING, NVRM, true, 9);              // no line break at the end
    SCAN(BOOT "6,2,9512345,-;xx" LOADING "xx\n", NVRM, true, 9);     // anywhere in the message
    SCAN("6,2,9512345,-;a\0" LOADING "\n", NVRM, true, 9);           // after a NUL
    SCAN("\n\n6,2,9512345,-;" LOADING "\n\n", NVRM, true, 9);

    // No record with the text
    SCAN("", NVRM, false, 0);
    SCAN("\n", NVRM, false, 0);
    SCAN(BOOT, NVRM, false, 0);
    SCAN(BOOT " " LOADING "\n", NVRM, false, 0);                     // in a dictionary line
    SCAN(BOOT LOADING "\n", NVRM, false, 0);                         // in a line that isn't one
    SCAN(BOOT "[    9.512345] " LOADING "\n", NVRM, false, 0);
    SCAN(BOOT "6,2,9512345,-;NVRM: loading NVIDI\n", NVRM, false, 0);
    SCAN(BOOT "6,2,9512345,-;NVRM: loading\nNVIDIA\n", NVRM, false, 0);   // across two lines
    SCAN(BOOT "6,2,9512345;" LOADING "\n", NVRM, false, 0);

    // A line longer than any record is passed over, whatever it holds
    {
        const size_t length = make_long_log(KMSG_LINE_SIZE + 1);
        check_scan(__LINE__, long_log, length, NVRM, true, 7);
        check_scan(__LINE__, long_log, KMSG_LINE_SIZE + 1, NVRM, false, 0);   // it alone, last
        const size_t longer = make_long_log(2 * KMSG_LINE_SIZE + 5);
        check_scan(__LINE__, long_log, longer, NVRM, true, 7);
        const size_t fits = make_long_log(KMSG_LINE_SIZE);          // the longest line kept
        check_scan(__LINE__, long_log, fits, NVRM, true, 5);
        check_scan(__LINE__, long_log, KMSG_LINE_SIZE, NVRM, true, 5);   // it alone, last
    }

    return check_summary();
}
