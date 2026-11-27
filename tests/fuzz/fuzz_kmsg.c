// fuzz_kmsg.c - fuzzes kmsg.c's reading of the kernel log, on the input's bytes as /dev/kmsg's,
// NUL bytes and lines longer than any record too:
//   - kmsg_parse_line() on each line, against a naive version that finds the first three commas
//     first: PRIORITY,SEQUENCE,MICROSECONDS, then up to the first ';' after them, the message;
//   - the scanner, given the log whole and in pieces of random sizes, against a naive search of
//     the whole log: the first record whose message holds the text, a line longer than
//     KMSG_LINE_SIZE passed over, and a last line without its line break counted too. The text
//     is v4's, "NVRM: loading NVIDIA", and a short one, which more lines hold.

#include <stdckdint.h>

#include "fuzz.h"
#include "kmsg.h"

static struct kmsg_scan scan;   // static: it's over 16 KB

static const char *const texts[] = { "NVRM: loading NVIDIA", "N" };

// LENGTH bytes at TEXT are a decimal number, without a sign, that fits 64 bits
[[nodiscard]] static bool naive_number(const char *text, size_t length, unsigned long long *value)
{
    if (length == 0) {
        return false;
    }
    unsigned long long n = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9' || ckd_mul(&n, n, 10u)
            || ckd_add(&n, n, (unsigned)(text[i] - '0'))) {
            return false;
        }
    }
    *value = n;
    return true;
}

// kmsg_parse_line() written another way: the first three commas, the three numbers between them,
// then the first ';' after them
[[nodiscard]] static bool naive_parse(const char *line, size_t length, struct kmsg_record *record)
{
    size_t commas[3];
    size_t found = 0;
    for (size_t i = 0; i < length && found < 3; i++) {
        if (line[i] == ',') {
            commas[found++] = i;
        }
    }
    unsigned long long priority = 0;
    unsigned long long sequence = 0;
    unsigned long long microseconds = 0;
    if (found < 3 || !naive_number(line, commas[0], &priority)
        || !naive_number(&line[commas[0] + 1], commas[1] - commas[0] - 1, &sequence)
        || !naive_number(&line[commas[1] + 1], commas[2] - commas[1] - 1, &microseconds)) {
        return false;
    }
    for (size_t i = commas[2] + 1; i < length; i++) {
        if (line[i] == ';') {
            record->microseconds = microseconds;
            record->message = &line[i + 1];
            record->message_length = length - i - 1;
            return true;
        }
    }
    return false;
}

// The naive search of the whole log: the time of the first record whose message holds TEXT
[[nodiscard]] static bool naive_find(const char *log, size_t size, const char *text,
                                     long long *seconds)
{
    for (size_t start = 0; start < size;) {
        const char *newline = memchr(&log[start], '\n', size - start);
        const size_t end = newline != nullptr ? (size_t)(newline - log) : size;
        struct kmsg_record record;
        if (end - start <= KMSG_LINE_SIZE && naive_parse(&log[start], end - start, &record)
            && memmem(record.message, record.message_length, text, strlen(text)) != nullptr) {
            *seconds = (long long)(record.microseconds / 1000000);
            return true;
        }
        start = end + 1;
    }
    return false;
}

static void check_lines(const char *log, size_t size)
{
    for (size_t start = 0; start < size;) {
        const char *newline = memchr(&log[start], '\n', size - start);
        const size_t end = newline != nullptr ? (size_t)(newline - log) : size;
        char *line = fuzz_copy(&log[start], end - start);   // so a read past it shows
        struct kmsg_record got = {};
        struct kmsg_record want = {};
        const bool ok = kmsg_parse_line(line, end - start, &got);
        FUZZ_CHECK(ok == naive_parse(line, end - start, &want));
        FUZZ_CHECK(!ok || (got.microseconds == want.microseconds && got.message == want.message
                           && got.message_length == want.message_length));
        free(line);
        start = end + 1;
    }
}

static void check_scan(const uint8_t *data, size_t size, const char *log)
{
    struct fuzz_random random;
    fuzz_random_seed(&random, data, size);
    for (size_t t = 0; t < sizeof texts / sizeof texts[0]; t++) {
        long long want = 0;
        const bool found = naive_find(log, size, texts[t], &want);
        for (int how = 0; how < 3; how++) {
            kmsg_scan_begin(&scan, texts[t]);
            for (size_t at = 0; at < size;) {
                // whole; in pieces of up to two lines' worth; in pieces of a few bytes
                size_t piece = size - at;
                if (how > 0) {
                    piece = 1 + fuzz_random_below(&random, how == 1 ? 2 * KMSG_LINE_SIZE : 8);
                    piece = piece < size - at ? piece : size - at;
                }
                char *bytes = fuzz_copy(&log[at], piece);
                kmsg_scan_feed(&scan, bytes, piece);
                free(bytes);
                at += piece;
            }
            kmsg_scan_end(&scan);
            FUZZ_CHECK(scan.found == found && (!found || scan.seconds == want));
        }
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    char *log = fuzz_copy(data, size);
    check_lines(log, size);
    check_scan(data, size, log);
    free(log);
    return 0;
}
