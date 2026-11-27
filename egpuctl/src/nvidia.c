// nvidia.c - nvidia-smi's numbers. See nvidia.h.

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

// The longest first line nvidia_parse_number() reads, with its NUL: far more than any number it
// takes, whose whole part has at most 9 digits (C2)
static constexpr size_t NUMBER_LINE_SIZE = 64;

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

// TEXT as a number, as v4's regular expressions took them: ^[0-9]+$, or with FRACTION
// ^[0-9]+(\.[0-9]+)?$, rounded up to a whole number, as v4's awk rounded the power limit. In
// decimal, up to NVIDIA_NUMBER_MAX (C2). False for anything else.
[[nodiscard]] static bool parse_number(const char *text, bool fraction, unsigned *value)
{
    const char *p = text;
    if (*p < '0' || *p > '9') {
        return false;
    }
    unsigned whole = 0;
    for (; *p >= '0' && *p <= '9'; p++) {
        const unsigned digit = (unsigned)(*p - '0');
        if (whole > (NVIDIA_NUMBER_MAX - digit) / 10) {
            return false;
        }
        whole = whole * 10 + digit;
    }
    bool more = false;   // a fraction that isn't 0
    if (fraction && *p == '.') {
        p++;
        if (*p < '0' || *p > '9') {
            return false;
        }
        for (; *p >= '0' && *p <= '9'; p++) {
            more = more || *p != '0';
        }
    }
    if (*p != '\0') {
        return false;
    }
    if (more) {
        if (whole == NVIDIA_NUMBER_MAX) {
            return false;   // rounded up, it would be past the largest
        }
        whole++;
    }
    *value = whole;
    return true;
}

bool nvidia_parse_number(const struct program_result *result, bool fraction, unsigned *value)
{
    // head -n1 | tr -d ' '
    char line[NUMBER_LINE_SIZE];
    size_t length = 0;
    size_t i = 0;
    for (; i < result->length && result->output[i] != '\n'; i++) {
        if (result->output[i] == ' ') {
            continue;
        }
        if (length == sizeof line - 1) {
            return false;   // longer than any number egpuctl takes (C2)
        }
        line[length++] = result->output[i];
    }
    if (i == result->length && result->cut) {
        return false;   // the first line was cut (C2)
    }
    line[length] = '\0';
    return parse_number(line, fraction, value);
}
