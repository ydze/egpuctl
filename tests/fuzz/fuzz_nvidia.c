/**
 * @file fuzz_nvidia.c
 * @brief Fuzz target of nvidia.c: its readers of what nvidia-smi printed, nvidia_parse() and
 * nvidia_lowest_clocks(), each against a naive version written another way.
 *
 * @details nvidia_parse(), which reads status's query, gets the input as its output, a header
 * line and one line of values; the values it keeps must rebuild the second line.
 * nvidia_lowest_clocks(), which reads clock's list of supported clocks, gets the input as
 * program_run() gives what nvidia-smi printed, its NUL bytes dropped and the line breaks at its
 * end removed, whole and cut. It is checked against a reader that splits the lines first, matches
 * each with ^[0-9]+, [0-9]+$ through regex.h, and then picks the lowest memory clock, and the
 * lowest graphics clock with it, in two passes over all the pairs. It is needed because status puts
 * these values in its JSON, and clock --lock low, which runs as root, locks the GPU's clocks at the
 * pair it picks: an output no test thought of must neither overrun a buffer nor give a pair the
 * driver doesn't list (C2, C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see nvidia.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <regex.h>

#include "fuzz.h"
#include "nvidia.h"

/** @brief A line of the list of supported clocks: ^[0-9]+, [0-9]+$. */
static regex_t pair_line;

int LLVMFuzzerInitialize(int *, char ***)
{
    if (regcomp(&pair_line, "^[0-9]+, [0-9]+$", REG_EXTENDED | REG_NOSUB) != 0) {
        abort();
    }
    return 0;
}

// ---- status's query

/**
 * @brief Splits one line of the query's output into its cells, as nvidia_parse() must, counted
 * another way.
 *
 * @details Checks that every byte is printable ASCII and every comma is followed by a space,
 * counts the commas, then takes the cells between them, none empty. It is needed as the naive
 * version nvidia_parse() is checked against. It is used by check_query() on the header line and
 * on the line of values.
 *
 * @param[in]  line    The line, without its line break.
 * @param[in]  length  Its length.
 * @param[out] values  Receives the cells, each of which must fit; nullptr to only check the line.
 *
 * @retval true   The line has NVIDIA_VALUES cells, and each fits.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool naive_cells(const char *line, size_t length, char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE])
{
    size_t commas = 0;
    for (size_t i = 0; i < length; i++) {
        if (line[i] < 0x20 || line[i] > 0x7e || (line[i] == ',' && (i + 1 == length || line[i + 1] != ' '))) {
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

/**
 * @brief Checks nvidia_parse() on the input as the query's output, against naive_cells().
 *
 * @details The output must be two lines, each of the right cells; then the values it keeps must
 * be the second line's cells, and rebuild that line. After a failure every value must be empty.
 * It is needed because status puts these values in its JSON. It runs first for each input.
 *
 * @param[in] output  The input as text.
 */
static void check_query(const char *output)
{
    struct nvidia_numbers numbers;
    memset(&numbers, 'Z', sizeof numbers);
    const bool ok = nvidia_parse(output, &numbers);

    char values[NVIDIA_VALUES][NVIDIA_VALUE_SIZE] = {};
    const char *newline = strchr(output, '\n');
    const bool want = newline != nullptr && strchr(newline + 1, '\n') == nullptr && naive_cells(output, (size_t)(newline - output), nullptr) && naive_cells(newline + 1, strlen(newline + 1), values);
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
        used += (size_t)snprintf(&line[used], sizeof line - used, "%s%s", i > 0 ? ", " : "", numbers.values[i]);
    }
    FUZZ_CHECK(strcmp(line, newline + 1) == 0);
}

// ---- clock's list

/**
 * @brief Reads @p length digits at @p digits as a clock.
 *
 * @details Without its leading zeros a clock has at most 9 digits, and it isn't 0. It is needed
 * by naive_lowest() for both clocks of each line.
 *
 * @param[in]  digits  The digits.
 * @param[in]  length  How many.
 * @param[out] clock   Receives the clock, in MHz; left as it was on failure.
 *
 * @retval true   They are a clock.
 * @retval false  They aren't.
 */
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

/**
 * @brief nvidia_lowest_clocks() written another way.
 *
 * @details Reads every line first, into a list of pairs, then picks the lowest memory clock
 * among them, then the lowest graphics clock among the pairs with it. A cut output and an empty
 * one fail first; a line that isn't a pair fails at its start. It is needed as the naive version
 * nvidia_lowest_clocks() is checked against. It is used by check_list().
 *
 * @param[in]  result  The output, as program_run() keeps it.
 * @param[out] lowest  Receives the pair; zero on failure.
 * @param[out] bad     Receives where the line that isn't a pair starts, or 0.
 *
 * @return What nvidia_lowest_clocks() must return.
 */
[[nodiscard]] static enum nvidia_list naive_lowest(const struct program_result *result, struct nvidia_clocks *lowest, size_t *bad)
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
        const size_t end = newline != nullptr ? (size_t)(newline - result->output) : result->length;
        char *line = fuzz_string(&result->output[start], end - start);
        const char *comma = strchr(line, ',');
        const bool ok = regexec(&pair_line, line, 0, nullptr, 0) == 0 && naive_clock(line, (size_t)(comma - line), &pairs[count].memory) && naive_clock(comma + 2, strlen(comma + 2), &pairs[count].graphics);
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
        *lowest = (struct nvidia_clocks){
            .memory = memory,
            .graphics = graphics,
        };
    }
    free(pairs);
    return list;
}

/**
 * @brief Checks nvidia_lowest_clocks() on the input as what nvidia-smi printed, against
 * naive_lowest().
 *
 * @details Keeps the input as program_run() keeps a program's output: its NUL bytes dropped, as
 * bash's $(...) drops them, cut at PROGRAM_OUTPUT_SIZE, and the line breaks at its end removed.
 * Then reads it whole and as cut. It is needed because clock --lock low locks the clocks at the
 * pair this picks. It runs for each input, after check_query().
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void check_list(const uint8_t *data, size_t size)
{
    // Static, as it is 64 KB
    static struct program_result result;
    result = (struct program_result){
        .end = PROGRAM_EXITED,
    };
    for (size_t i = 0; i < size; i++) {
        // bash's $(...) drops NUL bytes, and so does program.c
        if (data[i] == '\0') {
            continue;
        }
        if (result.length == sizeof result.output - 1) {
            result.cut = true;
            break;
        }
        result.output[result.length++] = (char)data[i];
    }
    // As $(...) removes them
    while (result.length > 0 && result.output[result.length - 1] == '\n') {
        result.length--;
    }
    result.output[result.length] = '\0';
    for (int cut = 0; cut < 2; cut++) {
        result.cut = result.cut || cut == 1;
        struct nvidia_clocks got = {
            .memory = 12345,
            .graphics = 12345,
        };
        struct nvidia_clocks want = {
            .memory = 54321,
            .graphics = 54321,
        };
        size_t got_bad = 12345;
        size_t want_bad = 54321;
        const enum nvidia_list list = nvidia_lowest_clocks(&result, &got, &got_bad);
        FUZZ_CHECK(list == naive_lowest(&result, &want, &want_bad));
        FUZZ_CHECK(got.memory == want.memory && got.graphics == want.graphics && got_bad == want_bad);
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
