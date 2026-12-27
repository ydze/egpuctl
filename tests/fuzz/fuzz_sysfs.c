/**
 * @file fuzz_sysfs.c
 * @brief Fuzz target of sysfs.c: its parsers on the input as text, and its reads on a file and a
 * link made from the input.
 *
 * @details Checks sysfs_parse_hex(), sysfs_parse_yes_no() and sysfs_lockdown_blocks_writes() on
 * the input as text, each against a naive version; then, in a scratch folder in /tmp, writes the
 * input to a file and makes a link that points to the input as text, and checks sysfs_read_hex(),
 * sysfs_read_yes_no() and sysfs_kind() on them, and sysfs_read() and sysfs_link_name() into buffers
 * of several sizes, each allocated at exactly its size. It is needed because egpuctl reads the PCI
 * devices' attributes, the driver bound to the GPU and the kernel's settings through these
 * functions as root, and a file or a link no test thought of must neither overrun a buffer nor read
 * wrong (C2, C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see sysfs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <fcntl.h>
#include <limits.h>
#include <unistd.h>

#include "fuzz.h"
#include "sysfs.h"

/** @brief The scratch folder, which mkdtemp() names. */
static char folder[] = "/tmp/egpuctl-fuzz-sysfs.XXXXXX";

/** @brief The file the input is written to, in the scratch folder. */
static char file_path[sizeof folder + 8];

/** @brief The link that points to the input as text, in the scratch folder. */
static char link_path[sizeof folder + 8];

/**
 * @brief Removes the scratch folder, with the file and the link in it.
 *
 * @details It is needed so that the target leaves nothing in /tmp. It runs at exit, through
 * atexit().
 */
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

/**
 * @brief sysfs_parse_hex() written another way.
 *
 * @details Checks the form first, all of it, then takes the value from its digits without
 * leading zeros, of which there can be any number. It is needed as the naive version
 * sysfs_parse_hex() is checked against. It is used by check_parsers() and check_read().
 *
 * @param[in]  text   The text.
 * @param[in]  max    The largest value allowed.
 * @param[out] value  Receives the value; left as it was on failure.
 *
 * @retval true   @p text is 0x and hex digits, of a value up to @p max.
 * @retval false  Otherwise.
 */
[[nodiscard]] static bool naive_hex(const char *text, unsigned max, unsigned *value)
{
    static const char digits[] = "0123456789abcdef";
    if (strncmp(text, "0x", 2) != 0 || text[2] == '\0' || strspn(&text[2], digits) != strlen(&text[2])) {
        return false;
    }
    const char *significant = &text[2];
    while (significant[0] == '0' && significant[1] != '\0') {
        significant++;
    }
    // More than 32 bits, above any MAX
    if (strlen(significant) > 8) {
        return false;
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

/**
 * @brief sysfs_lockdown_blocks_writes() written another way.
 *
 * @details Looks for "[integrity]" or "[confidentiality]" anywhere in the text, one after the
 * other, as grep would. It is needed as the naive version sysfs_lockdown_blocks_writes() is
 * checked against. It is used by check_parsers().
 *
 * @param[in] text  The text of /sys/kernel/security/lockdown.
 *
 * @retval true   The lockdown blocks writes to PCI registers.
 * @retval false  It doesn't.
 */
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

/**
 * @brief Checks the parsers on the input as text, each against its naive version.
 *
 * @details sysfs_parse_hex() with several maxima, sysfs_parse_yes_no() and
 * sysfs_lockdown_blocks_writes(). It is needed because they take apart what egpuctl reads from
 * sysfs. It runs first for each input.
 *
 * @param[in] text  The input as text.
 */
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

/**
 * @brief Tells what sysfs_read() must make of a file of @p length bytes at @p data, read into
 * @p size bytes.
 *
 * @details Too long unless it fits with its NUL; malformed with a NUL inside; else the bytes,
 * without one line break at their end. It is needed as the naive version sysfs_read() is checked
 * against. It is used by check_read().
 *
 * @param[in]  data         The file's bytes.
 * @param[in]  length       How many.
 * @param[in]  size         The size of the buffer read into.
 * @param[out] text_length  Receives the length of the text read; 0 on failure.
 *
 * @return What sysfs_read() must return.
 */
[[nodiscard]] static enum sysfs_status naive_read(const uint8_t *data, size_t length, size_t size, size_t *text_length)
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

/**
 * @brief Writes the input to the scratch file, and aborts if it can't.
 *
 * @details It is needed so that the reads have a file to read. It is used by check_read().
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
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

/**
 * @brief Checks sysfs_read() and the values read with it on the input as a file.
 *
 * @details Reads the file into buffers of several sizes, each allocated at exactly its size, and
 * checks the result and the text against naive_read(); a buffer of size 0 must stay untouched. Then
 * reads it as egpu.c and lock.c read values, as hex and as Y or N. It is needed because every
 * attribute egpuctl reads comes through sysfs_read(). It runs for each input, after
 * check_parsers().
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void check_read(const uint8_t *data, size_t size)
{
    write_file(data, size);
    const size_t sizes[] = { 0, 1, 2, 3, 8, 32, size, size + 1, size + 2, 4096 };
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
        // For size 0, a buffer of one byte, which must stay as it is
        char *text = fuzz_copy("Z", 1);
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

    // The values read from it, as egpu.c and lock.c read them
    size_t length = 0;
    const enum sysfs_status read = naive_read(data, size, 32, &length);
    char *text = fuzz_string(data, length);
    unsigned want = 0;
    unsigned got = 0;
    const enum sysfs_status hex = read != SYSFS_OK ? read : naive_hex(text, 0xffff, &want) ? SYSFS_OK : SYSFS_MALFORMED;
    FUZZ_CHECK(sysfs_read_hex(file_path, 0xffff, &got) == hex && (hex != SYSFS_OK || got == want));
    bool yes = false;
    const enum sysfs_status yes_no = naive_read(data, size, 8, &length);
    FUZZ_CHECK(sysfs_read_yes_no(file_path, &yes) == (yes_no != SYSFS_OK ? yes_no : length == 1 && (text[0] == 'Y' || text[0] == 'N') ? SYSFS_OK : SYSFS_MALFORMED));
    free(text);
}

// ---- a link

/**
 * @brief Checks sysfs_kind() and sysfs_link_name() on a link to @p target.
 *
 * @details Makes the link, if one can be made, which sysfs_kind() must see as a link, and reads its
 * name into buffers of several sizes, each allocated at exactly its size: the last part of where it
 * points, its trailing slashes aside, or too long, or malformed where there is no such part; a
 * buffer of size 0 must stay untouched. It is needed because link names the driver bound to the GPU
 * from its link in sysfs. It runs for each input, last.
 *
 * @param[in] target  The input as text, which the link points to.
 */
static void check_link(const char *target)
{
    (void)unlink(link_path);
    // A target no link can have
    if (target[0] == '\0' || strlen(target) >= PATH_MAX || symlink(target, link_path) != 0) {
        return;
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
        const enum sysfs_status want = sizes[i] == 0 ? SYSFS_TOO_LONG : length == 0 ? SYSFS_MALFORMED : length >= sizes[i] ? SYSFS_TOO_LONG : SYSFS_OK;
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
