// replay.c - main() for the fuzz targets where libFuzzer isn't linked in: the dev, sanitize and
// release presets, whose test "fuzz" (check_fuzz.py) runs every target this way.
//
//   fuzz_NAME [--mutations N] [--max-length BYTES] [--save I FILE] SEED...
//
// Each SEED is a file, or a folder of files: an input the fuzzer starts from (seeds.py writes
// them). It runs the target on each seed as it is, then on N inputs made from the seeds by a
// fixed series of random changes, the same every time, so a failure repeats: a bit flipped,
// bytes changed, put in or taken out, a part repeated, the input cut short, or the end of another
// seed spliced in. No input is longer than BYTES (default 65536). Each one reaches the target in
// a buffer of its own size, so AddressSanitizer catches a read past its end.
//
// When the target fails, at one of its checks or at a sanitizer's finding, it first shows which
// input it was given, as a C string. --save I FILE writes input I of the series (the seeds
// first, from 0) to FILE instead of running anything, for a closer look with libFuzzer's build.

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

// libFuzzer calls it before the first input if the target defines it, and so does this.
[[gnu::weak]] int LLVMFuzzerInitialize(int *argc, char ***argv);

struct seed {
    char *name;
    uint8_t *data;
    size_t size;
};

// The most seeds it takes: plenty for a target's, or for a corpus that libFuzzer kept
static constexpr size_t SEEDS_MAX = 65536;
static struct seed seeds[SEEDS_MAX];
static size_t seed_count;
static size_t max_length = 65536;
static constexpr size_t MAX_LENGTH_LIMIT = 16u << 20u;   // far more than any target takes

// The input the target is running on, for the report when it fails
static const char *current_seed;   // the seed it is, or was made from
static size_t current_index;       // its number in the series
static const uint8_t *current_data;
static size_t current_size;

[[noreturn]] static void usage_error(const char *what)
{
    (void)fprintf(stderr, "replay: %s\n"
                          "usage: fuzz_NAME [--mutations N] [--max-length BYTES] "
                          "[--save I FILE] SEED...\n", what);
    exit(2);
}

// ---- the seeds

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
    // Read through one buffer, then kept at its own size: a corpus may hold thousands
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
    // --max-length bounds it, and so MAX_LENGTH_LIMIT; that one is said here too for the
    // analyzer's taint check, which doesn't follow max_length's bound from main()
    if (failed || size > max_length || size > MAX_LENGTH_LIMIT) {
        (void)fprintf(stderr, "replay: %s: %s\n", path,
                      failed ? "can't be read" : "longer than --max-length");
        exit(2);
    }
    seeds[seed_count++] = (struct seed){ .name = strdup(path),
                                         .data = (uint8_t *)fuzz_copy(reading, size),
                                         .size = size };
    if (seeds[seed_count - 1].name == nullptr) {
        abort();
    }
}

static int compare_names(const void *a, const void *b)
{
    return strcmp(*(char *const *)a, *(char *const *)b);
}

// PATH, a file, or a folder whose files are added in the order of their names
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
    for (const struct dirent *entry = readdir(folder); entry != nullptr;
         entry = readdir(folder)) {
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

static uint8_t *work;   // max_length bytes
static size_t work_size;

// Bytes the parsers take apart, which a change puts in more often than others
static const uint8_t interesting[] = {
    0x00, 0x01, 0x1f, 0x7f, 0x80, 0xff, '\n', '\t', ' ', ',', '.', ':', ';', '"', '\'', '\\',
    '/', '=', '-', '_', '0', '1', '4', '9', 'a', 'f', 'x', 'Y', 'N', '{', '}', '[', ']',
};

static uint8_t random_byte(struct fuzz_random *random)
{
    if (fuzz_random_below(random, 2) == 0) {
        return interesting[fuzz_random_below(random, sizeof interesting)];
    }
    return (uint8_t)fuzz_random_next(random);
}

static size_t smaller(size_t a, size_t b)
{
    return a < b ? a : b;
}

// Makes the next input of the series in WORK: a seed with one to four changes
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
        case 0:   // a bit flipped
            if (work_size > 0) {
                work[fuzz_random_below(random, work_size)] ^=
                    (uint8_t)(1u << fuzz_random_below(random, 8));
            }
            break;
        case 1:   // a byte changed
        case 2:
            if (work_size > 0) {
                work[fuzz_random_below(random, work_size)] = random_byte(random);
            }
            break;
        case 3: { // bytes put in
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
        case 4:   // bytes taken out
            if (work_size > 0) {
                const size_t at = fuzz_random_below(random, work_size);
                const size_t n = 1 + fuzz_random_below(random, smaller(8, work_size - at));
                memmove(&work[at], &work[at + n], work_size - at - n);
                work_size -= n;
            }
            break;
        case 5:   // a part repeated somewhere else
            if (work_size > 0) {
                uint8_t part[16];
                const size_t from = fuzz_random_below(random, work_size);
                const size_t n = 1 + fuzz_random_below(random, smaller(sizeof part,
                                                                       work_size - from));
                if (work_size + n <= max_length) {
                    memcpy(part, &work[from], n);
                    const size_t to = fuzz_random_below(random, work_size + 1);
                    memmove(&work[to + n], &work[to], work_size - to);
                    memcpy(&work[to], part, n);
                    work_size += n;
                }
            }
            break;
        case 6:   // cut short
            work_size = fuzz_random_below(random, work_size + 1);
            break;
        default: { // the end of another seed spliced in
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

static void run_one(const uint8_t *data, size_t size)
{
    uint8_t *copy = (uint8_t *)fuzz_copy(data, size);
    current_data = copy;
    current_size = size;
    (void)LLVMFuzzerTestOneInput(copy, size);
    current_data = nullptr;
    free(copy);
}

// What the report writes, through write() alone, which a signal handler may call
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

static void put(const char *text)
{
    size_t length = 0;
    while (text[length] != '\0') {
        length++;
    }
    put_bytes(text, length);
}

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

// The input the target failed on, as a C string: its first 4096 bytes, each byte that isn't
// printable as an octal escape, which never takes the digit after it along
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

// A failed check aborts; the sanitizers end the program through their death callback.
static void on_abort(int number)
{
    show_input();
    (void)signal(number, SIG_DFL);
    (void)raise(number);
}

// ---- the series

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

static void save(const char *path, const uint8_t *data, size_t size)
{
    FILE *file = fopen(path, "wb");
    if (file == nullptr || fwrite(data, 1, size, file) != size || fclose(file) != 0) {
        (void)fprintf(stderr, "replay: %s: can't be written\n", path);
        exit(2);
    }
}

int main(int argc, char *argv[])
{
    // A target that fails aborts, and the test says so; the system needn't keep a core of it.
    // AddressSanitizer does the same in its builds.
    (void)setrlimit(RLIMIT_CORE, &(struct rlimit){ .rlim_cur = 0, .rlim_max = 0 });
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

    struct fuzz_random random = { .state = 0x9e3779b97f4a7c15u };   // the same series every time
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
    (void)printf("%s: %zu seeds and %zu inputs made from them, no failure\n",
                 name != nullptr ? name + 1 : argv[0], seed_count, mutations);
    for (size_t s = 0; s < seed_count; s++) {
        free(seeds[s].name);
        free(seeds[s].data);
    }
    free(work);
    return 0;
}
