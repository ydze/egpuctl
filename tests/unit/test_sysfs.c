/**
 * @file test_sysfs.c
 * @brief Unit test of sysfs.c: small files read safely, what is at a path, links, a value
 * written, the parsers and paths.
 *
 * @details Makes files, a folder, links and a FIFO in a scratch folder in /tmp and reads them
 * through sysfs.c: values that just fit their buffer and ones a byte longer, a NUL inside a value,
 * a folder, a link, a FIFO and a file that can't be read; a procfs file, which says it is empty;
 * what is at each path; where links point; sysfs_write(), which replaces all that was there with
 * the value, never writes through a link, into a folder or a FIFO, or into a new file, and reports
 * a write that stops partway; then the parsers on every form the kernel writes and many it doesn't,
 * and paths that just fit and one a byte longer. It is needed because egpuctl, as root, decides
 * from these values which devices to write, and writes power/control through this code: a value cut
 * short, or a file that isn't what it should be, must be an error (C2). It runs as CTest's test
 * sysfs; the check fakesys reads the reference through sysfs.c.
 *
 * @see sysfs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#include "check.h"
#include "sysfs.h"

/** @brief The scratch folder; mkdtemp() fills in the X's. */
static char folder[] = "/tmp/egpuctl-sysfs-test.XXXXXX";

/** @brief The names the test made in the scratch folder, which it removes at its end. */
static char made[32][64];

/** @brief How many names made holds. */
static int made_count;

/**
 * @brief Gives the path of @p name in the scratch folder.
 *
 * @details Writes the path into one of two static buffers in turn, so that a call can take two
 * paths at once; aborts the test if it doesn't fit. It is needed to name every file the test
 * makes or reads. It is used throughout the test.
 *
 * @param[in] name  The name in the scratch folder.
 *
 * @return The path, valid until the call after next.
 */
static const char *at(const char *name)
{
    static char paths[2][SYSFS_PATH_SIZE];
    static int next;
    char *path = paths[next++ % 2];
    if (!sysfs_path(path, "%s/%s", folder, name)) {
        abort();
    }
    return path;
}

/**
 * @brief Notes @p name as made, so the test removes it at its end.
 *
 * @details Aborts the test when made is full. It is needed so that the scratch folder is left
 * empty and can be removed. It is used for each file, link and FIFO the test makes.
 *
 * @param[in] name  The name in the scratch folder.
 */
static void remember(const char *name)
{
    if (made_count == (int)(sizeof made / sizeof made[0])) {
        abort();
    }
    (void)snprintf(made[made_count++], sizeof made[0], "%s", name);
}

/**
 * @brief Makes the file @p name with @p length bytes of @p bytes and the permissions @p mode.
 *
 * @details Makes a new file, writes it and sets its permissions after the write, so that a file
 * no one can read can still be filled; aborts the test if any of it fails. It is needed for the
 * files the test reads and writes. It is used through MAKE(), and directly for a file with a NUL
 * in it or with other permissions.
 *
 * @param[in] name    The name in the scratch folder.
 * @param[in] bytes   What the file holds.
 * @param[in] length  How many bytes of @p bytes.
 * @param[in] mode    Its permissions.
 */
static void make_file(const char *name, const char *bytes, size_t length, mode_t mode)
{
    const int fd = open(at(name), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, bytes, length) != (ssize_t)length || close(fd) != 0 || chmod(at(name), mode) != 0) {
        abort();
    }
    remember(name);
}

/** @brief Makes the file @p name holding the string literal @p text, without its NUL. */
#define MAKE(name, text) make_file((name), (text), sizeof (text) - 1, 0644)

/**
 * @brief Makes the symbolic link @p name, pointing to @p target.
 *
 * @details Aborts the test if it fails. It is needed for the links that sysfs.c must not follow,
 * and those whose last part sysfs_link_name() reads. It is used for each link the test makes.
 *
 * @param[in] name    The link's name in the scratch folder.
 * @param[in] target  Where it points, as given.
 */
static void make_link(const char *name, const char *target)
{
    if (symlink(target, at(name)) != 0) {
        abort();
    }
    remember(name);
}

/**
 * @brief Checks that sysfs_read() of @p path into @p size bytes gives @p want and @p want_text.
 *
 * @details Fills the buffer with 'Z' first, and checks that nothing is written past @p size
 * bytes; with @p size 0 the text isn't compared. A failure prints what it got and what it wanted.
 * It is needed so that each read is one line of the test. It is used through READ(), and directly
 * for a path outside the scratch folder.
 *
 * @param[in] line       The test's line, which a failure names.
 * @param[in] path       The file to read.
 * @param[in] size       The size given to sysfs_read(), at most 64.
 * @param[in] want       What sysfs_read() must return.
 * @param[in] want_text  The text it must give.
 */
static void check_read(int line, const char *path, size_t size, enum sysfs_status want, const char *want_text)
{
    char text[64];
    memset(text, 'Z', sizeof text);
    const enum sysfs_status got = sysfs_read(path, text, size);
    bool ok = got == want && (size == 0 || strcmp(text, want_text) == 0);
    // Nothing written past size.
    for (size_t i = size; i < sizeof text; i++) {
        ok = ok && text[i] == 'Z';
    }
    if (!check_that(ok, line, "sysfs_read")) {
        printf("  %s: got %d [%.*s], want %d [%s]\n", path, got, (int)sizeof text, text, want, want_text);
    }
}

/**
 * @brief Checks that sysfs_parse_hex() of @p text up to @p max gives @p want_ok and @p want.
 *
 * @details The value is compared only when the parse worked. A failure prints what it got and
 * what it wanted. It is needed so that each text is one line of the test. It is used through
 * HEX().
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] text     The text to parse.
 * @param[in] max      The largest value accepted.
 * @param[in] want_ok  What sysfs_parse_hex() must return.
 * @param[in] want     The value it must give.
 */
static void check_hex(int line, const char *text, unsigned max, bool want_ok, unsigned want)
{
    unsigned value = 12345;
    const bool ok = sysfs_parse_hex(text, max, &value);
    if (!check_that(ok == want_ok && (!ok || value == want), line, "sysfs_parse_hex")) {
        printf("  [%s] max 0x%x: got %d 0x%x, want %d 0x%x\n", text, max, ok, value, want_ok, want);
    }
}

/** @brief Checks a read of the file @p name in the scratch folder with check_read(). */
#define READ(name, size, want, text) check_read(__LINE__, at(name), size, want, text)

/** @brief Checks a hexadecimal text with check_hex(). */
#define HEX(text, max, ok, value) check_hex(__LINE__, text, max, ok, value)

/**
 * @brief Runs the test: reads, values, what is at a path, links, writes, parsers and paths.
 *
 * @details Makes the scratch folder, makes every check in turn, removes the folder and ends with
 * check_summary(). It is needed as the test's program. It runs as CTest's test sysfs.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    if (mkdtemp(folder) == nullptr) {
        abort();
    }

    // Reading: only the kernel's one line break is removed; a value fits where its line break, if
    // it has one, and its NUL fit too, and one a byte longer is too long; a path that goes through
    // a file gives ENOTDIR.
    MAKE("vendor", "0x10de\n");
    MAKE("class", "0x030000\n");
    MAKE("empty", "");
    MAKE("newline", "\n");
    MAKE("no-newline", "abc");
    MAKE("two-newlines", "abc\n\n");
    MAKE("seven", "abcdefg");
    MAKE("seven-newline", "abcdefg\n");
    MAKE("eight", "abcdefgh");
    make_file("nul", "a\0b\n", 4, 0644);
    make_file("locked", "secret\n", 7, 0000);
    READ("vendor", 64, SYSFS_OK, "0x10de");
    READ("empty", 64, SYSFS_OK, "");
    READ("newline", 64, SYSFS_OK, "");
    READ("no-newline", 64, SYSFS_OK, "abc");
    READ("two-newlines", 64, SYSFS_OK, "abc\n");
    READ("seven", 8, SYSFS_OK, "abcdefg");
    READ("eight", 8, SYSFS_TOO_LONG, "");
    READ("seven-newline", 9, SYSFS_OK, "abcdefg");
    READ("seven-newline", 8, SYSFS_TOO_LONG, "");
    READ("vendor", 0, SYSFS_TOO_LONG, "");
    READ("nul", 64, SYSFS_MALFORMED, "");
    READ("missing", 64, SYSFS_MISSING, "");
    READ("vendor/below", 64, SYSFS_MISSING, "");

    // A folder, a link, which isn't followed at the end of a path, and a FIFO, which doesn't make
    // the read hang.
    if (mkdir(at("folder"), 0755) != 0 || mkfifo(at("fifo"), 0644) != 0) {
        abort();
    }
    remember("fifo");
    make_link("link", "vendor");
    make_link("dangling", "nowhere");
    READ("folder", 64, SYSFS_UNREADABLE, "");
    READ("link", 64, SYSFS_UNREADABLE, "");
    READ("fifo", 64, SYSFS_UNREADABLE, "");
    // Root reads a file whatever its permissions.
    if (geteuid() != 0) {
        READ("locked", 64, SYSFS_UNREADABLE, "");
    }

    // A procfs file says it is 0 bytes long, and has more
    check_read(__LINE__, "/proc/self/comm", 64, SYSFS_OK, "test_sysfs");

    // Values
    unsigned value = 0;
    bool yes = false;
    CHECK(sysfs_read_hex(at("vendor"), 0xffff, &value) == SYSFS_OK && value == 0x10de);
    CHECK(sysfs_read_hex(at("class"), 0xffffff, &value) == SYSFS_OK && value == 0x030000);
    CHECK(sysfs_read_hex(at("class"), 0xffff, &value) == SYSFS_MALFORMED);
    CHECK(sysfs_read_hex(at("no-newline"), 0xffff, &value) == SYSFS_MALFORMED);
    CHECK(sysfs_read_hex(at("missing"), 0xffff, &value) == SYSFS_MISSING);
    MAKE("long-hex", "0x00000000000000000000000000000010de\n");
    CHECK(sysfs_read_hex(at("long-hex"), 0xffff, &value) == SYSFS_TOO_LONG);
    MAKE("yes", "Y\n");
    MAKE("no", "N\n");
    CHECK(sysfs_read_yes_no(at("yes"), &yes) == SYSFS_OK && yes);
    CHECK(sysfs_read_yes_no(at("no"), &yes) == SYSFS_OK && !yes);
    CHECK(sysfs_read_yes_no(at("vendor"), &yes) == SYSFS_MALFORMED);
    CHECK(sysfs_read_yes_no(at("missing"), &yes) == SYSFS_MISSING);

    // What a path is
    CHECK(sysfs_kind(at("vendor"), false) == SYSFS_FILE);
    CHECK(sysfs_kind(at("folder"), false) == SYSFS_DIRECTORY);
    CHECK(sysfs_kind(at("link"), false) == SYSFS_LINK);
    CHECK(sysfs_kind(at("link"), true) == SYSFS_FILE);
    CHECK(sysfs_kind(at("dangling"), false) == SYSFS_LINK);
    CHECK(sysfs_kind(at("dangling"), true) == SYSFS_ABSENT);
    CHECK(sysfs_kind(at("fifo"), false) == SYSFS_OTHER);
    CHECK(sysfs_kind(at("missing"), false) == SYSFS_ABSENT);
    CHECK(sysfs_kind(at("vendor/below"), true) == SYSFS_ABSENT);

    // Links
    char name[16];
    make_link("driver", "../../../../../../bus/pci/drivers/nvidia");
    make_link("slash", "a/b/c/");
    make_link("plain", "x");
    make_link("root", "/");
    CHECK(sysfs_link_name(at("driver"), name, sizeof name) == SYSFS_OK && strcmp(name, "nvidia") == 0);
    CHECK(sysfs_link_name(at("driver"), name, 7) == SYSFS_OK && strcmp(name, "nvidia") == 0);
    CHECK(sysfs_link_name(at("driver"), name, 6) == SYSFS_TOO_LONG && name[0] == '\0');
    CHECK(sysfs_link_name(at("slash"), name, sizeof name) == SYSFS_OK && strcmp(name, "c") == 0);
    CHECK(sysfs_link_name(at("plain"), name, sizeof name) == SYSFS_OK && strcmp(name, "x") == 0);
    CHECK(sysfs_link_name(at("root"), name, sizeof name) == SYSFS_MALFORMED);
    CHECK(sysfs_link_name(at("vendor"), name, sizeof name) == SYSFS_UNREADABLE);
    CHECK(sysfs_link_name(at("missing"), name, sizeof name) == SYSFS_MISSING);

    // Writing, as the lock writes "on" to power/control: the value replaces what was there, whole,
    // so the file holds "on\n" alone, without the "o\n" left of "auto\n".
    MAKE("control", "auto\n");
    CHECK(sysfs_write(at("control"), "on\n"));
    READ("control", 4, SYSFS_OK, "on");
    // Never through a link at the end, whose target stays as it was; never into a folder or a
    // FIFO, which has no reader and mustn't make the write hang; never a new file.
    CHECK(!sysfs_write(at("link"), "on\n"));
    READ("vendor", 64, SYSFS_OK, "0x10de");
    CHECK(!sysfs_write(at("folder"), "on\n"));
    CHECK(!sysfs_write(at("fifo"), "on\n"));
    CHECK(!sysfs_write(at("missing"), "on\n"));
    CHECK(sysfs_kind(at("missing"), false) == SYSFS_ABSENT);
    CHECK(!sysfs_write(at("dangling"), "on\n"));
    CHECK(sysfs_kind(at("nowhere"), false) == SYSFS_ABSENT);
    // A write that stops partway: with a file size limit of 1 byte, "o" goes in, then the
    // rest fails with EFBIG, as SIGXFSZ is ignored
    struct rlimit before;
    if (getrlimit(RLIMIT_FSIZE, &before) != 0 || signal(SIGXFSZ, SIG_IGN) == SIG_ERR) {
        abort();
    }
    const struct rlimit one_byte = {
        .rlim_cur = 1,
        .rlim_max = before.rlim_max,
    };
    if (setrlimit(RLIMIT_FSIZE, &one_byte) != 0) {
        abort();
    }
    CHECK(!sysfs_write(at("control"), "on\n"));
    if (setrlimit(RLIMIT_FSIZE, &before) != 0) {
        abort();
    }
    READ("control", 64, SYSFS_OK, "o");

    // The hexadecimal parser accepts the kernel's form, with any number of leading zeros, and
    // nothing else
    HEX("0x10de", 0xffff, true, 0x10de);
    HEX("0x0", 0xffff, true, 0);
    HEX("0x030000", 0xffffff, true, 0x030000);
    HEX("0x0000000010de", 0xffff, true, 0x10de);
    HEX("0xffff", 0xffff, true, 0xffff);
    HEX("0x10000", 0xffff, false, 0);
    HEX("0xffffffff", 0xffffffff, true, 0xffffffff);
    HEX("0x100000000", 0xffffffff, false, 0);
    HEX("0x0", 0, true, 0);
    HEX("0x1", 0, false, 0);
    HEX("", 0xffff, false, 0);
    HEX("0", 0xffff, false, 0);
    HEX("0x", 0xffff, false, 0);
    HEX("x10de", 0xffff, false, 0);
    HEX("10de", 0xffff, false, 0);
    HEX("0X10de", 0xffff, false, 0);
    HEX("0x10DE", 0xffff, false, 0);
    HEX("0x10de ", 0xffff, false, 0);
    HEX(" 0x10de", 0xffff, false, 0);
    HEX("0x-1", 0xffff, false, 0);
    HEX("0x1g", 0xffff, false, 0);
    HEX("0x10de\n", 0xffff, false, 0);

    CHECK(sysfs_parse_yes_no("Y", &yes) && yes);
    CHECK(sysfs_parse_yes_no("N", &yes) && !yes);
    CHECK(!sysfs_parse_yes_no("y", &yes) && !sysfs_parse_yes_no("n", &yes));
    CHECK(!sysfs_parse_yes_no("1", &yes) && !sysfs_parse_yes_no("0", &yes));
    CHECK(!sysfs_parse_yes_no("", &yes) && !sysfs_parse_yes_no("YN", &yes));
    CHECK(!sysfs_parse_yes_no("Y ", &yes));

    // Lockdown: only the modes integrity and confidentiality block the writes, in brackets
    CHECK(!sysfs_lockdown_blocks_writes("[none] integrity confidentiality"));
    CHECK(sysfs_lockdown_blocks_writes("none [integrity] confidentiality"));
    CHECK(sysfs_lockdown_blocks_writes("none integrity [confidentiality]"));
    CHECK(!sysfs_lockdown_blocks_writes(""));
    CHECK(!sysfs_lockdown_blocks_writes("none integrity confidentiality"));
    CHECK(!sysfs_lockdown_blocks_writes("[integrity"));

    // Paths
    static char long_name[SYSFS_PATH_SIZE + 1];
    char path[SYSFS_PATH_SIZE];
    CHECK(sysfs_path(path, "/sys/bus/pci/devices/%s/vendor", "0000:03:00.0") && strcmp(path, "/sys/bus/pci/devices/0000:03:00.0/vendor") == 0);
    memset(long_name, 'a', SYSFS_PATH_SIZE - 1);
    CHECK(sysfs_path(path, "%s", long_name) && strlen(path) == SYSFS_PATH_SIZE - 1);
    long_name[SYSFS_PATH_SIZE - 1] = 'a';
    CHECK(!sysfs_path(path, "%s", long_name) && path[0] == '\0');

    // Clean up the scratch folder
    for (int i = 0; i < made_count; i++) {
        (void)unlink(at(made[i]));
    }
    (void)rmdir(at("folder"));
    CHECK(rmdir(folder) == 0);

    return check_summary();
}
