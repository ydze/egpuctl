/**
 * @file replay.c
 * @brief main() for the fuzz targets where libFuzzer isn't linked in: runs a target on its seeds
 * and on a fixed series of inputs made from them.
 *
 * @details Each SEED is a file, or a folder of files: an input the fuzzer starts from, as seeds.py
 * writes them. It runs the target on each seed as it is, then on N inputs made from the seeds by a
 * fixed series of random changes, the same every time, so that a failure repeats: a bit flipped,
 * bytes changed, put in or taken out, a part repeated, the input cut short, or its end replaced by
 * another seed's. No input is longer than BYTES, 65536 by default. Each one reaches the target in
 * a buffer of exactly its size, so that AddressSanitizer catches a read past its end. When the
 * target fails, at one of its checks or at a sanitizer's finding, it first shows which input it was
 * given, as a C string; --save I FILE writes input I, counted from 0 with the seeds first, to FILE
 * instead of running anything, for a closer look with libFuzzer's build. It is needed so that CTest
 * runs the fuzz targets on many inputs in a few seconds, under the sanitizers too, without clang's
 * libFuzzer (C5). It is linked into each target in every build but the fuzz preset's, and the test
 * fuzz (check_fuzz.py) runs every target this way.
 *
 * @par Usage
 * @verbatim
 *   fuzz_NAME [--mutations N] [--max-length BYTES] [--save I FILE] SEED...
 * @endverbatim
 * Exits with 0 once every input has run, or once --save has written its input; with 2 at a wrong
 * command line, a seed it can't read or that is longer than BYTES, or a FILE it can't write. Where
 * the target fails, a failed check aborts it, and a sanitizer's finding ends it with the
 * sanitizer's exit code.
 *
 * @see fuzz.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <dirent.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#include "fuzz.h"

#ifdef __SANITIZE_ADDRESS__
#include <sanitizer/common_interface_defs.h>
#endif

// libFuzzer calls it before the first input if the target defines it, and so does this: weak, so
// that it is nullptr where the target doesn't.
[[gnu::weak]] int LLVMFuzzerInitialize(int *argc, char ***argv);

/** @brief A seed, read whole. */
struct seed {
    /** Its file's path, which the report names. */
    char *name;
    /** Its bytes, in a buffer of exactly their size. */
    uint8_t *data;
    /** How many. */
    size_t size;
};

/** @brief The most seeds it takes: plenty for a target's, or for a corpus that libFuzzer kept. */
static constexpr size_t SEEDS_MAX = 65536;

/** @brief The seeds, in the order they were given. */
static struct seed seeds[SEEDS_MAX];

/** @brief How many seeds there are. */
static size_t seed_count;

/** @brief The longest input, --max-length. */
static size_t max_length = 65536;

/** @brief The longest --max-length allowed: far more than any target takes. */
static constexpr size_t MAX_LENGTH_LIMIT = 16u << 20u;

/**
 * @name The input the target is running on
 * What the report shows when the target fails.
 */
/** @{ */
/** The seed it is, or was made from. */
static const char *current_seed;
/** Its number in the series. */
static size_t current_index;
/** Its bytes, or nullptr between inputs. */
static const uint8_t *current_data;
/** How many. */
static size_t current_size;
/** @} */

/**
 * @brief Reports a wrong command line, with the usage, and exits with 2.
 *
 * @details It is needed so that a test that runs a target wrong fails at once, saying why. It is
 * used while the options and the seeds are read.
 *
 * @param[in] what  What was wrong.
 */
[[noreturn]] static void usage_error(const char *what)
{
    (void)fprintf(stderr, "replay: %s\nusage: fuzz_NAME [--mutations N] [--max-length BYTES] [--save I FILE] SEED...\n", what);
    exit(2);
}

// ---- the seeds

/**
 * @brief Reads the seed at @p path, and exits with 2 if it can't.
 *
 * @details Reads through one buffer, then keeps the seed in a buffer of exactly its size, as a
 * corpus may hold thousands. A seed longer than --max-length is an error. It is needed to give the
 * target its seeds. It is used by add_seeds() for each file.
 *
 * @param[in] path  The seed's file.
 */
static void add_seed(const char *path)
{
    if (seed_count == SEEDS_MAX) {
        usage_error("more than 65536 seeds");
    }
    FILE *file = fopen(path, "rb");
    if (file == nullptr) {
        (void)fprintf(stderr, "replay: %s: %s\n", path, strerror(errno));
        exit(2);
    }
    // Read through one buffer, then kept in one of exactly its size: a corpus may hold thousands
    static uint8_t *reading;
    if (reading == nullptr) {
        reading = malloc(max_length + 1);
        if (reading == nullptr) {
            abort();
        }
    }
    const size_t size = fread(reading, 1, max_length + 1, file);
    const bool failed = ferror(file) != 0;
    (void)fclose(file);
    // A size within max_length is within MAX_LENGTH_LIMIT too, as main() checks that; the limit is
    // checked here as well for the analyzer's taint check, which doesn't follow max_length's bound
    // from main()
    if (failed || size > max_length || size > MAX_LENGTH_LIMIT) {
        (void)fprintf(stderr, "replay: %s: %s\n", path, failed ? "can't be read" : "longer than --max-length");
        exit(2);
    }
    seeds[seed_count++] = (struct seed){
        .name = strdup(path),
        .data = (uint8_t *)fuzz_copy(reading, size),
        .size = size,
    };
    if (seeds[seed_count - 1].name == nullptr) {
        abort();
    }
}

/**
 * @brief Compares two names for qsort(), as strcmp() does.
 *
 * @details It is needed so that a folder's seeds come in the same order every time. It is used
 * by add_seeds().
 *
 * @param[in] a  A pointer to one name.
 * @param[in] b  A pointer to the other.
 *
 * @return Less than, equal to or greater than 0, as strcmp().
 */
static int compare_names(const void *a, const void *b)
{
    return strcmp(*(char *const *)a, *(char *const *)b);
}

/**
 * @brief Adds the seed at @p path, or every seed in the folder at @p path, in the order of their
 * names.
 *
 * @details Passes over names that start with '.'. It is needed because seeds.py writes a folder of
 * seeds for each target, and libFuzzer keeps a folder of its corpus. It is used by main() for each
 * SEED.
 *
 * @param[in] path  A file, or a folder of files.
 */
static void add_seeds(const char *path)
{
    struct stat st;
    if (stat(path, &st) != 0) {
        (void)fprintf(stderr, "replay: %s: %s\n", path, strerror(errno));
        exit(2);
    }
    if (!S_ISDIR(st.st_mode)) {
        add_seed(path);
        return;
    }
    DIR *folder = opendir(path);
    if (folder == nullptr) {
        (void)fprintf(stderr, "replay: %s: %s\n", path, strerror(errno));
        exit(2);
    }
    static char *names[SEEDS_MAX];
    size_t count = 0;
    for (const struct dirent *entry = readdir(folder); entry != nullptr; entry = readdir(folder)) {
        if (entry->d_name[0] == '.') {
            continue;
        }
        if (count == SEEDS_MAX) {
            usage_error("more than 65536 seeds");
        }
        if (asprintf(&names[count], "%s/%s", path, entry->d_name) < 0) {
            abort();
        }
        count++;
    }
    (void)closedir(folder);
    qsort((void *)names, count, sizeof names[0], compare_names);
    for (size_t i = 0; i < count; i++) {
        add_seed(names[i]);
        free(names[i]);
    }
}

// ---- inputs made from the seeds

/** @brief The input being made, in a buffer of max_length bytes. */
static uint8_t *work;

/** @brief How many bytes of it the input has. */
static size_t work_size;

/** @brief Bytes the parsers look for, which a change puts in more often than others. */
static const uint8_t interesting[] = { 0x00, 0x01, 0x1f, 0x7f, 0x80, 0xff, '\n', '\t', ' ', ',', '.', ':', ';', '"', '\'', '\\', '/', '=', '-', '_', '0', '1', '4', '9', 'a', 'f', 'x', 'Y', 'N', '{', '}', '[', ']' };

/**
 * @brief Returns a random byte: half the time one of the interesting ones, else any.
 *
 * @details It is needed so that the changes put in the bytes the parsers look for. It is used by
 * mutate().
 *
 * @param[in,out] random  The series.
 *
 * @return The byte.
 */
static uint8_t random_byte(struct fuzz_random *random)
{
    if (fuzz_random_below(random, 2) == 0) {
        return interesting[fuzz_random_below(random, sizeof interesting)];
    }
    return (uint8_t)fuzz_random_next(random);
}

/**
 * @brief Returns the smaller of @p a and @p b.
 *
 * @details It is needed to keep a change within the input and within max_length. It is used by
 * mutate().
 *
 * @param[in] a  One size.
 * @param[in] b  The other.
 *
 * @return The smaller.
 */
static size_t smaller(size_t a, size_t b)
{
    return a < b ? a : b;
}

/**
 * @brief Makes the next input of the series in work: a seed with one to four changes.
 *
 * @details Each change is a bit flipped, a byte changed, bytes put in or taken out, a part
 * repeated somewhere else, the input cut short, or its end replaced by another seed's; none makes
 * the input longer than max_length. It is needed to try inputs near the seeds, which reach deep
 * into the parsers. It is used by main() for each input after the seeds.
 *
 * @param[in,out] random  The series.
 */
static void mutate(struct fuzz_random *random)
{
    const struct seed *seed = &seeds[fuzz_random_below(random, seed_count)];
    if (seed->size > 0) {
        memcpy(work, seed->data, seed->size);
    }
    work_size = seed->size;
    current_seed = seed->name;
    const size_t changes = 1 + fuzz_random_below(random, 4);
    for (size_t change = 0; change < changes; change++) {
        switch (fuzz_random_below(random, 8)) {
        // A bit flipped
        case 0:
            if (work_size > 0) {
                work[fuzz_random_below(random, work_size)] ^= (uint8_t)(1u << fuzz_random_below(random, 8));
            }
            break;
        // A byte changed
        case 1:
        case 2:
            if (work_size > 0) {
                work[fuzz_random_below(random, work_size)] = random_byte(random);
            }
            break;
        // Bytes put in
        case 3: {
            const size_t n = 1 + fuzz_random_below(random, 4);
            if (work_size + n <= max_length) {
                const size_t at = fuzz_random_below(random, work_size + 1);
                memmove(&work[at + n], &work[at], work_size - at);
                for (size_t i = 0; i < n; i++) {
                    work[at + i] = random_byte(random);
                }
                work_size += n;
            }
            break;
        }
        // Bytes taken out
        case 4:
            if (work_size > 0) {
                const size_t at = fuzz_random_below(random, work_size);
                const size_t n = 1 + fuzz_random_below(random, smaller(8, work_size - at));
                memmove(&work[at], &work[at + n], work_size - at - n);
                work_size -= n;
            }
            break;
        // A part repeated somewhere else
        case 5:
            if (work_size > 0) {
                uint8_t part[16];
                const size_t from = fuzz_random_below(random, work_size);
                const size_t n = 1 + fuzz_random_below(random, smaller(sizeof part, work_size - from));
                if (work_size + n <= max_length) {
                    memcpy(part, &work[from], n);
                    const size_t to = fuzz_random_below(random, work_size + 1);
                    memmove(&work[to + n], &work[to], work_size - to);
                    memcpy(&work[to], part, n);
                    work_size += n;
                }
            }
            break;
        // Cut short
        case 6:
            work_size = fuzz_random_below(random, work_size + 1);
            break;
        // Its end replaced by another seed's
        default: {
            const struct seed *other = &seeds[fuzz_random_below(random, seed_count)];
            if (other->size > 0) {
                const size_t at = fuzz_random_below(random, work_size + 1);
                const size_t from = fuzz_random_below(random, other->size);
                const size_t n = smaller(other->size - from, max_length - at);
                memcpy(&work[at], &other->data[from], n);
                work_size = at + n;
            }
            break;
        }
        }
    }
}

// ---- running the target, and the report when it fails

/**
 * @brief Runs the target on one input, in a buffer of exactly its size.
 *
 * @details Keeps the input in current_data while it runs, for the report. It is needed so that
 * AddressSanitizer catches a read past the input's end. It is used by main() for each input.
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void run_one(const uint8_t *data, size_t size)
{
    uint8_t *copy = (uint8_t *)fuzz_copy(data, size);
    current_data = copy;
    current_size = size;
    (void)LLVMFuzzerTestOneInput(copy, size);
    current_data = nullptr;
    free(copy);
}

/**
 * @brief Writes @p length bytes to stderr through write() alone.
 *
 * @details It is needed because the report is written from a signal handler, which may call
 * write() but not stdio. It is used for everything the report writes.
 *
 * @param[in] bytes   The bytes.
 * @param[in] length  How many.
 */
static void put_bytes(const char *bytes, size_t length)
{
    while (length > 0) {
        const ssize_t n = write(STDERR_FILENO, bytes, length);
        if (n <= 0) {
            return;
        }
        bytes += n;
        length -= (size_t)n;
    }
}

/**
 * @brief Writes @p text to stderr through write() alone.
 *
 * @details Counts its length without strlen(), as put_bytes() does without stdio. It is needed
 * for the report's words. It is used by show_input().
 *
 * @param[in] text  The text.
 */
static void put(const char *text)
{
    size_t length = 0;
    while (text[length] != '\0') {
        length++;
    }
    put_bytes(text, length);
}

/**
 * @brief Writes @p n to stderr in decimal, through write() alone.
 *
 * @details It is needed for the report's numbers, which printf() can't write in a signal
 * handler. It is used by show_input().
 *
 * @param[in] n  The number.
 */
static void put_number(size_t n)
{
    char digits[24];
    size_t at = sizeof digits;
    do {
        digits[--at] = (char)('0' + n % 10);
        n /= 10;
    } while (n > 0);
    put_bytes(&digits[at], sizeof digits - at);
}

/**
 * @brief Shows the input the target failed on, as a C string.
 *
 * @details Its number, its seed, its size and its first 4096 bytes, each byte that isn't
 * printable as an octal escape of three digits, which never takes the digit after it along. It
 * is needed so that a failure in the test's log says which input to look at, and --save can write
 * it. It runs when the target aborts, from on_abort(), and at a sanitizer's finding, as its death
 * callback.
 */
static void show_input(void)
{
    if (current_data == nullptr) {
        return;
    }
    put("replay: the target failed on input ");
    put_number(current_index);
    put(", from the seed ");
    put(current_seed);
    put(", ");
    put_number(current_size);
    put(" bytes:\n\"");
    for (size_t i = 0; i < current_size && i < 4096; i++) {
        const uint8_t c = current_data[i];
        char shown[4] = { (char)c };
        size_t length = 1;
        if (c == '"' || c == '\\') {
            shown[0] = '\\';
            shown[1] = (char)c;
            length = 2;
        } else if (c < 0x20 || c >= 0x7f) {
            const unsigned octal = c;
            shown[0] = '\\';
            shown[1] = (char)('0' + (octal >> 6u));
            shown[2] = (char)('0' + ((octal >> 3u) & 7u));
            shown[3] = (char)('0' + (octal & 7u));
            length = 4;
        }
        put_bytes(shown, length);
    }
    put(current_size > 4096 ? "\" ...\n" : "\"\n");
}

/**
 * @brief Shows the input, then ends the program with the signal again.
 *
 * @details A failed check aborts; a sanitizer's finding doesn't, and shows the input through its
 * death callback instead. It is needed so that the test's log shows the input a check failed on. It
 * runs on SIGABRT.
 *
 * @param[in] number  The signal's number.
 */
static void on_abort(int number)
{
    show_input();
    (void)signal(number, SIG_DFL);
    (void)raise(number);
}

// ---- the series

/**
 * @brief Reads @p text as a number in decimal, and exits with 2 if it isn't one.
 *
 * @details It is needed for the numbers of the command line. It is used by main().
 *
 * @param[in] text  The argument.
 *
 * @return The number.
 */
[[nodiscard]] static size_t take_number(const char *text)
{
    char *end = nullptr;
    errno = 0;
    const unsigned long long n = strtoull(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0' || text[0] == '-' || n > SIZE_MAX) {
        usage_error("not a number");
    }
    return (size_t)n;
}

/**
 * @brief Writes an input to the file at @p path, and exits with 2 if it can't.
 *
 * @details It is needed for --save. It is used by main().
 *
 * @param[in] path  The file.
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void save(const char *path, const uint8_t *data, size_t size)
{
    FILE *file = fopen(path, "wb");
    if (file == nullptr || fwrite(data, 1, size, file) != size || fclose(file) != 0) {
        (void)fprintf(stderr, "replay: %s: can't be written\n", path);
        exit(2);
    }
}

/**
 * @brief Runs the target on its seeds and the series made from them, or saves one input.
 *
 * @details Prepares the target, reads the options and the seeds, then runs the target on each seed
 * and on each input mutate() makes, the series seeded the same every time; it prints a line when no
 * input failed. It is needed as the target's program outside the fuzz preset. It runs from the test
 * fuzz, once for each target.
 *
 * @param[in] argc  How many arguments there are.
 * @param[in] argv  The arguments, as the usage gives them.
 *
 * @return 0 once every input has run, or --save has written its input.
 */
int main(int argc, char *argv[])
{
    // A target that fails aborts, and the test says so; the system needn't keep a core of it.
    // AddressSanitizer does the same in its builds.
    const struct rlimit no_core = {
        .rlim_cur = 0,
        .rlim_max = 0,
    };
    (void)setrlimit(RLIMIT_CORE, &no_core);
    if (LLVMFuzzerInitialize != nullptr) {
        (void)LLVMFuzzerInitialize(&argc, &argv);
    }
    size_t mutations = 0;
    bool saving = false;
    size_t save_index = 0;
    const char *save_path = nullptr;
    int i = 1;
    for (; i < argc && strncmp(argv[i], "--", 2) == 0; i++) {
        if (strcmp(argv[i], "--mutations") == 0 && i + 1 < argc) {
            mutations = take_number(argv[++i]);
        } else if (strcmp(argv[i], "--max-length") == 0 && i + 1 < argc) {
            max_length = take_number(argv[++i]);
            if (max_length > MAX_LENGTH_LIMIT) {
                usage_error("--max-length is at most 16 MiB");
            }
        } else if (strcmp(argv[i], "--save") == 0 && i + 2 < argc) {
            saving = true;
            save_index = take_number(argv[++i]);
            save_path = argv[++i];
        } else {
            usage_error("unknown option");
        }
    }
    for (; i < argc; i++) {
        add_seeds(argv[i]);
    }
    if (seed_count == 0) {
        usage_error("no seeds");
    }
    work = malloc(max_length > 0 ? max_length : 1);
    if (work == nullptr) {
        abort();
    }
    (void)signal(SIGABRT, on_abort);
#ifdef __SANITIZE_ADDRESS__
    __sanitizer_set_death_callback(show_input);
#endif

    // The same series every time
    struct fuzz_random random = {
        .state = 0x9e3779b97f4a7c15u,
    };
    for (current_index = 0; current_index < seed_count + mutations; current_index++) {
        const uint8_t *data = nullptr;
        size_t size = 0;
        if (current_index < seed_count) {
            current_seed = seeds[current_index].name;
            data = seeds[current_index].data;
            size = seeds[current_index].size;
        } else {
            mutate(&random);
            data = work;
            size = work_size;
        }
        if (saving && current_index == save_index) {
            save(save_path, data, size);
            return 0;
        }
        if (!saving) {
            run_one(data, size);
        }
    }
    if (saving) {
        usage_error("--save: the series has no such input");
    }

    const char *name = strrchr(argv[0], '/');
    (void)printf("%s: %zu seeds and %zu inputs made from them, no failure\n", name != nullptr ? name + 1 : argv[0], seed_count, mutations);
    for (size_t s = 0; s < seed_count; s++) {
        free(seeds[s].name);
        free(seeds[s].data);
    }
    free(work);
    return 0;
}
