/**
 * @file nvidia.h
 * @brief What nvidia-smi prints: for status, the query read as one GPU's values; for clock, the
 * list of the clocks the driver supports, read for its lowest pair.
 *
 * @details Runs the query of the GPU's link, P-state, clocks and power, and reads what nvidia-smi
 * printed as one GPU's values, each kept as nvidia-smi wrote it, with its unit. It also reads the
 * list of memory and graphics clocks the driver supports, and finds the lowest memory clock and
 * the lowest graphics clock listed with it. Both readers take only what nvidia-smi prints when all
 * is well, so that an error message, a second GPU or a list cut short is an error, never values
 * acted on. They are needed because status puts these values in its JSON, and clock --lock low
 * locks the clocks at the lowest pair. They are used by status with the driver loaded, and by
 * clock --lock low.
 *
 * @see nvidia.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_NVIDIA_H
#define EGPUCTL_NVIDIA_H

#include <stddef.h>

#include "program.h"

/** @brief The values the query asks for, in its order, with nvidia-smi's names for them. */
enum nvidia_value {
    /** pcie.link.gen.current. */
    NVIDIA_LINK_GEN,
    /** pcie.link.width.current. */
    NVIDIA_LINK_WIDTH,
    /** pstate. */
    NVIDIA_PSTATE,
    /** clocks.gr. */
    NVIDIA_GRAPHICS_CLOCK,
    /** clocks.mem. */
    NVIDIA_MEMORY_CLOCK,
    /** power.draw. */
    NVIDIA_POWER_DRAW,
};

/** @brief How many values the query asks for. */
constexpr size_t NVIDIA_VALUES = NVIDIA_POWER_DRAW + 1;

/**
 * @brief Room for one value, its NUL included; nvidia-smi's are shorter, such as "210 MHz",
 * "9.87 W" or "[Not Supported]".
 */
constexpr size_t NVIDIA_VALUE_SIZE = 32;

/** @brief One GPU's values, as the query printed them. */
struct nvidia_numbers {
    /** Each value as nvidia-smi printed it, with its unit; by enum nvidia_value. */
    char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE];
};

/**
 * @brief Runs the query: nvidia-smi --query-gpu=... --format=csv.
 *
 * @details nvidia-smi prints a header line, then a line of values for each GPU; @p result gets
 * stdout and stderr in the order written, so that an error nvidia-smi prints can be shown in its
 * place among the other lines. It is needed for the numbers status shows. It is used by status once
 * the driver is loaded, the GPU answers and its link is locked, as only then may nvidia-smi wake
 * the GPU.
 *
 * @param[out] result  Receives what nvidia-smi printed, and how it ended.
 *
 * @retval true   nvidia-smi exited with 0.
 * @retval false  It didn't; @p result says how it ended.
 */
[[nodiscard]] bool nvidia_query(struct program_result *result);

/**
 * @brief Reads what the query printed as one GPU's values.
 *
 * @details Takes the header line, then exactly one line of values, each line NVIDIA_VALUES cells
 * with ", " between them, and each value printable ASCII that fits NVIDIA_VALUE_SIZE. It is needed
 * so that status puts in its JSON only values nvidia-smi printed for one GPU; the lines status
 * shows are nvidia-smi's own, whatever they are. It is used by status after nvidia_query(), and by
 * the unit tests and the fuzzer, which give it any text.
 *
 * @param[in]  output   What the query printed, NUL-terminated.
 * @param[out] numbers  Receives the values; empty when it fails.
 *
 * @retval true   The values are in @p numbers.
 * @retval false  @p output is anything else, such as nvidia-smi's error message or the lines of
 *                two GPUs.
 */
[[nodiscard]] bool nvidia_parse(const char *output, struct nvidia_numbers *numbers);

/**
 * @brief Gives the name of @p value in status's JSON, such as "graphics_clock".
 *
 * @details Returns egpuctl's own name for the value, as nvidia-smi's names differ between its
 * versions. It is needed so that the JSON's names stay the same whatever nvidia-smi is installed.
 * It is used when status writes the numbers in JSON.
 *
 * @param[in] value  The value.
 *
 * @return The name, a string that lives as long as the program.
 */
[[nodiscard]] const char *nvidia_value_name(enum nvidia_value value);

/** @brief The highest clock nvidia_lowest_clocks() takes, in MHz: far above any GPU's (C2). */
constexpr unsigned NVIDIA_CLOCK_MAX = 999999999;

/** @brief A memory clock and a graphics clock. */
struct nvidia_clocks {
    /** The memory clock, in MHz. */
    unsigned memory;
    /** The graphics clock, in MHz. */
    unsigned graphics;
};

/** @brief What nvidia_lowest_clocks() made of the list. */
enum nvidia_list {
    /** The lowest pair was found. */
    NVIDIA_LIST_OK,
    /** The list was longer than program.c keeps (C2). */
    NVIDIA_LIST_CUT,
    /** It has no line at all. */
    NVIDIA_LIST_EMPTY,
    /** A line isn't a pair of clocks. */
    NVIDIA_LIST_BAD_LINE,
};

/**
 * @brief Finds the lowest pair of clocks in the list of the clocks the driver supports.
 *
 * @details Reads what nvidia-smi --query-supported-clocks=memory,graphics
 * --format=csv,noheader,nounits printed on stdout: one line for each pair of clocks the driver
 * supports, "MEMORY, GRAPHICS", each clock a whole number of MHz from 1 to NVIDIA_CLOCK_MAX, in
 * decimal digits alone (`^[0-9]+$`). The lowest memory clock listed is taken, and the lowest
 * graphics clock listed with it; nothing else counts, not even the order. It is needed so that
 * clock --lock low locks only clocks the driver says it supports. It is used by clock --lock low,
 * and by the unit tests and the fuzzer, which give it any list.
 *
 * @param[in]  result  What nvidia-smi printed, as program_run() gives it.
 * @param[out] lowest  Receives the lowest pair; zero unless the list was read.
 * @param[out] bad     For NVIDIA_LIST_BAD_LINE, receives where the first line egpuctl can't read
 *                     starts in @p result's output; 0 otherwise.
 *
 * @retval NVIDIA_LIST_OK        The lowest pair is in @p lowest.
 * @retval NVIDIA_LIST_CUT       The list was cut, so the lowest pair may be in what was dropped.
 * @retval NVIDIA_LIST_EMPTY     The list has no line.
 * @retval NVIDIA_LIST_BAD_LINE  A line isn't a pair of clocks; @p bad says where it starts.
 */
[[nodiscard]] enum nvidia_list nvidia_lowest_clocks(const struct program_result *result, struct nvidia_clocks *lowest, size_t *bad);

#endif
