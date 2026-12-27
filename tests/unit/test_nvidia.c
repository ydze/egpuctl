/**
 * @file test_nvidia.c
 * @brief Unit test of nvidia.c: what status's nvidia-smi query printed, the values' names in the
 * JSON, and the driver's list of supported clocks.
 *
 * @details Gives nvidia_parse() what nvidia-smi prints for status's query, as program_run() keeps
 * it (its last line breaks removed): the reference's values, values nvidia-smi can't read, the
 * longest value kept and one a byte longer, and every way the output can fail to be one GPU's
 * values; checks the names the JSON gives the values; then gives nvidia_lowest_clocks() a list as
 * long as the reference's, lists with the lowest pair anywhere, numbers at their limits, lists cut
 * short or empty, and lines it can't read, with where the first one starts. It is needed because
 * status puts these values in its JSON, and clock --lock low locks the GPU at the pair it picks
 * from the list: a pair read wrong would lock clocks the driver doesn't offer. It runs as CTest's
 * test nvidia; on fake systems, the check status runs the query and the check clock reads the list,
 * and fuzz_nvidia fuzzes both readers.
 *
 * @see nvidia.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "nvidia.h"

/** @brief The header nvidia-smi prints for status's query. */
#define HEADER "pcie.link.gen.current, pcie.link.width.current, pstate, clocks.current.graphics [MHz], clocks.current.memory [MHz], power.draw [W]"

/** @brief The values nvidia_parse() gives. */
static struct nvidia_numbers numbers;

/**
 * @brief Checks that nvidia_parse() of @p output gives @p want.
 *
 * @details Fills the values with garbage first, so that one it doesn't clear shows, then joins
 * the values it gave with " | " between them. With @p want nullptr, the parse must fail and leave
 * every value empty. A failure prints the output, what it got and what it wanted. It is needed so
 * that each output is one line of the test. It is used through PARSE().
 *
 * @param[in] line    The test's line, which a failure names.
 * @param[in] output  What nvidia-smi printed, as program_run() keeps it.
 * @param[in] want    The values it must give, joined, or nullptr for none.
 */
static void check_parse(int line, const char *output, const char *want)
{
    memset(&numbers, 'Z', sizeof numbers);
    const bool ok = nvidia_parse(output, &numbers);
    char got[NVIDIA_VALUES * (NVIDIA_VALUE_SIZE + 3)] = "";
    size_t used = 0;
    bool empty = true;
    for (size_t i = 0; i < NVIDIA_VALUES; i++) {
        if (ok) {
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s%.*s", i > 0 ? " | " : "", (int)NVIDIA_VALUE_SIZE, numbers.values[i]);
        }
        for (size_t j = 0; j < NVIDIA_VALUE_SIZE; j++) {
            empty = empty && numbers.values[i][j] == '\0';
        }
    }
    const bool right = want == nullptr ? !ok && empty : ok && strcmp(got, want) == 0;
    if (!check_that(right, line, "nvidia_parse")) {
        printf("  [%.200s]\n  got %d [%s]%s, want [%s]\n", output, ok, got, !ok && !empty ? " (not cleared)" : "", want != nullptr ? want : "(none)");
    }
}

/** @brief Checks the values of one output with check_parse(). */
#define PARSE(output, want) check_parse(__LINE__, output, want)

/** @brief The output given to nvidia_lowest_clocks(); static, as it is 64 KB. */
static struct program_result result;

/**
 * @brief Checks that nvidia_lowest_clocks() of @p output gives @p want, with the pair or the bad
 * line it must.
 *
 * @details Puts @p output into a program's result as program_run() gives it, cut or not, and
 * checks the verdict, then the pair for NVIDIA_LIST_OK, or none, and where the bad line starts
 * for NVIDIA_LIST_BAD_LINE, or 0. A failure prints the output, what it got and what it wanted. It
 * is needed so that each list is one line of the test. It is used through LOWEST() and BAD(), and
 * directly for an empty list and one cut short.
 *
 * @param[in] line      The test's line, which a failure names.
 * @param[in] output    The list, as program_run() keeps it.
 * @param[in] cut       Whether program_run() cut it.
 * @param[in] want      The verdict it must give.
 * @param[in] memory    The memory clock of the pair, for NVIDIA_LIST_OK.
 * @param[in] graphics  The graphics clock of the pair, for NVIDIA_LIST_OK.
 * @param[in] bad       Where the bad line starts, for NVIDIA_LIST_BAD_LINE.
 */
static void check_list(int line, const char *output, bool cut, enum nvidia_list want, unsigned memory, unsigned graphics, size_t bad)
{
    result = (struct program_result){
        .end = PROGRAM_EXITED,
        .cut = cut,
    };
    result.length = strlen(output);
    memcpy(result.output, output, result.length + 1);
    struct nvidia_clocks got = {
        .memory = 12345,
        .graphics = 12345,
    };
    size_t got_bad = 12345;
    const enum nvidia_list list = nvidia_lowest_clocks(&result, &got, &got_bad);
    const bool pair = want == NVIDIA_LIST_OK ? got.memory == memory && got.graphics == graphics : got.memory == 0 && got.graphics == 0;
    const bool right = list == want && pair && got_bad == (want == NVIDIA_LIST_BAD_LINE ? bad : 0);
    if (!check_that(right, line, "nvidia_lowest_clocks")) {
        printf("  [%.200s]%s: got %d %u %u bad %zu, want %d %u %u bad %zu\n", output, cut ? " cut" : "", (int)list, got.memory, got.graphics, got_bad, (int)want, memory, graphics, bad);
    }
}

/** @brief Checks that the list @p output gives the pair @p memory and @p graphics. */
#define LOWEST(output, memory, graphics) check_list(__LINE__, output, false, NVIDIA_LIST_OK, memory, graphics, 0)

/** @brief Checks that the list @p output has a bad line that starts at @p at. */
#define BAD(output, at) check_list(__LINE__, output, false, NVIDIA_LIST_BAD_LINE, 0, 0, at)

/**
 * @brief A list as long as the reference's, about 18 KB, as make_long_list() writes it.
 *
 * @details For each memory clock the user's computer's driver lists, graphics clocks from its top
 * down to 180 MHz in steps of 7 and 8 MHz, as the driver lists them.
 */
static char long_list[PROGRAM_OUTPUT_SIZE];

/**
 * @brief Writes the list into long_list.
 *
 * @details Writes the pairs one per line, without a line break after the last, as program_run()
 * keeps the output. It is needed to show that a list longer than 16 KB, as the reference's is, is
 * read whole. It is used once, before the checks of the list.
 */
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
            used += (size_t)snprintf(&long_list[used], sizeof long_list - used, "%s%u, %u", used > 0 ? "\n" : "", memory[m], graphics);
        }
    }
}

/**
 * @brief Runs the test: status's query, the names in the JSON, then the list of clocks.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test nvidia.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // The reference, locked and idle, and values nvidia-smi can't read; then any header
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", "4 | 4 | P8 | 210 MHz | 405 MHz | 9.87 W");
    PARSE(HEADER "\n4, 4, P0, 2000 MHz, 13801 MHz, [N/A]", "4 | 4 | P0 | 2000 MHz | 13801 MHz | [N/A]");
    PARSE(HEADER "\n[Not Supported], [Not Supported], P8, 0 MHz, 0 MHz, [Unknown Error]", "[Not Supported] | [Not Supported] | P8 | 0 MHz | 0 MHz | [Unknown Error]");
    PARSE("a, b, c, d, e, f\n1, 2, 3, 4, 5, 6", "1 | 2 | 3 | 4 | 5 | 6");

    // The longest value kept, and one a byte longer
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 0123456789012345678901234567890", "4 | 4 | P8 | 210 MHz | 405 MHz | 0123456789012345678901234567890");
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 01234567890123456789012345678901", nullptr);

    // Not one GPU's values
    PARSE("", nullptr);
    PARSE(HEADER, nullptr);
    PARSE(HEADER "\n", nullptr);
    PARSE("No devices were found", nullptr);
    PARSE("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the latest NVIDIA driver is installed and running.", nullptr);
    PARSE(HEADER "\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W\n4, 4, P8, 210 MHz, 405 MHz, 9.87 W", nullptr);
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
    static const char *const names[] = { "link_gen", "link_width", "pstate", "graphics_clock", "memory_clock", "power_draw" };
    static_assert(sizeof names / sizeof names[0] == NVIDIA_VALUES);
    for (size_t i = 0; i < NVIDIA_VALUES; i++) {
        CHECK(strcmp(nvidia_value_name((enum nvidia_value)i), names[i]) == 0);
    }

    // clock's list: the reference's, the lowest pair last, as its driver lists it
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

    // Lines that aren't "MEMORY, GRAPHICS", with where the first one starts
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
    // A line break at the end: program_run() removes it, so one that is there makes an empty
    // line.
    BAD("405, 180\n", 9);

    return check_summary();
}
