/**
 * @file fuzz_kmsg.c
 * @brief Fuzz target of kmsg.c: kmsg_parse_line() on each line of the input as the kernel's log,
 * and the scanner given the log whole and in pieces, each against a naive version.
 *
 * @details The input's bytes are /dev/kmsg's, with NUL bytes and lines longer than any record too.
 * kmsg_parse_line() is checked on each line against a version that finds the first three commas
 * first, PRIORITY,SEQUENCE,MICROSECONDS, and then the message after the first ';'. The scanner,
 * given the log whole and in pieces of random sizes, is checked against a search of the whole log:
 * the first record whose message holds the text, a line longer than KMSG_LINE_SIZE passed over,
 * and a last line without its line break counted too. The text is the one link --lock looks for,
 * "NVRM: loading NVIDIA" (DRIVER_LOADING in lock.c), and a short one, which more lines hold. It is
 * needed because link --lock tells the user from this log when the driver loaded; the log reaches
 * egpuctl in reads of any size and holds whatever any driver wrote, and a line no test thought of
 * must neither overrun the scanner's line nor give the wrong time (C2, C5). It runs in the test
 * fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see kmsg.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdckdint.h>

#include "fuzz.h"
#include "kmsg.h"

/** @brief The scanner; static, as it keeps a line of KMSG_LINE_SIZE bytes. */
static struct kmsg_scan scan;

/** @brief The texts the scanner looks for: link --lock's, and a short one that more lines hold. */
static const char *const texts[] = { "NVRM: loading NVIDIA", "N" };

/**
 * @brief Reads @p length bytes at @p text as a decimal number, without a sign, that fits 64 bits.
 *
 * @details It is needed by naive_parse() for each of a record's three numbers.
 *
 * @param[in]  text    The digits.
 * @param[in]  length  How many.
 * @param[out] value   Receives the number; left as it was on failure.
 *
 * @retval true   They are such a number.
 * @retval false  They aren't, or there are none.
 */
[[nodiscard]] static bool naive_number(const char *text, size_t length, unsigned long long *value)
{
    if (length == 0) {
        return false;
    }
    unsigned long long n = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9' || ckd_mul(&n, n, 10u) || ckd_add(&n, n, (unsigned)(text[i] - '0'))) {
            return false;
        }
    }
    *value = n;
    return true;
}

/**
 * @brief kmsg_parse_line() written another way.
 *
 * @details Finds the first three commas, reads the three numbers they end, then finds the first
 * ';' after them; the message is the rest of the line. It is needed as the naive version
 * kmsg_parse_line() is checked against. It is used by check_lines() and naive_find().
 *
 * @param[in]  line    The line, without its line break.
 * @param[in]  length  Its length in bytes.
 * @param[out] record  Receives the time and the message, which points into @p line.
 *
 * @retval true   The line is a record's first line.
 * @retval false  It isn't.
 */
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
    if (found < 3 || !naive_number(line, commas[0], &priority) || !naive_number(&line[commas[0] + 1], commas[1] - commas[0] - 1, &sequence) || !naive_number(&line[commas[1] + 1], commas[2] - commas[1] - 1, &microseconds)) {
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

/**
 * @brief Searches the whole log for the first record whose message holds @p text.
 *
 * @details Splits the log at its line breaks, passes over a line longer than KMSG_LINE_SIZE, and
 * reads each other line with naive_parse(). It is needed as the naive version the scanner is
 * checked against. It is used by check_scan() for each text.
 *
 * @param[in]  log      The log.
 * @param[in]  size     Its size in bytes.
 * @param[in]  text     The text to look for.
 * @param[out] seconds  Receives the record's time, in whole seconds.
 *
 * @retval true   A record holds the text.
 * @retval false  None does.
 */
[[nodiscard]] static bool naive_find(const char *log, size_t size, const char *text, long long *seconds)
{
    for (size_t start = 0; start < size;) {
        const char *newline = memchr(&log[start], '\n', size - start);
        const size_t end = newline != nullptr ? (size_t)(newline - log) : size;
        struct kmsg_record record;
        if (end - start <= KMSG_LINE_SIZE && naive_parse(&log[start], end - start, &record) && memmem(record.message, record.message_length, text, strlen(text)) != nullptr) {
            *seconds = (long long)(record.microseconds / 1000000);
            return true;
        }
        start = end + 1;
    }
    return false;
}

/**
 * @brief Checks kmsg_parse_line() on each line of the log, against naive_parse().
 *
 * @details Each line goes in a buffer of exactly its size. It is needed because the scanner reads
 * every line through kmsg_parse_line(). It runs first for each input.
 *
 * @param[in] log   The log.
 * @param[in] size  Its size in bytes.
 */
static void check_lines(const char *log, size_t size)
{
    for (size_t start = 0; start < size;) {
        const char *newline = memchr(&log[start], '\n', size - start);
        const size_t end = newline != nullptr ? (size_t)(newline - log) : size;
        // So that a read past it shows
        char *line = fuzz_copy(&log[start], end - start);
        struct kmsg_record got = {};
        struct kmsg_record want = {};
        const bool ok = kmsg_parse_line(line, end - start, &got);
        FUZZ_CHECK(ok == naive_parse(line, end - start, &want));
        FUZZ_CHECK(!ok || (got.microseconds == want.microseconds && got.message == want.message && got.message_length == want.message_length));
        free(line);
        start = end + 1;
    }
}

/**
 * @brief Checks the scanner on the log, against naive_find().
 *
 * @details For each text, feeds the scanner the log whole, in pieces of up to two lines' worth, and
 * in pieces of a few bytes, the sizes drawn from the input; each piece goes in a buffer of exactly
 * its size. It must find the same record at the same time each way. It is needed because the
 * kernel's log reaches egpuctl in reads of any size, which can split a line anywhere. It runs for
 * each input, after check_lines().
 *
 * @param[in] data  The input, which seeds the sizes of the pieces.
 * @param[in] size  Its size in bytes.
 * @param[in] log   The input, in a buffer of exactly its size.
 */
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
                // Whole; in pieces of up to two lines' worth; in pieces of a few bytes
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
