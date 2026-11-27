// fuzz_nvidia.c - fuzzes nvidia.c's readers of what nvidia-smi printed, each against a naive
// version written another way:
//   - nvidia_parse(), status's query: the input as its output, a header line and one line of
//     values; the values it keeps must rebuild the second line;
//   - nvidia_parse_number(), run's clocks: the input as the output of one of v4's queries, as
//     program_run() gives it (NUL bytes dropped, the line breaks at its end removed), whole or
//     cut; against v4's own pipeline, head -n1 | tr -d ' ', and its regular expressions through
//     regex.h, then the number in decimal, rounded up, up to NVIDIA_NUMBER_MAX.

#include <regex.h>

#include "fuzz.h"
#include "nvidia.h"

static regex_t whole;      // v4's ^[0-9]+$, for the clocks
static regex_t fraction;   // v4's ^[0-9]+(\.[0-9]+)?$, for the power limit

int LLVMFuzzerInitialize(int *, char ***)
{
    if (regcomp(&whole, "^[0-9]+$", REG_EXTENDED | REG_NOSUB) != 0
        || regcomp(&fraction, "^[0-9]+(\\.[0-9]+)?$", REG_EXTENDED | REG_NOSUB) != 0) {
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

// ---- run's clocks

// v4's way: the first line, without its spaces; then its regular expression; then the number
// in decimal, its whole part at most NVIDIA_NUMBER_MAX, rounded up when the fraction isn't 0.
// egpuctl adds what C2 needs: a first line that was cut, or is longer than 63 characters without
// its spaces, gives no number.
[[nodiscard]] static bool naive_number(const struct program_result *result, bool with_fraction,
                                       unsigned *value)
{
    const char *newline = memchr(result->output, '\n', result->length);
    const size_t length = newline != nullptr ? (size_t)(newline - result->output) : result->length;
    if (newline == nullptr && result->cut) {
        return false;
    }
    char *line = fuzz_string(result->output, length);
    size_t kept = 0;
    for (size_t i = 0; i < length; i++) {
        if (line[i] != ' ') {
            line[kept++] = line[i];
        }
    }
    line[kept] = '\0';
    bool ok = kept <= 63 && regexec(with_fraction ? &fraction : &whole, line, 0, nullptr, 0) == 0;
    if (ok) {
        const char *digits = line;
        while (digits[0] == '0' && digits[1] >= '0' && digits[1] <= '9') {
            digits++;
        }
        const size_t count = strspn(digits, "0123456789");
        const char *rest = &digits[count];
        const bool up = rest[0] == '.' && strspn(&rest[1], "0") != strlen(&rest[1]);
        const unsigned long long n = count <= 9 ? strtoull(digits, nullptr, 10) + (up ? 1 : 0)
                                                : NVIDIA_NUMBER_MAX + 1ull;
        ok = n <= NVIDIA_NUMBER_MAX;
        if (ok) {
            *value = (unsigned)n;
        }
    }
    free(line);
    return ok;
}

static void check_number(const uint8_t *data, size_t size)
{
    static struct program_result result;   // static: it's over 8 KB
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
        for (int with_fraction = 0; with_fraction < 2; with_fraction++) {
            unsigned got = 12345;
            unsigned want = 12345;
            const bool ok = nvidia_parse_number(&result, with_fraction == 1, &got);
            FUZZ_CHECK(ok == naive_number(&result, with_fraction == 1, &want) && got == want);
        }
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *output = fuzz_text(data, size, &length);
    check_query(output);
    free(output);
    check_number(data, size);
    return 0;
}
