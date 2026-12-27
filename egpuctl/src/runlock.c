/**
 * @file runlock.c
 * @brief Implementation of runlock.h: /run/egpuctl made safe, and the lock taken in it.
 *
 * @details Implements runlock.h. The folder is made if it isn't there and then, whoever made it,
 * given to root with permissions egpuctl sets itself; the lock file is opened so that nothing in
 * its place can hang egpuctl or be followed, and locked without waiting. This care is needed
 * because egpuctl runs as root in a folder it may not have made in this boot. It runs in every
 * command that changes the system.
 *
 * @see runlock.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "runlock.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include "output.h"
#include "texts.h"

/** @brief Permissions of /run/egpuctl: readable by all, so the tray can read the records. */
static constexpr mode_t FOLDER_MODE = 0755;

/** @brief Permissions of the lock file: for root alone. */
static constexpr mode_t LOCK_MODE = 0600;

/**
 * @brief Stops egpuctl, as the run lock can't be taken.
 *
 * @details Warns first with the reason, in the C library's words, as for any file egpuctl can't
 * write, then stops with "Could not take the run lock". It is needed so that every way taking the
 * lock fails ends the same, but for a lock another egpuctl holds, which is busy. It is used for
 * each call in this file that fails, and where the lock file isn't a regular file.
 *
 * @param[in] path   The folder or file that failed.
 * @param[in] error  The errno of the failure.
 */
[[noreturn]] static void fail(const char *path, int error)
{
    output_warn(TXT_FILES_ERROR, path, strerror(error));
    output_fail(RESULT_FILE_WRITE_FAILED, TXT_RUNLOCK_FAILED, RUNLOCK_FILE);
}

/**
 * @brief Makes /run/egpuctl if it isn't there, and makes sure it is a folder of root's.
 *
 * @details Whoever made it, it ends up a folder of root's that only root can write, and never a
 * link (S6). mkdir() leaves its permissions to the umask, so they are set afterwards, on the
 * folder that was opened. It is needed because the lock and both records live in it. It is used
 * first thing in runlock_take().
 *
 * @warning Stops egpuctl if the folder can't be made, opened or set.
 */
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
    const int fd = open(RUNLOCK_FILE, O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY | O_CLOEXEC, LOCK_MODE);
    if (fd < 0) {
        fail(RUNLOCK_FILE, errno);
    }
    struct stat st;
    if (fstat(fd, &st) != 0) {
        fail(RUNLOCK_FILE, errno);
    }
    if (!S_ISREG(st.st_mode)) {
        fail(RUNLOCK_FILE, EINVAL);
    }
    // LOCK_NB: never wait for the other egpuctl. The lock goes with the file's descriptor, which
    // nothing closes, so it stays open until egpuctl exits, and which no program egpuctl starts
    // inherits (O_CLOEXEC, and program.c closes it there): the lock ends when egpuctl does.
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        if (errno == EWOULDBLOCK) {
            output_fail(RESULT_BUSY, TXT_RUNLOCK_BUSY);
        }
        fail(RUNLOCK_FILE, errno);
    }
    // The permissions egpuctl gives it, whatever the umask or an older file had.
    if (fchmod(fd, LOCK_MODE) != 0) {
        fail(RUNLOCK_FILE, errno);
    }
}
