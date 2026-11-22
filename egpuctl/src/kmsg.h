// kmsg.h - the kernel log, read from /dev/kmsg as dmesg reads it. v4 learned when the NVIDIA
// driver had loaded from
//
//   dmesg | grep -m1 -E 'NVRM: loading NVIDIA' | sed -nE 's/^\[ *([0-9]+)\.[0-9]+\].*/\1/p'
//
// the whole seconds of the first line with that text; egpuctl reads the log itself.
//
// /dev/kmsg gives the log one record per read(). A record is a line
//
//   6,1234,12345678,-;NVRM: loading NVIDIA UNIX Open Kernel Module for x86_64  610.57.04 ...
//
// its priority, sequence number, time in microseconds since boot and flags (on some kernels
// more fields after another comma), then after the ';' the message, in which the kernel writes
// every byte that isn't printable as \xNN. Lines that start with a space follow it, the
// record's dictionary (" SUBSYSTEM=pci"); they aren't messages. The tests' fake /dev/kmsg is a
// regular file of such lines, which a read() may split anywhere, so the scanner below takes
// the log in pieces of any size.

#ifndef EGPUCTL_KMSG_H
#define EGPUCTL_KMSG_H

#include <stddef.h>

// The longest line kept, with room to spare: the kernel's longest record, dictionary included,
// is 8 KiB (CONSOLE_EXT_LOG_MAX). A longer line is no record, and is passed over.
constexpr size_t KMSG_LINE_SIZE = 16384;

// A record's first line, as kmsg_parse_line() takes it apart
struct kmsg_record {
    unsigned long long microseconds;   // when it was logged, since boot
    const char *message;               // in the line; LENGTH bytes, not NUL-terminated
    size_t message_length;
};

// Takes LINE, LENGTH bytes without its line break, apart as a record's first line. False if
// it isn't one: a dictionary line, or anything else.
[[nodiscard]] bool kmsg_parse_line(const char *line, size_t length, struct kmsg_record *record);

// Looks for the first record whose message holds TEXT, in a log given in pieces
struct kmsg_scan {
    const char *text;
    size_t text_length;
    bool found;
    long long seconds;          // when that record was logged, in whole seconds since boot
    size_t length;              // of the line so far
    bool too_long;              // the line so far didn't fit, so it is passed over
    char line[KMSG_LINE_SIZE];
};

void kmsg_scan_begin(struct kmsg_scan *scan, const char *text);

// The next LENGTH bytes of the log
void kmsg_scan_feed(struct kmsg_scan *scan, const char *data, size_t length);

// The log has ended: a last line without a line break counts too, as grep counts it
void kmsg_scan_end(struct kmsg_scan *scan);

// The time of the first record in /dev/kmsg whose message holds TEXT, in whole seconds since
// boot, as dmesg shows it. False if no record does, or the log can't be read.
[[nodiscard]] bool kmsg_find(const char *text, long long *seconds);

#endif
