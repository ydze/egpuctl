// nvidia.h - nvidia-smi's numbers for status: v4's query, and what it printed, read as one
// GPU's values. run's clocks join it in step 13.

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

#endif
