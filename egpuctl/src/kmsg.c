/**
 * @file kmsg.c
 * @brief Implementation of kmsg.h: the kernel log read from /dev/kmsg, one record per read().
 *
 * @details Implements kmsg.h by reading /dev/kmsg from its start, without blocking at its end,
 * and feeding what it reads to a scanner that gathers lines and parses each record's first line.
 * The reads are bounded, so that a kernel that logs faster than egpuctl reads can't keep it
 * reading forever. Keeping the parser apart from the reads is needed so that the unit tests and
 * the fuzzer can give it any log, split anywhere. It runs when link --lock finds the driver
 * already loaded.
 *
 * @see kmsg.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "kmsg.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/** @brief The kernel log's device. */
static constexpr char KMSG[] = "/dev/kmsg";

/** @brief Size of a read: one of /dev/kmsg must have room for a whole record, or it fails. */
static constexpr size_t READ_SIZE = KMSG_LINE_SIZE;

/**
 * @brief The most reads of the log, so the loop ends even if the kernel logs faster than egpuctl
 * reads.
 *
 * @details The log on the user's computer (128 KiB) holds a few thousand records; a log of 128 MiB,
 * at the 32 bytes per record the kernel plans with, holds as many as this.
 */
static constexpr unsigned READS_MAX = 1u << 22u;

/** @brief Microseconds in a second. */
static constexpr unsigned long long MICROSECONDS = 1000000;

/**
 * @brief Reads the decimal number at @p p, before @p end.
 *
 * @details Reads digits as long as there are any, and refuses a number that doesn't fit. It is
 * needed to read a record's numbers without trusting the log. It is used for each number of a
 * record's first line.
 *
 * @param[in,out] p      Where the number starts; then just after it, on success.
 * @param[in]     end    Where the line ends.
 * @param[out]    value  Receives the number; set only on success.
 *
 * @retval true   A number is in @p value.
 * @retval false  There is none at @p p, or it doesn't fit.
 */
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

/**
 * @brief Reads the number at @p p, then a comma: one field of a record's first line.
 *
 * @details Reads the number as read_number() does and steps past the comma after it. It is needed
 * because a record's first fields are numbers that each end with a comma. It is used for the
 * priority, the sequence number and the time.
 *
 * @param[in,out] p      Where the field starts; then just after its comma, on success.
 * @param[in]     end    Where the line ends.
 * @param[out]    value  Receives the number; set only on success.
 *
 * @retval true   The number is in @p value.
 * @retval false  There is no number, it doesn't fit, or no comma follows it.
 */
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
    if (!read_field(&p, end, &priority) || !read_field(&p, end, &sequence) || !read_field(&p, end, &microseconds)) {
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

/**
 * @brief Looks at a whole line of the log, then starts the next one.
 *
 * @details Takes the line apart as a record's first line, and if its message holds the text,
 * keeps the record's time in whole seconds. A line that was too long, or comes after the record
 * was found, is passed over. It is needed so that each line is judged only once it is whole. It is
 * used at each line break, and at the end of the log.
 *
 * @param[in,out] scan  The search, with the line in it.
 */
static void scan_line(struct kmsg_scan *scan)
{
    struct kmsg_record record;
    if (!scan->found && !scan->too_long && kmsg_parse_line(scan->line, scan->length, &record) && memmem(record.message, record.message_length, scan->text, scan->text_length) != nullptr) {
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
    // Static: each is over 16 KB.
    static struct kmsg_scan scan;
    static char chunk[READ_SIZE];
    kmsg_scan_begin(&scan, text);
    *seconds = 0;

    // O_NONBLOCK: at the end of the log, a read fails with EAGAIN instead of waiting for the
    // next message. It also keeps a FIFO in the way from making open() hang.
    const int fd = open(KMSG, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);
    if (fd < 0) {
        // Not found, quietly: the time only adds to a message, which stands without it.
        return false;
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
            // The end: EAGAIN, or 0 for a regular file; or an error.
            break;
        }
        kmsg_scan_end(&scan);
    }
    // Nothing to lose: the log was only read.
    (void)close(fd);
    *seconds = scan.seconds;
    return scan.found;
}
