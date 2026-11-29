// fuzz_sysfs.c - fuzzes sysfs.c: its parsers, sysfs_parse_hex(), sysfs_parse_yes_no() and
// sysfs_lockdown_blocks_writes(), on the input as text, each against a naive version; and its
// reads, sysfs_read() and sysfs_link_name(), on a file and a link made from the input in a
// scratch folder of the current directory, into buffers of several sizes, each of its own size.

#include <fcntl.h>
#include <limits.h>
#include <unistd.h>

#include "fuzz.h"
#include "sysfs.h"

static char folder[] = "/tmp/egpuctl-fuzz-sysfs.XXXXXX";
static char file_path[sizeof folder + 8];
static char link_path[sizeof folder + 8];

static void remove_folder(void)
{
    (void)unlink(file_path);
    (void)unlink(link_path);
    (void)rmdir(folder);
}

int LLVMFuzzerInitialize(int *, char ***)
{
    if (mkdtemp(folder) == nullptr) {
        perror("fuzz_sysfs: a scratch folder");
        exit(1);
    }
    (void)snprintf(file_path, sizeof file_path, "%s/file", folder);
    (void)snprintf(link_path, sizeof link_path, "%s/link", folder);
    if (atexit(remove_folder) != 0) {
        exit(1);
    }
    return 0;
}

// ---- the parsers

// sysfs_parse_hex() written another way: the form first, all of it, then the value from its
// digits without leading zeros, of which there can be any number
[[nodiscard]] static bool naive_hex(const char *text, unsigned max, unsigned *value)
{
    static const char digits[] = "0123456789abcdef";
    if (strncmp(text, "0x", 2) != 0 || text[2] == '\0'
        || strspn(&text[2], digits) != strlen(&text[2])) {
        return false;
    }
    const char *significant = &text[2];
    while (significant[0] == '0' && significant[1] != '\0') {
        significant++;
    }
    if (strlen(significant) > 8) {
        return false;   // more than 32 bits, above any MAX
    }
    unsigned long long n = 0;
    for (const char *p = significant; *p != '\0'; p++) {
        n = n * 16 + (unsigned long long)(strchr(digits, *p) - digits);
    }
    if (n > max) {
        return false;
    }
    *value = (unsigned)n;
    return true;
}

// v4's test, "[integrity]" or "[confidentiality]" anywhere, by a search of its own
[[nodiscard]] static bool naive_lockdown(const char *text)
{
    static const char *const words[] = { "[integrity]", "[confidentiality]" };
    for (size_t w = 0; w < 2; w++) {
        const size_t length = strlen(words[w]);
        for (const char *p = text; *p != '\0'; p++) {
            if (strncmp(p, words[w], length) == 0) {
                return true;
            }
        }
    }
    return false;
}

static void check_parsers(const char *text)
{
    static const unsigned maxima[] = { 0, 1, 9, 15, 16, 255, 0xffff, 0xffffff, UINT_MAX };
    for (size_t i = 0; i < sizeof maxima / sizeof maxima[0]; i++) {
        unsigned got = 12345;
        unsigned want = 12345;
        const bool ok = sysfs_parse_hex(text, maxima[i], &got);
        FUZZ_CHECK(ok == naive_hex(text, maxima[i], &want) && got == want);
    }
    bool yes = false;
    const bool ok = sysfs_parse_yes_no(text, &yes);
    FUZZ_CHECK(ok == ((text[0] == 'Y' || text[0] == 'N') && text[1] == '\0'));
    FUZZ_CHECK(!ok || yes == (text[0] == 'Y'));
    FUZZ_CHECK(sysfs_lockdown_blocks_writes(text) == naive_lockdown(text));
}

// ---- a file read whole

// What sysfs_read() must make of a file of LENGTH bytes at DATA, read into SIZE bytes: too
// long unless it fits with its NUL; malformed with a NUL inside; else the bytes without one
// line break at their end
[[nodiscard]] static enum sysfs_status naive_read(const uint8_t *data, size_t length, size_t size,
                                                  size_t *text_length)
{
    *text_length = 0;
    if (size == 0 || length > size - 1) {
        return SYSFS_TOO_LONG;
    }
    if (memchr(data, '\0', length) != nullptr) {
        return SYSFS_MALFORMED;
    }
    *text_length = length > 0 && data[length - 1] == '\n' ? length - 1 : length;
    return SYSFS_OK;
}

static void write_file(const uint8_t *data, size_t size)
{
    const int fd = open(file_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    size_t done = 0;
    while (fd >= 0 && done < size) {
        const ssize_t n = write(fd, &data[done], size - done);
        if (n <= 0) {
            break;
        }
        done += (size_t)n;
    }
    if (fd < 0 || done != size || close(fd) != 0) {
        perror("fuzz_sysfs: the scratch file");
        abort();
    }
}

static void check_read(const uint8_t *data, size_t size)
{
    write_file(data, size);
    const size_t sizes[] = { 0, 1, 2, 3, 8, 32, size, size + 1, size + 2, 4096 };
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
        char *text = fuzz_copy("Z", 1);   // so a buffer of size 0 is one that mustn't be touched
        if (sizes[i] > 0) {
            free(text);
            text = malloc(sizes[i]);
            if (text == nullptr) {
                abort();
            }
            memset(text, 'Z', sizes[i]);
        }
        size_t length = 0;
        const enum sysfs_status want = naive_read(data, size, sizes[i], &length);
        FUZZ_CHECK(sysfs_read(file_path, text, sizes[i]) == want);
        if (sizes[i] == 0) {
            FUZZ_CHECK(text[0] == 'Z');
        } else if (want == SYSFS_OK) {
            FUZZ_CHECK(memcmp(text, data, length) == 0 && text[length] == '\0');
        } else {
            FUZZ_CHECK(text[0] == '\0');
        }
        free(text);
    }

    // The values read from it, as egpu.c and run.c read them
    size_t length = 0;
    const enum sysfs_status read = naive_read(data, size, 32, &length);
    char *text = fuzz_string(data, length);
    unsigned want = 0;
    unsigned got = 0;
    const enum sysfs_status hex = read != SYSFS_OK            ? read
                                : naive_hex(text, 0xffff, &want) ? SYSFS_OK
                                                                 : SYSFS_MALFORMED;
    FUZZ_CHECK(sysfs_read_hex(file_path, 0xffff, &got) == hex && (hex != SYSFS_OK || got == want));
    bool yes = false;
    const enum sysfs_status yes_no = naive_read(data, size, 8, &length);
    FUZZ_CHECK(sysfs_read_yes_no(file_path, &yes)
               == (yes_no != SYSFS_OK                                          ? yes_no
                   : length == 1 && (text[0] == 'Y' || text[0] == 'N') ? SYSFS_OK
                                                                         : SYSFS_MALFORMED));
    free(text);
}

// ---- a link

// What sysfs_link_name() must give for a link to TARGET, into SIZE bytes: the last part of where
// it points, its trailing slashes aside
static void check_link(const char *target)
{
    (void)unlink(link_path);
    if (target[0] == '\0' || strlen(target) >= PATH_MAX || symlink(target, link_path) != 0) {
        return;   // no such link can be made
    }
    FUZZ_CHECK(sysfs_kind(link_path, false) == SYSFS_LINK);
    size_t end = strlen(target);
    while (end > 0 && target[end - 1] == '/') {
        end--;
    }
    const char *slash = memrchr(target, '/', end);
    const size_t start = slash != nullptr ? (size_t)(slash - target) + 1 : 0;
    const size_t length = end - start;
    const size_t sizes[] = { 0, 1, 2, 8, 13, 64, 256, 4096 };
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
        char *name = malloc(sizes[i] > 0 ? sizes[i] : 1);
        if (name == nullptr) {
            abort();
        }
        name[0] = 'Z';
        const enum sysfs_status want = sizes[i] == 0     ? SYSFS_TOO_LONG
                                     : length == 0        ? SYSFS_MALFORMED
                                     : length >= sizes[i] ? SYSFS_TOO_LONG
                                                          : SYSFS_OK;
        FUZZ_CHECK(sysfs_link_name(link_path, name, sizes[i]) == want);
        if (sizes[i] == 0) {
            FUZZ_CHECK(name[0] == 'Z');
        } else if (want == SYSFS_OK) {
            FUZZ_CHECK(memcmp(name, &target[start], length) == 0 && name[length] == '\0');
        } else {
            FUZZ_CHECK(name[0] == '\0');
        }
        free(name);
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    check_parsers(text);
    check_read(data, size);
    check_link(text);
    free(text);
    return 0;
}
