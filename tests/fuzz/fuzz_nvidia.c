// fuzz_nvidia.c - fuzzes nvidia.c's readers of what nvidia-smi printed, each against a naive
// version written another way:
//   - nvidia_parse(), status's query: the input as its output, a header line and one line of
//     values; the values it keeps must rebuild the second line;
//   - nvidia_lowest_clocks(), clock's list of supported clocks (since step 19): the input as
//     what nvidia-smi printed, as program_run() gives it (NUL bytes dropped, the line breaks at
//     its end removed), whole or cut; against a reader that splits the lines first, matches each
//     with ^[0-9]+, [0-9]+$ through regex.h, and then picks the lowest memory clock, and the
//     lowest graphics clock with it, in two passes over all the pairs.

#include <regex.h>

#include "fuzz.h"
#include "nvidia.h"

static regex_t pair_line;   // a line of the list: ^[0-9]+, [0-9]+$

int LLVMFuzzerInitialize(int *, char ***)
{
    if (regcomp(&pair_line, "^[0-9]+, [0-9]+$", REG_EXTENDED | REG_NOSUB) != 0) {
        abort();
    }
    return 0;
}

// ---- status's query

// One line's cells, as nvidia_parse() must split it, counted another way: every byte printable
// ASCII, every comma followed by a space, then the cells between the commas, none empty. VALUES:
// each must fit, and goes there.
[[nodiscard]] static bool naive_cells(const char *line, size_t length,
                                      char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE])
{
    size_t commas = 0;
    for (size_t i = 0; i < length; i++) {
        if (line[i] < 0x20 || line[i] > 0x7e || (line[i] == ',' && (i + 1 == length
                                                                    || line[i + 1] != ' '))) {
            return false;
        }
        commas += line[i] == ',' ? 1 : 0;
    }
    if (commas != NVIDIA_VALUES - 1) {
        return false;
    }
    size_t start = 0;
    for (size_t cell = 0; cell < NVIDIA_VALUES; cell++) {
        const char *comma = memchr(&line[start], ',', length - start);
        const size_t end = comma != nullptr ? (size_t)(comma - line) : length;
        if (end == start || (values != nullptr && end - start >= NVIDIA_VALUE_SIZE)) {
            return false;
        }
        if (values != nullptr) {
            memcpy(values[cell], &line[start], end - start);
            values[cell][end - start] = '\0';
        }
        start = end + 2;
    }
    return true;
}

static void check_query(const char *output)
{
    struct nvidia_numbers numbers;
    memset(&numbers, 'Z', sizeof numbers);
    const bool ok = nvidia_parse(output, &numbers);

    char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE] = {};
    const char *newline = strchr(output, '\n');
    const bool want = newline != nullptr && strchr(newline + 1, '\n') == nullptr
                      && naive_cells(output, (size_t)(newline - output), nullptr)
                      && naive_cells(newline + 1, strlen(newline + 1), values);
    FUZZ_CHECK(ok == want);
    if (!ok) {
        for (size_t i = 0; i < NVIDIA_VALUES; i++) {
            for (size_t c = 0; c < NVIDIA_VALUE_SIZE; c++) {
                FUZZ_CHECK(numbers.values[i][c] == '\0');
            }
        }
        return;
    }
    // The values rebuild nvidia-smi's line
    char line[NVIDIA_VALUES * (NVIDIA_VALUE_SIZE + 2)] = "";
    size_t used = 0;
    for (size_t i = 0; i < NVIDIA_VALUES; i++) {
        FUZZ_CHECK(strcmp(numbers.values[i], values[i]) == 0);
        used += (size_t)snprintf(&line[used], sizeof line - used, "%s%s", i > 0 ? ", " : "",
                                 numbers.values[i]);
    }
    FUZZ_CHECK(strcmp(line, newline + 1) == 0);
}

// ---- clock's list

// DIGITS, LENGTH of them, as a clock: without its leading zeros at most 9 digits, and not 0
[[nodiscard]] static bool naive_clock(const char *digits, size_t length, unsigned *clock)
{
    while (length > 1 && digits[0] == '0') {
        digits++;
        length--;
    }
    char text[10];
    if (length >= sizeof text) {
        return false;
    }
    memcpy(text, digits, length);
    text[length] = '\0';
    const unsigned long value = strtoul(text, nullptr, 10);
    if (value == 0 || value > NVIDIA_CLOCK_MAX) {
        return false;
    }
    *clock = (unsigned)value;
    return true;
}

// The naive reader: every line first, into PAIRS, then the lowest memory clock among them, then
// the lowest graphics clock among those with it
[[nodiscard]] static enum nvidia_list naive_lowest(const struct program_result *result,
                                                   struct nvidia_clocks *lowest, size_t *bad)
{
    *lowest = (struct nvidia_clocks){};
    *bad = 0;
    if (result->cut) {
        return NVIDIA_LIST_CUT;
    }
    if (result->length == 0) {
        return NVIDIA_LIST_EMPTY;
    }
    // A line of the list has at least 4 characters and its line break, so this holds them all
    struct nvidia_clocks *pairs = calloc(result->length / 4 + 1, sizeof pairs[0]);
    if (pairs == nullptr) {
        abort();
    }
    size_t count = 0;
    enum nvidia_list list = NVIDIA_LIST_OK;
    for (size_t start = 0; start <= result->length;) {
        const char *newline = memchr(&result->output[start], '\n', result->length - start);
        const size_t end = newline != nullptr ? (size_t)(newline - result->output)
                                              : result->length;
        char *line = fuzz_string(&result->output[start], end - start);
        const char *comma = strchr(line, ',');
        const bool ok = regexec(&pair_line, line, 0, nullptr, 0) == 0
                        && naive_clock(line, (size_t)(comma - line), &pairs[count].memory)
                        && naive_clock(comma + 2, strlen(comma + 2), &pairs[count].graphics);
        free(line);
        if (!ok) {
            *bad = start;
            list = NVIDIA_LIST_BAD_LINE;
            break;
        }
        count++;
        start = end + 1;
    }
    if (list == NVIDIA_LIST_OK) {
        unsigned memory = NVIDIA_CLOCK_MAX + 1;
        for (size_t i = 0; i < count; i++) {
            memory = pairs[i].memory < memory ? pairs[i].memory : memory;
        }
        unsigned graphics = NVIDIA_CLOCK_MAX + 1;
        for (size_t i = 0; i < count; i++) {
            if (pairs[i].memory == memory && pairs[i].graphics < graphics) {
                graphics = pairs[i].graphics;
            }
        }
        *lowest = (struct nvidia_clocks){ memory, graphics };
    }
    free(pairs);
    return list;
}

static void check_list(const uint8_t *data, size_t size)
{
    static struct program_result result;   // static: it's 64 KB
    result = (struct program_result){ .end = PROGRAM_EXITED };
    for (size_t i = 0; i < size; i++) {
        if (data[i] == '\0') {
            continue;   // bash's $(...) drops NUL bytes, and so does program.c
        }
        if (result.length == sizeof result.output - 1) {
            result.cut = true;
            break;
        }
        result.output[result.length++] = (char)data[i];
    }
    while (result.length > 0 && result.output[result.length - 1] == '\n') {
        result.length--;   // as $(...) removes them
    }
    result.output[result.length] = '\0';
    for (int cut = 0; cut < 2; cut++) {
        result.cut = result.cut || cut == 1;
        struct nvidia_clocks got = { 12345, 12345 };
        struct nvidia_clocks want = { 54321, 54321 };
        size_t got_bad = 12345;
        size_t want_bad = 54321;
        const enum nvidia_list list = nvidia_lowest_clocks(&result, &got, &got_bad);
        FUZZ_CHECK(list == naive_lowest(&result, &want, &want_bad));
        FUZZ_CHECK(got.memory == want.memory && got.graphics == want.graphics
                   && got_bad == want_bad);
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *output = fuzz_text(data, size, &length);
    check_query(output);
    free(output);
    check_list(data, size);
    return 0;
}
