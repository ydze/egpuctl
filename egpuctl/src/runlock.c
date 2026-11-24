// runlock.c - the run lock (H7). See runlock.h.

#include "runlock.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include "output.h"
#include "texts.h"

// The folder is root's and readable by all; the lock is for root alone.
static constexpr mode_t FOLDER_MODE = 0755;
static constexpr mode_t LOCK_MODE = 0600;

// The lock, open until egpuctl exits
static int lock_fd = -1;

// Stops egpuctl, as the run lock can't be taken: first the reason, in the C library's words, as
// for any file egpuctl can't write
[[noreturn]] static void fail(const char *path, int error)
{
    output_warn(TXT_FILES_ERROR, path, strerror(error));
    output_fail(RESULT_FILE_WRITE_FAILED, TXT_RUNLOCK_FAILED, RUNLOCK_FILE);
}

// /run/egpuctl, made if it isn't there. Whoever made it, it ends up a folder of root's that only
// root can write, and never a link (S6). mkdir() leaves its permissions to the umask, so they
// are set afterwards.
static void make_folder(void)
{
    if (mkdir(RUNLOCK_FOLDER, FOLDER_MODE) != 0 && errno != EEXIST) {
        fail(RUNLOCK_FOLDER, errno);
    }
    // O_NOFOLLOW: a link in its place isn't followed, it fails.
    const int fd = open(RUNLOCK_FOLDER, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) {
        fail(RUNLOCK_FOLDER, errno);
    }
    int error = 0;
    if (fchown(fd, 0, 0) != 0 || fchmod(fd, FOLDER_MODE) != 0) {
        error = errno;
    }
    (void)close(fd);
    if (error != 0) {
        fail(RUNLOCK_FOLDER, error);
    }
}

void runlock_take(void)
{
    make_folder();
    // O_NOFOLLOW: a link in its place fails (S6). O_NONBLOCK and O_NOCTTY: whatever is there,
    // opening it can't hang or take a terminal; fstat() then turns away all but a regular file.
    const int fd = open(RUNLOCK_FILE,
                        O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY | O_CLOEXEC,
                        LOCK_MODE);
    if (fd < 0) {
        fail(RUNLOCK_FILE, errno);
    }
    lock_fd = fd;
    struct stat st;
    if (fstat(fd, &st) != 0) {
        fail(RUNLOCK_FILE, errno);
    }
    if (!S_ISREG(st.st_mode)) {
        fail(RUNLOCK_FILE, EINVAL);
    }
    // LOCK_NB: never wait for the other egpuctl. The lock goes with the file's descriptor, which
    // no program egpuctl starts inherits (O_CLOEXEC, and program.c closes it there), so it ends
    // when egpuctl does.
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        if (errno == EWOULDBLOCK) {
            output_fail(RESULT_BUSY, TXT_RUNLOCK_BUSY);
        }
        fail(RUNLOCK_FILE, errno);
    }
    // The permissions egpuctl gives it, whatever the umask or an older file had
    if (fchmod(fd, LOCK_MODE) != 0) {
        fail(RUNLOCK_FILE, errno);
    }
}
