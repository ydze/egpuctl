// test_files.c - unit tests for files.c: reading a file whole, looking for a text in a file of
// any length, writing a file whole (S6) and removing one.
//
// The files are made by the test itself, in a scratch folder in the current directory. The test
// runs as the user, so the files it writes have the user as owner; check_blocks.py writes root's
// files, in the fake system.

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "check.h"
#include "files.h"
#include "sysfs.h"

static char folder[] = "files-test.XXXXXX";   // mkdtemp() fills in the X's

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

static void make(const char *name, const char *data, size_t length, mode_t mode)
{
    const int fd = open(at(name), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, data, length) != (ssize_t)length || close(fd) != 0
        || chmod(at(name), mode) != 0) {
        abort();
    }
}

#define MAKE(name, text) make((name), (text), sizeof (text) - 1, 0644)

static void make_link(const char *name, const char *target)
{
    if (symlink(target, at(name)) != 0) {
        abort();
    }
}

// Whether the file NAME holds exactly LENGTH bytes of DATA, with permissions MODE
static bool holds(const char *name, const char *data, size_t length, mode_t mode)
{
    static struct files_data file;
    struct stat st;
    return lstat(at(name), &st) == 0 && S_ISREG(st.st_mode) && (st.st_mode & 07777u) == mode
           && files_read(at(name), &file) == FILES_OK && file.length == length
           && memcmp(file.data, data, length) == 0;
}

#define HOLDS(name, text, mode) holds((name), (text), sizeof (text) - 1, (mode))

// How many temporary files files_write() left in the scratch folder
static int leftovers(void)
{
    DIR *dir = opendir(folder);
    if (dir == nullptr) {
        abort();
    }
    int count = 0;
    for (const struct dirent *entry = readdir(dir); entry != nullptr; entry = readdir(dir)) {
        if (strstr(entry->d_name, ".egpuctl-") != nullptr) {
            count++;
        }
    }
    (void)closedir(dir);
    return count;
}

// Removes everything in the scratch folder, one folder deep, then the folder
static void clean_up(void)
{
    DIR *dir = opendir(folder);
    if (dir == nullptr) {
        abort();
    }
    for (const struct dirent *entry = readdir(dir); entry != nullptr; entry = readdir(dir)) {
        if (strcmp(entry->d_name, ".") != 0 && strcmp(entry->d_name, "..") != 0
            && unlink(at(entry->d_name)) != 0) {
            (void)rmdir(at(entry->d_name));
        }
    }
    (void)closedir(dir);
    CHECK(rmdir(folder) == 0);
}

static constexpr char NEEDLE[] =
    "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0";
static constexpr size_t NEEDLE_LENGTH = sizeof NEEDLE - 1;

// files_contains() on a file of SIZE bytes of 'x' with NEEDLE at OFFSET, or NEEDLE's first
// LENGTH bytes there
static bool contains_at(size_t size, size_t offset, size_t length)
{
    static char data[4 * FILES_CHUNK];
    memset(data, 'x', size);
    memcpy(&data[offset], NEEDLE, length);
    make("haystack", data, size, 0644);
    return files_contains(at("haystack"), NEEDLE);
}

int main(void)
{
    if (mkdtemp(folder) == nullptr) {
        abort();
    }
    (void)umask(0077);   // the modes below come from files.c, never from the umask

    // v4's [[ -f ]]: a regular file, behind a link too
    MAKE("file", "x");
    make_link("link", "file");
    make_link("dangling", "nowhere");
    if (mkdir(at("folder"), 0755) != 0 || mkfifo(at("fifo"), 0644) != 0) {
        abort();
    }
    CHECK(files_is_file(at("file")));
    CHECK(files_is_file(at("link")));
    CHECK(!files_is_file(at("dangling")));
    CHECK(!files_is_file(at("folder")));
    CHECK(!files_is_file(at("fifo")));
    CHECK(!files_is_file(at("missing")));
    CHECK(!files_is_file(at("file/below")));

    // Reading whole: every byte, and the file's owner, group, permissions and times
    static struct files_data data;
    make("bytes", "a\0b\nc", 5, 0640);
    const struct timespec times[2] = { { 1000000000, 500 }, { 1200000000, 250 } };
    if (utimensat(AT_FDCWD, at("bytes"), times, 0) != 0) {
        abort();
    }
    CHECK(files_read(at("bytes"), &data) == FILES_OK && data.length == 5
          && memcmp(data.data, "a\0b\nc", 5) == 0);
    CHECK(data.attributes.mode == 0640 && data.attributes.owner == getuid()
          && data.attributes.group == getgid() && data.attributes.keep_times);
    CHECK(data.attributes.times[0].tv_sec == 1000000000 && data.attributes.times[0].tv_nsec == 500
          && data.attributes.times[1].tv_sec == 1200000000
          && data.attributes.times[1].tv_nsec == 250);
    CHECK(files_read(at("link"), &data) == FILES_OK && data.length == 1 && data.data[0] == 'x');
    MAKE("empty", "");
    CHECK(files_read(at("empty"), &data) == FILES_OK && data.length == 0);
    CHECK(files_read(at("missing"), &data) == FILES_MISSING && data.length == 0);
    CHECK(files_read(at("dangling"), &data) == FILES_MISSING);
    CHECK(files_read(at("folder"), &data) == FILES_MISSING);
    CHECK(files_read(at("fifo"), &data) == FILES_MISSING);   // and doesn't hang

    static char big[FILES_SIZE + 1];
    memset(big, 'y', sizeof big);
    make("just-fits", big, FILES_SIZE, 0644);
    make("too-long", big, FILES_SIZE + 1, 0644);
    CHECK(files_read(at("just-fits"), &data) == FILES_OK && data.length == FILES_SIZE);
    CHECK(files_read(at("too-long"), &data) == FILES_TOO_LONG && data.length == 0);
    if (geteuid() != 0) {
        make("locked", "secret", 6, 0000);
        CHECK(files_read(at("locked"), &data) == FILES_FAILED && data.error == EACCES
              && data.length == 0);
    }

    // Looking for a text: anywhere, also where it runs from one chunk into the next
    CHECK(files_contains(at("bytes"), "b\nc"));
    CHECK(!files_contains(at("bytes"), "bc"));
    for (size_t k = 0; k <= NEEDLE_LENGTH; k++) {
        for (size_t chunk = 1; chunk <= 2; chunk++) {
            const size_t offset = chunk * FILES_CHUNK - k;
            if (!check_that(contains_at(4 * FILES_CHUNK, offset, NEEDLE_LENGTH), __LINE__,
                            "files_contains")) {
                printf("  at offset %zu\n", offset);
            }
        }
    }
    CHECK(contains_at(4 * FILES_CHUNK, 0, NEEDLE_LENGTH));
    CHECK(contains_at(4 * FILES_CHUNK, 4 * FILES_CHUNK - NEEDLE_LENGTH, NEEDLE_LENGTH));
    CHECK(contains_at(NEEDLE_LENGTH, 0, NEEDLE_LENGTH));
    CHECK(!contains_at(NEEDLE_LENGTH - 1, 0, NEEDLE_LENGTH - 1));
    CHECK(!contains_at(4 * FILES_CHUNK, FILES_CHUNK - 40, NEEDLE_LENGTH - 1));
    CHECK(!contains_at(4 * FILES_CHUNK, 4 * FILES_CHUNK - NEEDLE_LENGTH + 1, NEEDLE_LENGTH - 1));
    make("needle", NEEDLE, NEEDLE_LENGTH, 0644);
    make_link("to-needle", "needle");
    CHECK(files_contains(at("to-needle"), NEEDLE));
    static char long_file[3 * FILES_SIZE];   // longer than any file read whole
    memset(long_file, 'z', sizeof long_file);
    memcpy(&long_file[sizeof long_file - NEEDLE_LENGTH], NEEDLE, NEEDLE_LENGTH);
    make("long", long_file, sizeof long_file, 0644);
    CHECK(files_contains(at("long"), NEEDLE));
    CHECK(!files_contains(at("missing"), NEEDLE));
    CHECK(!files_contains(at("folder"), NEEDLE));
    CHECK(!files_contains(at("fifo"), NEEDLE));
    CHECK(!files_contains(at("empty"), NEEDLE));
    CHECK(!files_contains(at("needle"), ""));
    static char ys[FILES_CHUNK + 2];   // "just-fits" is all y's
    memset(ys, 'y', FILES_CHUNK + 1);
    CHECK(!files_contains(at("just-fits"), ys));
    ys[FILES_CHUNK] = '\0';
    CHECK(files_contains(at("just-fits"), ys));   // FILES_CHUNK bytes may be looked for

    // Writing whole, with the permissions given, whatever the umask
    const struct files_attributes mine = { .mode = 0644, .owner = getuid(), .group = getgid() };
    CHECK(files_write(at("new"), "hello\n", 6, &mine) == 0);
    CHECK(HOLDS("new", "hello\n", 0644));
    MAKE("old", "the old text");
    struct files_attributes private = mine;
    private.mode = 0600;
    CHECK(files_write(at("old"), "new", 3, &private) == 0 && HOLDS("old", "new", 0600));
    CHECK(files_write(at("nul"), "a\0b", 3, &mine) == 0 && HOLDS("nul", "a\0b", 0644));
    CHECK(files_write(at("nothing"), "", 0, &mine) == 0 && HOLDS("nothing", "", 0644));

    // A link in the way is replaced, never followed.
    MAKE("target", "the target");
    make_link("to-target", "target");
    CHECK(files_write(at("to-target"), "replaced", 8, &mine) == 0);
    CHECK(HOLDS("to-target", "replaced", 0644) && HOLDS("target", "the target", 0644));
    make_link("to-nowhere", "nowhere-yet");
    CHECK(files_write(at("to-nowhere"), "replaced", 8, &mine) == 0);
    CHECK(HOLDS("to-nowhere", "replaced", 0644) && !files_is_file(at("nowhere-yet")));

    // Times kept, as for a backup
    struct files_attributes dated = mine;
    dated.keep_times = true;
    dated.times[0] = times[0];
    dated.times[1] = times[1];
    struct stat st;
    CHECK(files_write(at("dated"), "x", 1, &dated) == 0 && stat(at("dated"), &st) == 0
          && st.st_atim.tv_sec == 1000000000 && st.st_atim.tv_nsec == 500
          && st.st_mtim.tv_sec == 1200000000 && st.st_mtim.tv_nsec == 250);

    // A failure leaves nothing behind, and what was there as it was.
    CHECK(files_write(at("folder"), "x", 1, &mine) == EISDIR && !files_is_file(at("folder")));
    CHECK(files_write(at("no-such-folder/file"), "x", 1, &mine) == ENOENT);
    if (geteuid() != 0) {
        const struct files_attributes roots = { .mode = 0644 };   // root's: not the user's to give
        CHECK(files_write(at("root-owned"), "x", 1, &roots) == EPERM);
        CHECK(!files_is_file(at("root-owned")));
        CHECK(files_write(at("old"), "x", 1, &roots) == EPERM && HOLDS("old", "new", 0600));
    }
    // A path that fits, but not with ".egpuctl-XXXXXX" after it
    static char long_name[SYSFS_PATH_SIZE];
    memset(long_name, 'n', SYSFS_PATH_SIZE - sizeof folder - 10);
    CHECK(files_write(at(long_name), "x", 1, &mine) == ENAMETOOLONG);
    CHECK(files_write("no-slash", "x", 1, &mine) == EINVAL);
    CHECK(leftovers() == 0);

    // Removing: a link is removed itself.
    CHECK(files_remove(at("to-needle")) == 0 && !files_is_file(at("to-needle")));
    CHECK(files_is_file(at("needle")));
    CHECK(files_remove(at("new")) == 0 && !files_is_file(at("new")));
    CHECK(files_remove(at("missing")) == ENOENT);
    CHECK(files_remove(at("folder")) == EISDIR);

    clean_up();
    return check_summary();
}
