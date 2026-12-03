// nvidia.h - nvidia-smi's numbers: for status, v4's query and what it printed, read as one GPU's
// values; and the number one of v4's queries gives, which run's low and p0 read (since step 15,
// from run.c). Since step 18 nothing calls nvidia_parse_number(): low and p0 went with run's
// CLOCKS, and step 19's clock command is to read the driver's clocks with it or replace it.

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

// The largest number nvidia_parse_number() takes, far above any clock in MHz or power in W (C2)
constexpr unsigned NVIDIA_NUMBER_MAX = 999999999;

// For v4's clocks, $(nvidia-smi --query-gpu=... --format=csv,noheader,nounits 2>/dev/null
// | head -n1 | tr -d ' ') and its regular expression: the first line of RESULT, what nvidia-smi
// printed on stdout, without its spaces, as ^[0-9]+$, or with FRACTION ^[0-9]+(\.[0-9]+)?$
// rounded up to a whole number, as v4's awk rounded the power limit. In decimal, up to
// NVIDIA_NUMBER_MAX, into VALUE. False for anything else, a first line that was cut too (C2).
[[nodiscard]] bool nvidia_parse_number(const struct program_result *result, bool fraction,
                                       unsigned *value);

#endif
