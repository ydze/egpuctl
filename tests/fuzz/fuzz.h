/**
 * @file fuzz.h
 * @brief What egpuctl's fuzz targets share: the functions libFuzzer calls, a check that aborts,
 * inputs as C strings, a naive PCI address and a fixed series of random numbers.
 *
 * @details A fuzz target, fuzz_NAME.c, defines LLVMFuzzerTestOneInput(), which is called with each
 * input tried. It hands the input to egpuctl's parsers and checks what they make of it: against a
 * naive version written another way, or by writing back what was read. A check that fails aborts,
 * which ends the run as a sanitizer's finding does, so that the input is kept or shown. It is
 * needed because the parsers read, as root, what the command line, the kernel, the driver, GRUB and
 * the records give them, and an input no test thought of must neither crash them nor be read wrong
 * (S3, C5). It is included by every fuzz target and by replay.c; each target builds two ways, as
 * tests/CMakeLists.txt says, and seeds.py writes the seeds both builds start from.
 *
 * @par The two builds
 * @verbatim
 *   fuzz preset     clang, libFuzzer, AddressSanitizer and UBSan: tools/fuzz.sh runs every
 *                   target for a minute or the time given, starting from its seeds
 *   other presets   replay.c's main(), which runs the target on its seeds and a fixed series of
 *                   inputs made from them; the test fuzz does so (check_fuzz.py)
 * @endverbatim
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_TESTS_FUZZ_H
#define EGPUCTL_TESTS_FUZZ_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/**
 * @brief Runs the target on one input: hands it to the parsers and checks what they make of it.
 *
 * @details Each target defines it. A check that fails aborts. It is needed as the entry point
 * libFuzzer calls. It is called with each input, by libFuzzer in the fuzz preset and by
 * replay.c's main() in the others.
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 *
 * @return 0, which libFuzzer expects.
 */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);

/**
 * @brief Prepares a target before its first input.
 *
 * @details A target may define it, to set up what every input needs, such as its scratch folder
 * in /tmp. It is needed because some targets write their input to a file before they read it. It
 * is called once, before the first input, in both builds.
 *
 * @param[in,out] argc  The number of the program's arguments.
 * @param[in,out] argv  The program's arguments.
 *
 * @return 0, which libFuzzer expects.
 */
int LLVMFuzzerInitialize(int *argc, char ***argv);

/**
 * @brief Reports a check that failed, and aborts.
 *
 * @details Prints "FILE:LINE: fuzz check failed: WHAT" on stderr. It is needed so that a failed
 * check ends the run as a sanitizer's finding does: libFuzzer keeps the input, and replay.c
 * shows it. It is used by FUZZ_CHECK().
 *
 * @param[in] file  The target's file.
 * @param[in] line  The check's line.
 * @param[in] what  The check's condition.
 */
[[noreturn, maybe_unused]] static void fuzz_failed(const char *file, int line, const char *what)
{
    (void)fprintf(stderr, "%s:%d: fuzz check failed: %s\n", file, line, what);
    abort();
}

/** @brief A check of the target's: aborts through fuzz_failed() if @p condition is false. */
#define FUZZ_CHECK(condition) ((condition) ? (void)0 : fuzz_failed(__FILE__, __LINE__, #condition))

/**
 * @brief Copies @p length bytes at @p data into a new C string.
 *
 * @details The bytes, then a NUL, in a buffer of exactly that size. It is needed so that
 * AddressSanitizer catches a read past the string's end. It is used wherever a target hands an
 * input, or a part of one, to a function that takes a C string.
 *
 * @param[in] data    The bytes.
 * @param[in] length  How many.
 *
 * @return The string, which the caller frees.
 */
[[nodiscard, maybe_unused]] static char *fuzz_string(const void *data, size_t length)
{
    char *text = calloc(length + 1, 1);
    if (text == nullptr) {
        abort();
    }
    if (length > 0) {
        memcpy(text, data, length);
    }
    return text;
}

/**
 * @brief Returns the input as a C string: its bytes up to its first NUL.
 *
 * @details The string is in a buffer of exactly its size (fuzz_string()). It is needed by the
 * targets whose parsers get a text without NUL bytes: sysfs_read() refuses a file that holds one,
 * and program.c drops those a program prints. It is used for each input of those targets.
 *
 * @param[in]  data    The input.
 * @param[in]  size    Its size in bytes.
 * @param[out] length  Receives the string's length.
 *
 * @return The string, which the caller frees.
 */
[[nodiscard, maybe_unused]] static char *fuzz_text(const uint8_t *data, size_t size, size_t *length)
{
    const uint8_t *nul = memchr(data, '\0', size);
    *length = nul != nullptr ? (size_t)(nul - data) : size;
    return fuzz_string(data, *length);
}

/**
 * @brief Copies @p size bytes at @p data into a zeroed buffer of exactly that size.
 *
 * @details At least one byte, so that it is never nullptr, and zeroed, so that the one byte of an
 * empty copy has a value. It is needed so that AddressSanitizer catches a read past the bytes' end,
 * and the release build has no warning of a copy passed on unwritten. It is used by replay.c for
 * each seed and each input, and by the targets for an input or a part of one.
 *
 * @param[in] data  The bytes.
 * @param[in] size  How many.
 *
 * @return The copy, which the caller frees.
 */
[[nodiscard, maybe_unused]] static char *fuzz_copy(const void *data, size_t size)
{
    char *copy = calloc(size > 0 ? size : 1, 1);
    if (copy == nullptr) {
        abort();
    }
    if (size > 0) {
        memcpy(copy, data, size);
    }
    return copy;
}

/**
 * @brief Tells whether @p text is a full PCI address, checked another way than
 * args_is_pci_address().
 *
 * @details Checks the characters each place allows, then the end, against the pattern args.h
 * gives, `^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$`. It is needed as the naive version that
 * args_is_pci_address() is checked against. It is used by fuzz_args, and by the targets whose
 * parsers read addresses, in a path or a record.
 *
 * @param[in] text  NUL-terminated text to check.
 *
 * @retval true   @p text is such an address.
 * @retval false  Otherwise.
 */
[[nodiscard, maybe_unused]] static bool fuzz_is_pci_address(const char *text)
{
    static const char hex[] = "0123456789abcdef";
    static const char *const allowed[] = { hex, hex, hex, hex, ":", hex, hex, ":", hex, hex, ".", "01234567" };
    for (size_t i = 0; i < sizeof allowed / sizeof allowed[0]; i++) {
        // A shorter text ends here, at a NUL, which strchr() would find in any of them
        if (text[i] == '\0' || strchr(allowed[i], text[i]) == nullptr) {
            return false;
        }
    }
    return text[sizeof allowed / sizeof allowed[0]] == '\0';
}

/**
 * @brief A series of pseudo-random numbers (xorshift64*), always the same for the same seed.
 *
 * @details It is needed by the targets that draw sizes or values at random, which seed it from the
 * input, so that a given input always gives the same ones, and by replay.c, whose fixed seed makes
 * the same inputs every time.
 */
struct fuzz_random {
    /** The generator's state; never 0. */
    uint64_t state;
};

/**
 * @brief Seeds @p random from the input.
 *
 * @details Hashes the input with FNV-1a, so that the same input always gives the same series. It is
 * needed so that a failure repeats with the input that caused it. It is used at the start of each
 * input by the targets that need such a series.
 *
 * @param[out] random  The series to seed.
 * @param[in]  data    The input.
 * @param[in]  size    Its size in bytes.
 */
[[maybe_unused]] static void fuzz_random_seed(struct fuzz_random *random, const uint8_t *data, size_t size)
{
    // FNV-1a
    uint64_t hash = 0xcbf29ce484222325u;
    for (size_t i = 0; i < size; i++) {
        hash = (hash ^ (uint64_t)data[i]) * 0x100000001b3u;
    }
    random->state = hash != 0 ? hash : 1;
}

/**
 * @brief Returns the next number of the series.
 *
 * @details It is needed for every random choice a target or replay.c makes. It is used through
 * fuzz_random_below(), and on its own where any number will do, such as a value to write to a
 * register or a random byte.
 *
 * @param[in,out] random  The series.
 *
 * @return The number.
 */
[[nodiscard, maybe_unused]] static uint64_t fuzz_random_next(struct fuzz_random *random)
{
    random->state ^= random->state >> 12u;
    random->state ^= random->state << 25u;
    random->state ^= random->state >> 27u;
    return random->state * 0x2545f4914f6cdd1du;
}

/**
 * @brief Returns a number from 0 to @p n - 1, or 0 if @p n is 0.
 *
 * @details It is needed to pick a size, a place or a change. It is used by the targets that split
 * an input, and by replay.c for each change it makes.
 *
 * @param[in,out] random  The series.
 * @param[in]     n       How many numbers to pick from.
 *
 * @return The number.
 */
[[nodiscard, maybe_unused]] static size_t fuzz_random_below(struct fuzz_random *random, size_t n)
{
    return n == 0 ? 0 : (size_t)(fuzz_random_next(random) % n);
}

#endif
