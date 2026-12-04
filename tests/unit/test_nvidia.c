// test_nvidia.c - unit tests for nvidia.c: reading what v4's nvidia-smi query printed, as
// program_run() gives it (its last line breaks removed), and the values' names in the JSON; and
// since step 19 the driver's list of supported clocks, which clock reads for its lowest pair.
// check_status.py runs the query on fake systems, check_clock.py the list, and
// fuzz/fuzz_nvidia.c fuzzes both readers.

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "nvidia.h"

// The header nvidia-smi prints for v4's query
#define HEADER \
    "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], " \
    "clocks.current.memory [MHz], power.draw [W]"

static struct nvidia_numbers numbers;

// nvidia_parse(OUTPUT) must give WANT: the values with " | " between them, or nullptr for
// none, when NUMBERS must be empty.
static void check_parse(int line, const char *output, const char *want)
{
    memset(&numbers, 'Z', sizeof numbers);   // garbage, so what it doesn't clear shows up
    const bool ok = nvidia_parse(output, &numbers);
    char got[NVIDIA_VALUES * (NVIDIA_VALUE_SIZE + 3)] = "";
    size_t used = 0;
    bool empty = true;
    for (size_t i = 0; i < NVIDIA_VALUES; i++) {
        if (ok) {
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s%.*s", i > 0 ? " | " : "",
                                     (int)NVIDIA_VALUE_SIZE, numbers.values[i]);
        }
        for (size_t j = 0; j < NVIDIA_VALUE_SIZE; j++) {
            empty = empty && numbers.values[i][j] == '\0';
        }
    }
    const bool right = want == nullptr ? !ok && empty : ok && strcmp(got, want) == 0;
    if (!check_that(right, line, "nvidia_parse")) {
        printf("  [%.200s]\n  got %d [%s]%s, want [%s]\n", output, ok, got,
               !ok && !empty ? " (not cleared)" : "", want != nullptr ? want : "(none)");
    }
}

#define PARSE(output, want) check_parse(__LINE__, output, want)

static struct program_result result;

// nvidia_lowest_clocks() of OUTPUT, as program_run() gives it, CUT or not, must give WANT, and
// for NVIDIA_LIST_OK the pair MEMORY and GRAPHICS, for NVIDIA_LIST_BAD_LINE the bad line at BAD.
static void check_list(int line, const char *output, bool cut, enum nvidia_list want,
                       unsigned memory, unsigned graphics, size_t bad)
{
    result = (struct program_result){ .end = PROGRAM_EXITED, .cut = cut };
    result.length = strlen(output);
    memcpy(result.output, output, result.length + 1);
    struct nvidia_clocks got = { 12345, 12345 };
    size_t got_bad = 12345;
    const enum nvidia_list list = nvidia_lowest_clocks(&result, &got, &got_bad);
    const bool pair = want == NVIDIA_LIST_OK ? got.memory == memory && got.graphics == graphics
                                             : got.memory == 0 && got.graphics == 0;
    const bool right = list == want && pair && got_bad == (want == NVIDIA_LIST_BAD_LINE ? bad : 0);
    if (!check_that(right, line, "nvidia_lowest_clocks")) {
        printf("  [%.200s]%s: got %d %u %u bad %zu, want %d %u %u bad %zu\n", output,
               cut ? " cut" : "", (int)list, got.memory, got.graphics, got_bad, (int)want, memory,
               graphics, bad);
    }
}

#define LOWEST(output, memory, graphics) \
    check_list(__LINE__, output, false, NVIDIA_LIST_OK, memory, graphics, 0)
#define BAD(output, at) check_list(__LINE__, output, false, NVIDIA_LIST_BAD_LINE, 0, 0, at)

// A list as long as this laptop's, about 18 KB: for each memory clock the laptop's driver
// lists, graphics clocks from MAX down to 180 MHz in steps of 7 and 8 MHz, as it lists them
static char long_list[PROGRAM_OUTPUT_SIZE];

static void make_long_list(void)
{
    static const unsigned memory[] = { 14001, 13801, 7001, 810, 405 };
    size_t used = 0;
    for (size_t m = 0; m < sizeof memory / sizeof memory[0]; m++) {
        const unsigned top = memory[m] == 405 ? 885 : 3090;
        for (unsigned step = 0;; step++) {
            const unsigned graphics = top - step * 15 / 2;
            if (graphics < 180) {
                break;
            }
            used += (size_t)snprintf(&long_list[used], sizeof long_list - used, "%s%u, %u",
                                     used > 0 ? "\n" : "", memory[m], graphics);
        }
    }
}

int main(void)
{
    // This laptop, locked and idle, and values nvidia-smi can't read
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", "4 | 4 | P8 | 210 MHz | 405 MHz | 9.87 W");
    PARSE(HEADER "\n4, 4, P0, 2000 MHz, 13801 MHz, [N/A]",
          "4 | 4 | P0 | 2000 MHz | 13801 MHz | [N/A]");
    PARSE(HEADER "\n[Not Supported], [Not Supported], P8, 0 MHz, 0 MHz, [Unknown Error]",
          "[Not Supported] | [Not Supported] | P8 | 0 MHz | 0 MHz | [Unknown Error]");
    PARSE("a, b, c, d, e, f\n1, 2, 3, 4, 5, 6", "1 | 2 | 3 | 4 | 5 | 6");   // any header

    // The longest value kept, and one more
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 0123456789012345678901234567890",
          "4 | 4 | P8 | 210 MHz | 405 MHz | 0123456789012345678901234567890");
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 01234567890123456789012345678901", nullptr);

    // Not one GPU's values
    PARSE("", nullptr);
    PARSE(HEADER, nullptr);
    PARSE(HEADER "\n", nullptr);
    PARSE("No devices were found", nullptr);
    PARSE("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make "
          "sure that the latest NVIDIA driver is installed and running.", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W",
          nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W\n", nullptr);
    PARSE("\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE("a, b, c, d, e\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE("a, b, c, d, e, f, g\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W, 70", nullptr);
    PARSE(HEADER "\n4, , P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE(HEADER "\n, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, ", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz,", nullptr);
    PARSE(HEADER "\n4,4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE("a, b, c, d, e,f\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W\r", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210\tMHz, 405 MHz, 9.87 W", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 \xc2\xb5W", nullptr);
    PARSE(HEADER "\x1b\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);

    // The names in the JSON
    static const char *const names[] = { "link_gen", "link_width", "pstate", "graphics_clock",
                                         "memory_clock", "power_draw" };
    static_assert(sizeof names / sizeof names[0] == NVIDIA_VALUES);
    for (size_t i = 0; i < NVIDIA_VALUES; i++) {
        CHECK(strcmp(nvidia_value_name((enum nvidia_value)i), names[i]) == 0);
    }

    // clock's list (since step 19): this laptop's, the lowest pair last, as its driver lists it
    make_long_list();
    CHECK(strlen(long_list) > 16384 && strlen(long_list) < PROGRAM_OUTPUT_SIZE - 1);
    LOWEST(long_list, 405, 180);
    LOWEST("14001, 3090\n14001, 3082\n405, 187\n405, 180", 405, 180);
    LOWEST("405, 180", 405, 180);

    // The lowest memory clock first, then the lowest graphics clock listed with it, wherever
    // they are in the list
    LOWEST("405, 180\n14001, 3090", 405, 180);
    LOWEST("405, 885\n405, 180\n405, 187", 405, 180);
    LOWEST("810, 100\n405, 180", 405, 180);
    LOWEST("405, 180\n810, 100", 405, 180);
    LOWEST("405, 187\n405, 180\n810, 100\n14001, 1", 405, 180);
    LOWEST("405, 180\n405, 180", 405, 180);

    // In decimal, from 1 to NVIDIA_CLOCK_MAX; leading zeros don't count
    LOWEST("0405, 00180", 405, 180);
    LOWEST("1, 1", 1, 1);
    LOWEST("999999999, 999999999", 999999999, 999999999);
    LOWEST("000000000000000999999999, 7", 999999999, 7);
    BAD("1000000000, 180", 0);
    BAD("405, 4294967296", 0);
    BAD("0, 180", 0);
    BAD("405, 0", 0);
    BAD("405, 000", 0);

    // No list
    check_list(__LINE__, "", false, NVIDIA_LIST_EMPTY, 0, 0, 0);
    check_list(__LINE__, "405, 180", true, NVIDIA_LIST_CUT, 0, 0, 0);
    check_list(__LINE__, "", true, NVIDIA_LIST_CUT, 0, 0, 0);

    // Lines that aren't "MEMORY, GRAPHICS": the first one is where it starts
    BAD("No devices were found", 0);
    BAD("memory [MHz], graphics [MHz]\n405, 180", 0);
    BAD("405 MHz, 180 MHz", 0);
    BAD("[N/A], [N/A]", 0);
    BAD("405,180", 0);
    BAD("405 , 180", 0);
    BAD("405,  180", 0);
    BAD(" 405, 180", 0);
    BAD("405, 180 ", 0);
    BAD("405, 180, 7", 0);
    BAD("405, ", 0);
    BAD("405,", 0);
    BAD(", 180", 0);
    BAD("405", 0);
    BAD("-405, 180", 0);
    BAD("+405, 180", 0);
    BAD("0x10, 180", 0);
    BAD("405, 180\r", 0);
    BAD("405\t, 180", 0);
    BAD("405, 180\n810, x", 9);
    BAD("405, 180\n810, 180\nAll done.", 18);
    BAD("\n405, 180", 0);
    BAD("405, 180\n\n810, 180", 9);
    BAD("405, 180\n", 9);   // program_run() removes it; one that is there is an empty line

    return check_summary();
}
