// fuzz.h - what egpuctl's fuzz targets share.
//
// A fuzz target, fuzz_NAME.c, is the function libFuzzer calls with each input it tries,
// LLVMFuzzerTestOneInput(DATA, SIZE). It hands the input to egpuctl's parsers and checks what
// they make of it: against a naive version written another way, or by writing back what was
// read. A check that fails aborts, as a sanitizer's finding does, so libFuzzer keeps the input.
// Each target builds two ways (tests/CMakeLists.txt):
//
//   fuzz preset     clang, libFuzzer, AddressSanitizer and UBSan: tools/fuzz.sh runs every
//                   target for minutes, starting from its seeds
//   other presets   replay.c's main(), which runs the target on its seeds and a fixed series of
//                   inputs made from them; the test "fuzz" does so (check_fuzz.py)
//
// The seeds come from this laptop's fake system (seeds.py). LLVMFuzzerInitialize(), which a
// target may define, runs once before the first input, in both builds.

#ifndef EGPUCTL_TESTS_FUZZ_H
#define EGPUCTL_TESTS_FUZZ_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
int LLVMFuzzerInitialize(int *argc, char ***argv);

[[noreturn, maybe_unused]] static void fuzz_failed(const char *file, int line, const char *what)
{
    (void)fprintf(stderr, "%s:%d: fuzz check failed: %s\n", file, line, what);
    abort();
}

// A check of the target's: abort if CONDITION is false
#define FUZZ_CHECK(condition) \
    ((condition) ? (void)0 : fuzz_failed(__FILE__, __LINE__, #condition))

// LENGTH bytes at DATA as a C string, in a buffer of its own size, so AddressSanitizer catches a
// read past its end: the bytes, then a NUL. The caller frees it.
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

// The input as a C string, as a file read whole as text would give it: its bytes up to the first
// NUL, *LENGTH of them. The caller frees it.
[[nodiscard, maybe_unused]] static char *fuzz_text(const uint8_t *data, size_t size,
                                                   size_t *length)
{
    const uint8_t *nul = memchr(data, '\0', size);
    *length = nul != nullptr ? (size_t)(nul - data) : size;
    return fuzz_string(data, *length);
}

// A copy of SIZE bytes at DATA in a buffer of exactly that size; at least one byte, so it is never
// nullptr. The caller frees it.
[[nodiscard, maybe_unused]] static char *fuzz_copy(const void *data, size_t size)
{
    char *copy = malloc(size > 0 ? size : 1);
    if (copy == nullptr) {
        abort();
    }
    if (size > 0) {
        memcpy(copy, data, size);
    }
    return copy;
}

// A full PCI address, as args.h gives v4's pattern:
//   ^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$
// checked another way than args_is_pci_address(): the characters each place allows, then the end
[[nodiscard, maybe_unused]] static bool fuzz_is_pci_address(const char *text)
{
    static const char hex[] = "0123456789abcdef";
    static const char *const allowed[] = { hex, hex, hex, hex, ":", hex, hex, ":", hex, hex, ".",
                                           "01234567" };
    for (size_t i = 0; i < sizeof allowed / sizeof allowed[0]; i++) {
        // A shorter text ends here, at a NUL, which strchr() would find in any of them
        if (text[i] == '\0' || strchr(allowed[i], text[i]) == nullptr) {
            return false;
        }
    }
    return text[sizeof allowed / sizeof allowed[0]] == '\0';
}

// A fixed series of pseudo-random numbers (xorshift64*), for targets that split an input in
// pieces of random sizes: seeded from the input, so a given input is always split the same way
struct fuzz_random {
    uint64_t state;
};

[[maybe_unused]] static void fuzz_random_seed(struct fuzz_random *random, const uint8_t *data,
                                              size_t size)
{
    uint64_t hash = 0xcbf29ce484222325u;   // FNV-1a
    for (size_t i = 0; i < size; i++) {
        hash = (hash ^ (uint64_t)data[i]) * 0x100000001b3u;
    }
    random->state = hash != 0 ? hash : 1;
}

[[nodiscard, maybe_unused]] static uint64_t fuzz_random_next(struct fuzz_random *random)
{
    random->state ^= random->state >> 12u;
    random->state ^= random->state << 25u;
    random->state ^= random->state >> 27u;
    return random->state * 0x2545f4914f6cdd1du;
}

// A number from 0 to N - 1, or 0 if N is 0
[[nodiscard, maybe_unused]] static size_t fuzz_random_below(struct fuzz_random *random, size_t n)
{
    return n == 0 ? 0 : (size_t)(fuzz_random_next(random) % n);
}

#endif
