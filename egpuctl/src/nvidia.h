// nvidia.h - what nvidia-smi prints: for status, v4's query and what it printed, read as one
// GPU's values; for clock (since step 19), the list of clocks the driver supports, read for its
// lowest pair.

#ifndef EGPUCTL_NVIDIA_H
#define EGPUCTL_NVIDIA_H

#include <stddef.h>

#include "program.h"

// v4's query, in its order
enum nvidia_value {
    NVIDIA_LINK_GEN,         // pcie.link.gen.current
    NVIDIA_LINK_WIDTH,       // pcie.link.width.current
    NVIDIA_PSTATE,           // pstate
    NVIDIA_GRAPHICS_CLOCK,   // clocks.gr
    NVIDIA_MEMORY_CLOCK,     // clocks.mem
    NVIDIA_POWER_DRAW,       // power.draw
};
constexpr size_t NVIDIA_VALUES = NVIDIA_POWER_DRAW + 1;

// The longest value kept, with its NUL, such as "210 MHz", "9.87 W" or "[Not Supported]"
constexpr size_t NVIDIA_VALUE_SIZE = 32;

struct nvidia_numbers {
    char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE];   // as nvidia-smi printed them, with units
};

// Runs v4's query, nvidia-smi --query-gpu=... --format=csv, which prints a header line, then a
// line of values for each GPU. RESULT gets what it printed, stdout and stderr in the order
// written, as v4 showed both. True if it exited with 0.
[[nodiscard]] bool nvidia_query(struct program_result *result);

// Reads OUTPUT, what the query printed, as one GPU's values: the header line, then one line,
// each of NVIDIA_VALUES cells that ", " splits, and each value printable ASCII that fits.
// False if it is anything else, such as nvidia-smi's error message or the lines of two GPUs;
// NUMBERS is then empty.
[[nodiscard]] bool nvidia_parse(const char *output, struct nvidia_numbers *numbers);

// The value's name in status's JSON, such as "graphics_clock"
[[nodiscard]] const char *nvidia_value_name(enum nvidia_value value);

// The highest clock nvidia_lowest_clocks() takes, in MHz: far above any GPU's (C2)
constexpr unsigned NVIDIA_CLOCK_MAX = 999999999;

// A memory clock and a graphics clock, in MHz
struct nvidia_clocks {
    unsigned memory;
    unsigned graphics;
};

// What nvidia_lowest_clocks() made of the list
enum nvidia_list {
    NVIDIA_LIST_OK,
    NVIDIA_LIST_CUT,        // it was longer than program.c keeps (C2)
    NVIDIA_LIST_EMPTY,      // it has no line at all
    NVIDIA_LIST_BAD_LINE,   // a line isn't a pair of clocks
};

// Reads RESULT, what nvidia-smi --query-supported-clocks=memory,graphics
// --format=csv,noheader,nounits printed on stdout, as program_run() gives it: one line for each
// pair of clocks the driver supports, "MEMORY, GRAPHICS", each clock a whole number of MHz, from
// 1 to NVIDIA_CLOCK_MAX, in decimal, as ^[0-9]+$ finds it. LOWEST gets the lowest memory clock
// listed, and the lowest graphics clock listed with it; nothing else counts, not even the
// order. For NVIDIA_LIST_BAD_LINE, *BAD is where the first line egpuctl can't read starts in
// RESULT's output. Any other result leaves LOWEST zero.
[[nodiscard]] enum nvidia_list nvidia_lowest_clocks(const struct program_result *result,
                                                    struct nvidia_clocks *lowest, size_t *bad);

#endif
