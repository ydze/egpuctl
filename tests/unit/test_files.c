/**
 * @file test_files.c
 * @brief Unit test of files.c: a file read whole, a text looked for in a file of any length, a
 * file written whole (S6), and one removed.
 *
 * @details Makes files, links, a folder and a FIFO in a scratch folder in /tmp, and runs files.c on
 * them: files_is_file(); a file read whole, every byte, its owner, group, permissions and times, up
 * to FILES_SIZE, and one a byte longer refused; a text found wherever it is, across the chunks the
 * search reads too; files written whole with the permissions given whatever the umask, a link in
 * the way replaced and never followed, times kept; failures that leave nothing behind and what was
 * there as it was; and files removed, a link itself. The test runs as the user, so the files it
 * writes have the user as owner; in the check blocks, on the fake system, they are owned by root.
 * It is needed because prepare and restore write and remove files in /etc as root through this
 * code, and a file written in part, through a link or with the wrong owner or permissions could
 * stop the computer from booting or let another user change what root runs (S6). It runs as CTest's
 * test files.
 *
 * @see files.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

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

/** @brief The scratch folder; mkdtemp() fills in the X's. */
static char folder[] = "/tmp/egpuctl-files-test.XXXXXX";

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
 * @brief Makes the file @p name, or makes it again, with @p length bytes of @p data and the
 * permissions @p mode.
 *
 * @details Writes the file, then sets its permissions with chmod(), as the umask would take some of
 * those given to open(); aborts the test if any of it fails. It is needed for the files the test
 * reads and searches. It is used through MAKE(), and directly for data that isn't a string literal
 * or permissions other than 0644.
 *
 * @param[in] name    The name in the scratch folder.
 * @param[in] data    What the file holds.
 * @param[in] length  How many bytes of @p data.
 * @param[in] mode    Its permissions.
 */
static void make(const char *name, const char *data, size_t length, mode_t mode)
{
    const int fd = open(at(name), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, data, length) != (ssize_t)length || close(fd) != 0 || chmod(at(name), mode) != 0) {
        abort();
    }
}

/** @brief Makes the file @p name, 0644, holding the string literal @p text, without its NUL. */
#define MAKE(name, text) make((name), (text), sizeof (text) - 1, 0644)

/**
 * @brief Makes the symbolic link @p name, pointing to @p target.
 *
 * @details Aborts the test if it fails. It is needed for the links that files.c must follow when
 * it reads and replace when it writes. It is used for each link the test makes.
 *
 * @param[in] name    The link's name in the scratch folder.
 * @param[in] target  Where it points, as given.
 */
static void make_link(const char *name, const char *target)
{
    if (symlink(target, at(name)) != 0) {
        abort();
    }
}

/**
 * @brief Tells whether the file @p name holds exactly @p length bytes of @p data, with the
 * permissions @p mode.
 *
 * @details Looks at the file itself, not through a link, and reads it with files_read(). It is
 * needed to check what a write left. It is used through HOLDS() on files a write made or replaced,
 * and on those a write must leave as they were.
 *
 * @param[in] name    The name in the scratch folder.
 * @param[in] data    What the file must hold.
 * @param[in] length  How many bytes of @p data.
 * @param[in] mode    Its permissions.
 *
 * @retval true   It is a regular file that holds exactly that, with those permissions.
 * @retval false  Otherwise.
 */
static bool holds(const char *name, const char *data, size_t length, mode_t mode)
{
    static struct files_data file;
    struct stat st;
    return lstat(at(name), &st) == 0 && S_ISREG(st.st_mode) && (st.st_mode & 07777u) == mode && files_read(at(name), &file) == FILES_OK && file.length == length && memcmp(file.data, data, length) == 0;
}

/** @brief Tells whether the file @p name holds the string literal @p text, with @p mode. */
#define HOLDS(name, text, mode) holds((name), (text), sizeof (text) - 1, (mode))

/**
 * @brief Counts the temporary files files_write() left in the scratch folder.
 *
 * @details Counts the names with ".egpuctl-" in them, as files_write() names its temporary file
 * before it renames it. It is needed to show that a write that fails leaves nothing behind. It
 * is used once the failing writes are done.
 *
 * @return How many there are.
 */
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

/**
 * @brief Removes everything in the scratch folder, one folder deep, then the folder.
 *
 * @details Removes each entry as a file, or as an empty folder if that fails, then checks that
 * the scratch folder itself could be removed. It is needed so that the test leaves nothing in
 * /tmp. It is used at the test's end.
 */
static void clean_up(void)
{
    DIR *dir = opendir(folder);
    if (dir == nullptr) {
        abort();
    }
    for (const struct dirent *entry = readdir(dir); entry != nullptr; entry = readdir(dir)) {
        if (strcmp(entry->d_name, ".") != 0 && strcmp(entry->d_name, "..") != 0 && unlink(at(entry->d_name)) != 0) {
            (void)rmdir(at(entry->d_name));
        }
    }
    (void)closedir(dir);
    CHECK(rmdir(folder) == 0);
}

/** @brief The text the test looks for: the kernel parameters, as prepare looks for them. */
static constexpr char NEEDLE[] = "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0";

/** @brief The length of NEEDLE, without its NUL. */
static constexpr size_t NEEDLE_LENGTH = sizeof NEEDLE - 1;

/**
 * @brief Runs files_contains() on a file of @p size bytes of 'x', with NEEDLE's first @p length
 * bytes at @p offset.
 *
 * @details Makes the file "haystack" again each time. It is needed to put the text, whole or cut
 * short, at every place a chunk of the search could split it. It is used by the checks of
 * files_contains().
 *
 * @param[in] size    The file's size, at most four chunks.
 * @param[in] offset  Where NEEDLE starts in it.
 * @param[in] length  How many of NEEDLE's bytes are put there.
 *
 * @retval true   files_contains() found NEEDLE.
 * @retval false  It didn't.
 */
static bool contains_at(size_t size, size_t offset, size_t length)
{
    static char data[4 * FILES_CHUNK];
    memset(data, 'x', size);
    memcpy(&data[offset], NEEDLE, length);
    make("haystack", data, size, 0644);
    return files_contains(at("haystack"), NEEDLE);
}

/**
 * @brief Runs the test: files read, searched, written and removed.
 *
 * @details Makes the scratch folder, makes every check in turn, removes the folder and ends with
 * check_summary(). It is needed as the test's program. It runs as CTest's test files.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    if (mkdtemp(folder) == nullptr) {
        abort();
    }
    // It takes every permission from the group and the others, so permissions files.c left to the
    // umask would show below.
    (void)umask(0077);

    // files_is_file(): a regular file, behind a link too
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
    const struct timespec times[2] = {
        {
            .tv_sec = 1000000000,
            .tv_nsec = 500,
        },
        {
            .tv_sec = 1200000000,
            .tv_nsec = 250,
        },
    };
    if (utimensat(AT_FDCWD, at("bytes"), times, 0) != 0) {
        abort();
    }
    CHECK(files_read(at("bytes"), &data) == FILES_OK && data.length == 5 && memcmp(data.data, "a\0b\nc", 5) == 0);
    CHECK(data.attributes.mode == 0640 && data.attributes.owner == getuid() && data.attributes.group == getgid() && data.attributes.keep_times);
    CHECK(data.attributes.times[0].tv_sec == 1000000000 && data.attributes.times[0].tv_nsec == 500 && data.attributes.times[1].tv_sec == 1200000000 && data.attributes.times[1].tv_nsec == 250);
    CHECK(files_read(at("link"), &data) == FILES_OK && data.length == 1 && data.data[0] == 'x');
    MAKE("empty", "");
    CHECK(files_read(at("empty"), &data) == FILES_OK && data.length == 0);
    CHECK(files_read(at("missing"), &data) == FILES_MISSING && data.length == 0);
    CHECK(files_read(at("dangling"), &data) == FILES_MISSING);
    CHECK(files_read(at("folder"), &data) == FILES_MISSING);
    // A FIFO, which mustn't make the read hang.
    CHECK(files_read(at("fifo"), &data) == FILES_MISSING);

    static char big[FILES_SIZE + 1];
    memset(big, 'y', sizeof big);
    make("just-fits", big, FILES_SIZE, 0644);
    make("too-long", big, FILES_SIZE + 1, 0644);
    CHECK(files_read(at("just-fits"), &data) == FILES_OK && data.length == FILES_SIZE);
    CHECK(files_read(at("too-long"), &data) == FILES_TOO_LONG && data.length == 0);
    // Root reads a file whatever its permissions.
    if (geteuid() != 0) {
        make("locked", "secret", 6, 0000);
        CHECK(files_read(at("locked"), &data) == FILES_FAILED && data.error == EACCES && data.length == 0);
    }

    // Looking for a text: anywhere, also where it runs from one chunk into the next
    CHECK(files_contains(at("bytes"), "b\nc"));
    CHECK(!files_contains(at("bytes"), "bc"));
    for (size_t k = 0; k <= NEEDLE_LENGTH; k++) {
        for (size_t chunk = 1; chunk <= 2; chunk++) {
            const size_t offset = chunk * FILES_CHUNK - k;
            if (!check_that(contains_at(4 * FILES_CHUNK, offset, NEEDLE_LENGTH), __LINE__, "files_contains")) {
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
    // A file longer than any read whole, with the text at its end.
    static char long_file[3 * FILES_SIZE];
    memset(long_file, 'z', sizeof long_file);
    memcpy(&long_file[sizeof long_file - NEEDLE_LENGTH], NEEDLE, NEEDLE_LENGTH);
    make("long", long_file, sizeof long_file, 0644);
    CHECK(files_contains(at("long"), NEEDLE));
    CHECK(!files_contains(at("missing"), NEEDLE));
    CHECK(!files_contains(at("folder"), NEEDLE));
    CHECK(!files_contains(at("fifo"), NEEDLE));
    CHECK(!files_contains(at("empty"), NEEDLE));
    CHECK(!files_contains(at("needle"), ""));
    // "just-fits" is all y's: a text of FILES_CHUNK bytes may be looked for, and one longer isn't
    // found.
    static char ys[FILES_CHUNK + 2];
    memset(ys, 'y', FILES_CHUNK + 1);
    CHECK(!files_contains(at("just-fits"), ys));
    ys[FILES_CHUNK] = '\0';
    CHECK(files_contains(at("just-fits"), ys));

    // Writing whole, with the permissions given, whatever the umask
    const struct files_attributes mine = {
        .mode = 0644,
        .owner = getuid(),
        .group = getgid(),
    };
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
    CHECK(files_write(at("dated"), "x", 1, &dated) == 0 && stat(at("dated"), &st) == 0 && st.st_atim.tv_sec == 1000000000 && st.st_atim.tv_nsec == 500 && st.st_mtim.tv_sec == 1200000000 && st.st_mtim.tv_nsec == 250);

    // A failure leaves nothing behind, and what was there as it was.
    CHECK(files_write(at("folder"), "x", 1, &mine) == EISDIR && !files_is_file(at("folder")));
    CHECK(files_write(at("no-such-folder/file"), "x", 1, &mine) == ENOENT);
    if (geteuid() != 0) {
        // Owned by root and its group, which the user can't give a file.
        const struct files_attributes roots = {
            .mode = 0644,
        };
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
