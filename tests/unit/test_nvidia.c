// test_nvidia.c - unit tests for nvidia.c: reading what v4's nvidia-smi query printed, as
// program_run() gives it (its last line breaks removed), and the values' names in the JSON.
// check_status.py runs the query on fake systems.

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

    return check_summary();
}
