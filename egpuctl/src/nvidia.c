// nvidia.c - what nvidia-smi prints. See nvidia.h.

#include "nvidia.h"

#include <string.h>

#define ARRAY_SIZE(array) (sizeof (array) / sizeof (array)[0])

// The names in status's JSON; nvidia-smi's own differ between its versions.
static const char *const value_names[] = {
    [NVIDIA_LINK_GEN] = "link_gen",
    [NVIDIA_LINK_WIDTH] = "link_width",
    [NVIDIA_PSTATE] = "pstate",
    [NVIDIA_GRAPHICS_CLOCK] = "graphics_clock",
    [NVIDIA_MEMORY_CLOCK] = "memory_clock",
    [NVIDIA_POWER_DRAW] = "power_draw",
};
static_assert(ARRAY_SIZE(value_names) == NVIDIA_VALUES, "a name for every value");

// nvidia-smi answers within a second, or a few while the driver starts the GPU. A GPU that
// hangs keeps it waiting in the driver, which the limit ends (R1).
static constexpr unsigned QUERY_LIMIT = 20;

bool nvidia_query(struct program_result *result)
{
    return program_run(PROGRAM_NVIDIA_SMI,
                       (const char *const[]){ "--query-gpu=pcie.link.gen.current,"
                                              "pcie.link.width.current,pstate,clocks.gr,"
                                              "clocks.mem,power.draw",
                                              "--format=csv", nullptr },
                       PROGRAM_STDOUT_STDERR, QUERY_LIMIT, result);
}

// Splits LINE, LENGTH bytes, into its cells at each ", ". True if there are NVIDIA_VALUES of
// them, none empty, all printable ASCII. NUMBERS gets them, and then each must fit; for the
// header it is nullptr, and only the cells are counted.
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
        if (size == 0 || count == NVIDIA_VALUES
            || (numbers != nullptr && size >= NVIDIA_VALUE_SIZE)) {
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
            return false;   // a comma without the space nvidia-smi writes after it
        }
        start = end + 2;
    }
}

bool nvidia_parse(const char *output, struct nvidia_numbers *numbers)
{
    *numbers = (struct nvidia_numbers){};
    const char *newline = strchr(output, '\n');
    if (newline == nullptr) {
        return false;   // no line of values: an error message, say
    }
    const char *values = newline + 1;
    if (strchr(values, '\n') != nullptr                       // more than one GPU, or more text
        || !split(output, (size_t)(newline - output), nullptr)
        || !split(values, strlen(values), numbers)) {
        *numbers = (struct nvidia_numbers){};
        return false;
    }
    return true;
}

const char *nvidia_value_name(enum nvidia_value value)
{
    return value_names[value];
}

// ---- clock's list of supported clocks (since step 19)

// TEXT, LENGTH bytes, as a clock: ^[0-9]+$ in decimal, from 1 to NVIDIA_CLOCK_MAX (C2)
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

// LINE, LENGTH bytes, as "MEMORY, GRAPHICS"
[[nodiscard]] static bool parse_pair(const char *line, size_t length, struct nvidia_clocks *pair)
{
    const char *comma = memchr(line, ',', length);
    if (comma == nullptr) {
        return false;
    }
    const size_t memory = (size_t)(comma - line);
    if (memory + 2 > length || line[memory + 1] != ' ') {
        return false;   // the comma without the space nvidia-smi writes after it
    }
    return parse_clock(line, memory, &pair->memory)
           && parse_clock(&line[memory + 2], length - memory - 2, &pair->graphics);
}

enum nvidia_list nvidia_lowest_clocks(const struct program_result *result,
                                      struct nvidia_clocks *lowest, size_t *bad)
{
    *lowest = (struct nvidia_clocks){};
    *bad = 0;
    if (result->cut) {
        return NVIDIA_LIST_CUT;   // the lowest pair may be in what was dropped
    }
    if (result->length == 0) {
        return NVIDIA_LIST_EMPTY;
    }
    struct nvidia_clocks found = {};
    size_t start = 0;
    for (;;) {
        const char *line = &result->output[start];
        const char *newline = memchr(line, '\n', result->length - start);
        const size_t length = newline != nullptr ? (size_t)(newline - line)
                                                 : result->length - start;
        struct nvidia_clocks pair;
        if (!parse_pair(line, length, &pair)) {
            *bad = start;
            return NVIDIA_LIST_BAD_LINE;
        }
        if (found.memory == 0 || pair.memory < found.memory
            || (pair.memory == found.memory && pair.graphics < found.graphics)) {
            found = pair;
        }
        if (newline == nullptr) {
            break;
        }
        start += length + 1;   // a line break at the very end gives an empty line, a bad one
    }
    *lowest = found;
    return NVIDIA_LIST_OK;
}

