// nvidia.c - nvidia-smi's numbers for status. See nvidia.h.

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
