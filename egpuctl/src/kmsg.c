// kmsg.c - the kernel log, read from /dev/kmsg as dmesg reads it. See kmsg.h.

#include "kmsg.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static constexpr char KMSG[] = "/dev/kmsg";

// A read() of /dev/kmsg must have room for a whole record, or it fails (EINVAL).
static constexpr size_t READ_SIZE = KMSG_LINE_SIZE;

// The most reads of the log, so the loop ends even if the kernel logs faster than egpuctl
// reads. This laptop's log (128 KiB) holds a few thousand records; a log of 128 MiB, at the 32
// bytes per record the kernel plans with, holds as many as this.
static constexpr unsigned READS_MAX = 1u << 22u;

static constexpr unsigned long long MICROSECONDS = 1000000;

// The decimal number at *P, before END, into VALUE; *P then points after it. False if there is
// none, or it doesn't fit.
[[nodiscard]] static bool read_number(const char **p, const char *end, unsigned long long *value)
{
    const char *q = *p;
    unsigned long long n = 0;
    while (q < end && *q >= '0' && *q <= '9') {
        const unsigned digit = (unsigned)(*q - '0');
        if (n > (ULLONG_MAX - digit) / 10) {
            return false;
        }
        n = n * 10 + digit;
        q++;
    }
    if (q == *p) {
        return false;
    }
    *p = q;
    *value = n;
    return true;
}

// The number at *P, then a comma
[[nodiscard]] static bool read_field(const char **p, const char *end, unsigned long long *value)
{
    if (!read_number(p, end, value) || *p == end || **p != ',') {
        return false;
    }
    (*p)++;
    return true;
}

bool kmsg_parse_line(const char *line, size_t length, struct kmsg_record *record)
{
    const char *p = line;
    const char *end = line + length;
    unsigned long long priority = 0;
    unsigned long long sequence = 0;
    unsigned long long microseconds = 0;
    if (!read_field(&p, end, &priority) || !read_field(&p, end, &sequence)
        || !read_field(&p, end, &microseconds)) {
        return false;
    }
    // Then the flags, and maybe more fields such as ",caller=T1", up to the first ';'. The
    // message may hold more, but none of the fields before it does.
    const char *semicolon = memchr(p, ';', (size_t)(end - p));
    if (semicolon == nullptr) {
        return false;
    }
    record->microseconds = microseconds;
    record->message = semicolon + 1;
    record->message_length = (size_t)(end - record->message);
    return true;
}

void kmsg_scan_begin(struct kmsg_scan *scan, const char *text)
{
    scan->text = text;
    scan->text_length = strlen(text);
    scan->found = false;
    scan->seconds = 0;
    scan->length = 0;
    scan->too_long = false;
}

// A whole line of the log
static void scan_line(struct kmsg_scan *scan)
{
    struct kmsg_record record;
    if (!scan->found && !scan->too_long && kmsg_parse_line(scan->line, scan->length, &record)
        && memmem(record.message, record.message_length, scan->text, scan->text_length)
               != nullptr) {
        scan->found = true;
        scan->seconds = (long long)(record.microseconds / MICROSECONDS);
    }
    scan->length = 0;
    scan->too_long = false;
}

void kmsg_scan_feed(struct kmsg_scan *scan, const char *data, size_t length)
{
    for (size_t i = 0; i < length && !scan->found; i++) {
        if (data[i] == '\n') {
            scan_line(scan);
        } else if (scan->length == sizeof scan->line) {
            scan->too_long = true;
        } else {
            scan->line[scan->length++] = data[i];
        }
    }
}

void kmsg_scan_end(struct kmsg_scan *scan)
{
    if (scan->length > 0 || scan->too_long) {
        scan_line(scan);
    }
}

bool kmsg_find(const char *text, long long *seconds)
{
    static struct kmsg_scan scan;   // static: each is over 16 KB
    static char chunk[READ_SIZE];
    kmsg_scan_begin(&scan, text);
    *seconds = 0;

    // O_NONBLOCK: at the end of the log, a read fails with EAGAIN instead of waiting for the
    // next message. It also keeps a FIFO in the way from making open() hang.
    const int fd = open(KMSG, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);
    if (fd < 0) {
        return false;   // as v4's dmesg 2>/dev/null, which then printed nothing
    }
    struct stat st;
    if (fstat(fd, &st) == 0 && (S_ISCHR(st.st_mode) || S_ISREG(st.st_mode))) {
        for (unsigned reads = 0; reads < READS_MAX && !scan.found; reads++) {
            const ssize_t n = read(fd, chunk, sizeof chunk);
            if (n > 0) {
                kmsg_scan_feed(&scan, chunk, (size_t)n);
                continue;
            }
            // EPIPE: records were overwritten since the last read; the next read goes on with
            // the oldest one left.
            if (n < 0 && (errno == EINTR || errno == EPIPE)) {
                continue;
            }
            break;   // the end: EAGAIN, or 0 for a regular file; or an error
        }
        kmsg_scan_end(&scan);
    }
    (void)close(fd);   // nothing to lose: the log was only read
    *seconds = scan.seconds;
    return scan.found;
}
