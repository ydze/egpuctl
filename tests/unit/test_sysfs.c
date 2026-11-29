// test_sysfs.c - unit tests for sysfs.c: reading small files safely, what a path is, links,
// writing a value, and the parsers.
//
// The files are made by the test itself, in a scratch folder in /tmp.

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

static char folder[] = "/tmp/egpuctl-sysfs-test.XXXXXX";   // mkdtemp() fills in the X's
static char made[32][64];                                   // the names made in it, for the cleanup
static int made_count;

// The path of NAME in the scratch folder. Two static buffers: a call may need two paths.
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

static void remember(const char *name)
{
    if (made_count == (int)(sizeof made / sizeof made[0])) {
        abort();
    }
    (void)snprintf(made[made_count++], sizeof made[0], "%s", name);
}

static void make_file(const char *name, const char *bytes, size_t length, mode_t mode)
{
    const int fd = open(at(name), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, bytes, length) != (ssize_t)length || close(fd) != 0
        || chmod(at(name), mode) != 0) {
        abort();
    }
    remember(name);
}

#define MAKE(name, text) make_file((name), (text), sizeof (text) - 1, 0644)

static void make_link(const char *name, const char *target)
{
    if (symlink(target, at(name)) != 0) {
        abort();
    }
    remember(name);
}

static void check_read(int line, const char *path, size_t size, enum sysfs_status want,
                       const char *want_text)
{
    char text[64];
    memset(text, 'Z', sizeof text);
    const enum sysfs_status got = sysfs_read(path, text, size);
    bool ok = got == want && (size == 0 || strcmp(text, want_text) == 0);
    for (size_t i = size; i < sizeof text; i++) {
        ok = ok && text[i] == 'Z';   // nothing written past SIZE
    }
    if (!check_that(ok, line, "sysfs_read")) {
        printf("  %s: got %d [%.*s], want %d [%s]\n", path, got, (int)sizeof text, text, want,
               want_text);
    }
}

static void check_hex(int line, const char *text, unsigned max, bool want_ok, unsigned want)
{
    unsigned value = 12345;
    const bool ok = sysfs_parse_hex(text, max, &value);
    if (!check_that(ok == want_ok && (!ok || value == want), line, "sysfs_parse_hex")) {
        printf("  [%s] max 0x%x: got %d 0x%x, want %d 0x%x\n", text, max, ok, value, want_ok, want);
    }
}

#define READ(name, size, want, text) check_read(__LINE__, at(name), size, want, text)
#define HEX(text, max, ok, value) check_hex(__LINE__, text, max, ok, value)

int main(void)
{
    if (mkdtemp(folder) == nullptr) {
        abort();
    }

    // Reading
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
    READ("two-newlines", 64, SYSFS_OK, "abc\n");   // only the kernel's one line break goes
    READ("seven", 8, SYSFS_OK, "abcdefg");         // just fits with its NUL
    READ("eight", 8, SYSFS_TOO_LONG, "");          // one byte too long
    READ("seven-newline", 9, SYSFS_OK, "abcdefg");
    READ("seven-newline", 8, SYSFS_TOO_LONG, "");  // the line break needs room too
    READ("vendor", 0, SYSFS_TOO_LONG, "");
    READ("nul", 64, SYSFS_MALFORMED, "");
    READ("missing", 64, SYSFS_MISSING, "");
    READ("vendor/below", 64, SYSFS_MISSING, "");   // a file in the path: ENOTDIR

    if (mkdir(at("folder"), 0755) != 0 || mkfifo(at("fifo"), 0644) != 0) {
        abort();
    }
    remember("fifo");
    make_link("link", "vendor");
    make_link("dangling", "nowhere");
    READ("folder", 64, SYSFS_UNREADABLE, "");
    READ("link", 64, SYSFS_UNREADABLE, "");        // the link at the end isn't followed
    READ("fifo", 64, SYSFS_UNREADABLE, "");        // and a FIFO doesn't make it hang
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
    CHECK(sysfs_link_name(at("driver"), name, sizeof name) == SYSFS_OK
          && strcmp(name, "nvidia") == 0);
    CHECK(sysfs_link_name(at("driver"), name, 7) == SYSFS_OK && strcmp(name, "nvidia") == 0);
    CHECK(sysfs_link_name(at("driver"), name, 6) == SYSFS_TOO_LONG && name[0] == '\0');
    CHECK(sysfs_link_name(at("slash"), name, sizeof name) == SYSFS_OK && strcmp(name, "c") == 0);
    CHECK(sysfs_link_name(at("plain"), name, sizeof name) == SYSFS_OK && strcmp(name, "x") == 0);
    CHECK(sysfs_link_name(at("root"), name, sizeof name) == SYSFS_MALFORMED);
    CHECK(sysfs_link_name(at("vendor"), name, sizeof name) == SYSFS_UNREADABLE);
    CHECK(sysfs_link_name(at("missing"), name, sizeof name) == SYSFS_MISSING);

    // Writing, as v4's echo on > power/control: the value replaces what was there, whole
    MAKE("control", "auto\n");
    CHECK(sysfs_write(at("control"), "on\n"));
    READ("control", 4, SYSFS_OK, "on");             // "on\n" alone, without "o\n" from "auto\n"
    // Never through a link at the end, never into a folder or a FIFO, never a new file
    CHECK(!sysfs_write(at("link"), "on\n"));
    READ("vendor", 64, SYSFS_OK, "0x10de");         // the link's target is as it was
    CHECK(!sysfs_write(at("folder"), "on\n"));
    CHECK(!sysfs_write(at("fifo"), "on\n"));        // no reader, and it doesn't hang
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
    const struct rlimit one_byte = { .rlim_cur = 1, .rlim_max = before.rlim_max };
    if (setrlimit(RLIMIT_FSIZE, &one_byte) != 0) {
        abort();
    }
    CHECK(!sysfs_write(at("control"), "on\n"));
    if (setrlimit(RLIMIT_FSIZE, &before) != 0) {
        abort();
    }
    READ("control", 64, SYSFS_OK, "o");

    // The hexadecimal parser accepts exactly what the kernel writes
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

    // Lockdown, as v4 tests it
    CHECK(!sysfs_lockdown_blocks_writes("[none] integrity confidentiality"));
    CHECK(sysfs_lockdown_blocks_writes("none [integrity] confidentiality"));
    CHECK(sysfs_lockdown_blocks_writes("none integrity [confidentiality]"));
    CHECK(!sysfs_lockdown_blocks_writes(""));
    CHECK(!sysfs_lockdown_blocks_writes("none integrity confidentiality"));
    CHECK(!sysfs_lockdown_blocks_writes("[integrity"));

    // Paths
    static char long_name[SYSFS_PATH_SIZE + 1];
    char path[SYSFS_PATH_SIZE];
    CHECK(sysfs_path(path, "/sys/bus/pci/devices/%s/vendor", "0000:03:00.0")
          && strcmp(path, "/sys/bus/pci/devices/0000:03:00.0/vendor") == 0);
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
