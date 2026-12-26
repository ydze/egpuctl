/**
 * @file nvidia.c
 * @brief Implementation of nvidia.h: the query run through program.c, and nvidia-smi's output
 * read strictly.
 *
 * @details Implements nvidia.h. The query runs nvidia-smi with fixed arguments and a time limit;
 * the readers split what it printed at nvidia-smi's own separators, a comma and a space, and
 * refuse anything else: a cell that is empty, too long or not printable ASCII, a number that
 * doesn't fit, a line too many or too few. Reading strictly is needed because these values are
 * shown, put in JSON and, for clock, written to the GPU through nvidia-smi. It runs in status and
 * in clock --lock low.
 *
 * @see nvidia.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "nvidia.h"

#include <string.h>

/** @brief Number of elements in an array, worked out at compile time. */
#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

/**
 * @brief The values' names in status's JSON, by enum nvidia_value; nvidia-smi's own differ between
 * its versions.
 */
static const char *const value_names[] = {
    [NVIDIA_LINK_GEN] = "link_gen",
    [NVIDIA_LINK_WIDTH] = "link_width",
    [NVIDIA_PSTATE] = "pstate",
    [NVIDIA_GRAPHICS_CLOCK] = "graphics_clock",
    [NVIDIA_MEMORY_CLOCK] = "memory_clock",
    [NVIDIA_POWER_DRAW] = "power_draw",
};
static_assert(ARRAY_SIZE(value_names) == NVIDIA_VALUES, "a name for every value");

/**
 * @brief Time limit of the query, in seconds (R1).
 *
 * @details nvidia-smi answers within a second, or a few while the driver starts the GPU. A GPU
 * that hangs keeps it waiting in the driver, which the limit ends.
 */
static constexpr unsigned QUERY_LIMIT = 20;

bool nvidia_query(struct program_result *result)
{
    return program_run(PROGRAM_NVIDIA_SMI, (const char *const[]){ "--query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,clocks.gr,clocks.mem,power.draw", "--format=csv", nullptr }, PROGRAM_STDOUT_STDERR, QUERY_LIMIT, result);
}

/**
 * @brief Splits a line of the query's output into its cells at each ", ".
 *
 * @details Checks that there are NVIDIA_VALUES cells, none empty, all printable ASCII. With
 * @p numbers, it keeps the cells, and then each must fit NVIDIA_VALUE_SIZE; for the header,
 * @p numbers is nullptr, and only the cells are counted. It is needed so that a line is taken only
 * if it has exactly the values the query asked for. It is used for the header line and the line of
 * values.
 *
 * @param[in]  line     The line; not NUL-terminated.
 * @param[in]  length   Its length in bytes.
 * @param[out] numbers  Receives the cells, or nullptr to only count them.
 *
 * @retval true   The line has NVIDIA_VALUES such cells.
 * @retval false  It doesn't, or a cell doesn't fit @p numbers.
 */
[[nodiscard]] static bool split(const char *line, size_t length, struct nvidia_numbers *numbers)
{
    size_t count = 0;
    size_t start = 0;
    for (;;) {
        size_t end = start;
        while (end < length && line[end] != ',') {
            if (line[end] < 0x20 || line[end] > 0x7e) {
                return false;
            }
            end++;
        }
        const size_t size = end - start;
        if (size == 0 || count == NVIDIA_VALUES || (numbers != nullptr && size >= NVIDIA_VALUE_SIZE)) {
            return false;
        }
        if (numbers != nullptr) {
            memcpy(numbers->values[count], &line[start], size);
            numbers->values[count][size] = '\0';
        }
        count++;
        if (end == length) {
            return count == NVIDIA_VALUES;
        }
        if (end + 1 == length || line[end + 1] != ' ') {
            // A comma without the space nvidia-smi writes after it.
            return false;
        }
        start = end + 2;
    }
}

bool nvidia_parse(const char *output, struct nvidia_numbers *numbers)
{
    *numbers = (struct nvidia_numbers){};
    const char *newline = strchr(output, '\n');
    if (newline == nullptr) {
        // No line of values, as in an error message.
        return false;
    }
    const char *values = newline + 1;
    // A line break after the values means more than one GPU, or more text.
    if (strchr(values, '\n') != nullptr || !split(output, (size_t)(newline - output), nullptr) || !split(values, strlen(values), numbers)) {
        *numbers = (struct nvidia_numbers){};
        return false;
    }
    return true;
}

const char *nvidia_value_name(enum nvidia_value value)
{
    return value_names[value];
}

// ---- clock's list of the clocks the driver supports.

/**
 * @brief Reads @p text as a clock: `^[0-9]+$` in decimal, from 1 to NVIDIA_CLOCK_MAX (C2).
 *
 * @details Takes decimal digits only, and refuses 0 and a number above NVIDIA_CLOCK_MAX. It is
 * needed so that a clock nvidia-smi didn't print as a plain number is never locked. It is used for
 * both clocks of each line of the list.
 *
 * @param[in]  text    The clock's digits; not NUL-terminated.
 * @param[in]  length  How many there are.
 * @param[out] clock   Receives the clock in MHz; set only on success.
 *
 * @retval true   The clock is in @p clock.
 * @retval false  @p text is empty, holds anything but digits, or is out of range.
 */
[[nodiscard]] static bool parse_clock(const char *text, size_t length, unsigned *clock)
{
    if (length == 0) {
        return false;
    }
    unsigned value = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9') {
            return false;
        }
        const unsigned digit = (unsigned)(text[i] - '0');
        if (value > (NVIDIA_CLOCK_MAX - digit) / 10) {
            return false;
        }
        value = value * 10 + digit;
    }
    if (value == 0) {
        return false;
    }
    *clock = value;
    return true;
}

/**
 * @brief Reads a line of the list as "MEMORY, GRAPHICS".
 *
 * @details Splits the line at its first comma, which nvidia-smi follows with a space, and reads
 * each side with parse_clock(). It is needed so that each line is a pair of clocks or an error. It
 * is used for each line of the list.
 *
 * @param[in]  line    The line; not NUL-terminated.
 * @param[in]  length  Its length in bytes.
 * @param[out] pair    Receives the clocks; may be changed even when it fails.
 *
 * @retval true   The line is a pair of clocks, in @p pair.
 * @retval false  It isn't.
 */
[[nodiscard]] static bool parse_pair(const char *line, size_t length, struct nvidia_clocks *pair)
{
    const char *comma = memchr(line, ',', length);
    if (comma == nullptr) {
        return false;
    }
    const size_t memory = (size_t)(comma - line);
    if (memory + 2 > length || line[memory + 1] != ' ') {
        // The comma without the space nvidia-smi writes after it.
        return false;
    }
    return parse_clock(line, memory, &pair->memory) && parse_clock(&line[memory + 2], length - memory - 2, &pair->graphics);
}

enum nvidia_list nvidia_lowest_clocks(const struct program_result *result, struct nvidia_clocks *lowest, size_t *bad)
{
    *lowest = (struct nvidia_clocks){};
    *bad = 0;
    if (result->cut) {
        // The lowest pair may be in what was dropped.
        return NVIDIA_LIST_CUT;
    }
    if (result->length == 0) {
        return NVIDIA_LIST_EMPTY;
    }
    struct nvidia_clocks found = {};
    size_t start = 0;
    for (;;) {
        const char *line = &result->output[start];
        const char *newline = memchr(line, '\n', result->length - start);
        const size_t length = newline != nullptr ? (size_t)(newline - line) : result->length - start;
        struct nvidia_clocks pair;
        if (!parse_pair(line, length, &pair)) {
            *bad = start;
            return NVIDIA_LIST_BAD_LINE;
        }
        if (found.memory == 0 || pair.memory < found.memory || (pair.memory == found.memory && pair.graphics < found.graphics)) {
            found = pair;
        }
        if (newline == nullptr) {
            break;
        }
        // A line break at the very end gives an empty line, a bad one.
        start += length + 1;
    }
    *lowest = found;
    return NVIDIA_LIST_OK;
}
