// test_nvidia.c - unit tests for nvidia.c: reading what v4's nvidia-smi query printed, as
// program_run() gives it (its last line breaks removed), and the values' names in the JSON; and
// the numbers run's clocks read. check_status.py runs the query on fake systems, check_run.py
// the clocks, and fuzz/fuzz_nvidia.c fuzzes both readers.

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

// nvidia_parse_number() of OUTPUT, as program_run() gives it, must give WANT, or fail if WANT is
// -1: with FRACTION as for the power limit, without it as for the clocks.
static void check_number(int line, const char *output, bool cut, bool fraction, long long want)
{
    result = (struct program_result){ .end = PROGRAM_EXITED, .cut = cut };
    result.length = strlen(output);
    memcpy(result.output, output, result.length + 1);
    unsigned value = 12345;
    const bool ok = nvidia_parse_number(&result, fraction, &value);
    const bool right = want < 0 ? !ok && value == 12345 : ok && value == want;
    if (!check_that(right, line, "nvidia_parse_number")) {
        printf("  [%s]%s%s: got %d %u, want %lld\n", output, cut ? " cut" : "",
               fraction ? " with a fraction" : "", ok, value, want);
    }
}

#define WATTS(output, want) check_number(__LINE__, output, false, true, want)
#define MHZ(output, want) check_number(__LINE__, output, false, false, want)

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

    // The power limit, rounded up to whole watts as v4's awk did, and the clocks in MHz
    WATTS("63.00", 63);
    WATTS("62.50", 63);
    WATTS("70.000001", 71);
    WATTS("0.0", 0);
    WATTS("0.01", 1);
    WATTS("63", 63);
    MHZ("3090", 3090);
    MHZ("14001", 14001);
    MHZ("0", 0);

    // head -n1 | tr -d ' ': the first line, without its spaces, wherever they are
    WATTS(" 63.00", 63);
    WATTS("6 3 . 5", 64);
    WATTS("63.00\n70.00", 63);
    MHZ("3090\nNo devices were found", 3090);
    WATTS("\n63.00", -1);

    // Not v4's numbers: ^[0-9]+$, and with a fraction ^[0-9]+(\.[0-9]+)?$
    WATTS("", -1);
    WATTS("[N/A]", -1);
    WATTS("63.", -1);
    WATTS(".5", -1);
    WATTS("63.0.0", -1);
    WATTS("-63", -1);
    WATTS("+63", -1);
    WATTS("63 W", -1);
    WATTS("6e1", -1);
    WATTS("63,00", -1);
    WATTS("63.00\t", -1);
    MHZ("3090.0", -1);
    MHZ("0x10", -1);

    // In decimal, up to NVIDIA_NUMBER_MAX, rounded up too; leading zeros don't count
    MHZ("0999", 999);
    MHZ("999999999", 999999999);
    MHZ("000000000000000999999999", 999999999);
    MHZ("1000000000", -1);
    MHZ("4294967296", -1);
    MHZ("99999999999999999999999", -1);
    WATTS("999999998.5", 999999999);
    WATTS("999999999.0", 999999999);
    WATTS("999999999.1", -1);

    // A first line longer than any number taken, or cut (C2)
    char longest[64];
    memset(longest, '0', sizeof longest - 2);
    longest[sizeof longest - 2] = '7';
    longest[sizeof longest - 1] = '\0';
    MHZ(longest, 7);   // 63 characters
    char longer[65];
    memset(longer, '0', sizeof longer - 2);
    longer[sizeof longer - 2] = '7';
    longer[sizeof longer - 1] = '\0';
    MHZ(longer, -1);   // 64
    check_number(__LINE__, "3090", true, false, -1);
    check_number(__LINE__, "3090\n12", true, false, 3090);   // only a later line was cut

    return check_summary();
}
