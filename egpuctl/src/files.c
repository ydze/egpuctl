/**
 * @file files.c
 * @brief Implementation of files.h: files read whole or in chunks, written whole and removed.
 *
 * @details Implements files.h. A file is read only once it is open and known to be a regular file,
 * and opening it can't hang on a FIFO in its place. A file is written through a temporary file that
 * mkostemp() makes, filled, given its attributes and synced, then renamed over the old one, and the
 * folder synced after it. Every read and write goes on after EINTR, so a signal never cuts a file
 * short. This is needed because egpuctl writes files in /etc and /run as root. It runs in system
 * --prepare and --restore, in the block's check, and when a record is written.
 *
 * @see files.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "files.h"

#include <errno.h>
#include <fcntl.h>
// For rename().
#include <stdio.h>
// For mkostemp().
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

// For sysfs_path().
#include "sysfs.h"

/** @brief The permission bits of a mode, the set-user-ID, set-group-ID and sticky bits included. */
static constexpr mode_t PERMISSIONS = 07777;

bool files_is_file(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
}

/**
 * @brief Opens the regular file at @p path to read it, following a link at its end.
 *
 * @details Opens it with O_NONBLOCK, so a FIFO in the way can't make open() hang, then turns away
 * anything but a regular file. It is needed so that only a regular file is ever read. It is used
 * before a file is read whole or searched.
 *
 * @param[in]  path  The file.
 * @param[out] st    Receives what fstat() says of it.
 *
 * @return A file descriptor, or -1 with errno set; EINVAL for anything but a regular file.
 */
[[nodiscard]] static int open_regular(const char *path, struct stat *st)
{
    const int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY);
    if (fd < 0) {
        return -1;
    }
    int error = 0;
    if (fstat(fd, st) != 0) {
        error = errno;
    } else if (!S_ISREG(st->st_mode)) {
        error = EINVAL;
    }
    if (error != 0) {
        (void)close(fd);
        errno = error;
        return -1;
    }
    return fd;
}

/**
 * @brief Reads all of @p fd into @p file.
 *
 * @details Asking for one byte more than fits tells a file that just fits from a longer one. It
 * is needed so that a file too long is an error, never read in part (C2). It is used by
 * files_read().
 *
 * @param[in]  fd    The file, open to read.
 * @param[out] file  Receives its bytes and their length; after FILES_FAILED, the error.
 *
 * @retval FILES_OK        All of it is in @p file.
 * @retval FILES_TOO_LONG  It is longer than FILES_SIZE.
 * @retval FILES_FAILED    A read failed.
 */
[[nodiscard]] static enum files_status read_all(int fd, struct files_data *file)
{
    size_t used = 0;
    for (;;) {
        char extra;
        const bool full = used == sizeof file->data;
        const ssize_t n = read(fd, full ? &extra : &file->data[used], full ? 1 : sizeof file->data - used);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            file->error = errno;
            return FILES_FAILED;
        }
        if (n == 0) {
            file->length = used;
            return FILES_OK;
        }
        if (full) {
            return FILES_TOO_LONG;
        }
        used += (size_t)n;
    }
}

enum files_status files_read(const char *path, struct files_data *file)
{
    file->length = 0;
    file->error = 0;
    if (!files_is_file(path)) {
        return FILES_MISSING;
    }
    struct stat st;
    const int fd = open_regular(path, &st);
    if (fd < 0) {
        file->error = errno;
        return FILES_FAILED;
    }
    const enum files_status status = read_all(fd, file);
    // Nothing to lose: the file was only read.
    (void)close(fd);
    file->attributes = (struct files_attributes){
        .mode = st.st_mode & PERMISSIONS,
        .owner = st.st_uid,
        .group = st.st_gid,
        .keep_times = true,
        .times = { st.st_atim, st.st_mtim },
    };
    if (status != FILES_OK) {
        file->length = 0;
    }
    return status;
}

bool files_contains(const char *path, const char *text)
{
    const size_t length = strlen(text);
    if (length == 0 || length > FILES_CHUNK || !files_is_file(path)) {
        return false;
    }
    struct stat st;
    const int fd = open_regular(path, &st);
    if (fd < 0) {
        return false;
    }

    // A chunk at a time, after what is kept of the one before: its last LENGTH - 1 bytes, where
    // TEXT could start and go on into this one.
    char buffer[2 * FILES_CHUNK];
    size_t kept = 0;
    bool found = false;
    for (;;) {
        const ssize_t n = read(fd, &buffer[kept], FILES_CHUNK);
        if (n < 0 && errno == EINTR) {
            continue;
        }
        // The end, or a read that failed: as for grep, TEXT isn't found then.
        if (n <= 0) {
            break;
        }
        const size_t have = kept + (size_t)n;
        if (memmem(buffer, have, text, length) != nullptr) {
            found = true;
            break;
        }
        kept = have < length - 1 ? have : length - 1;
        memmove(buffer, &buffer[have - kept], kept);
    }
    (void)close(fd);
    return found;
}

/**
 * @brief Writes all of @p data to @p fd.
 *
 * @details Goes on after a write that wrote part of it, or that a signal cut. It is needed because
 * write() may write less than asked. It is used to fill the temporary file.
 *
 * @param[in] fd      The file, open to write.
 * @param[in] data    The bytes.
 * @param[in] length  How many there are.
 *
 * @return 0, or an error number; EIO for a write that wrote nothing, as retrying might never end.
 */
[[nodiscard]] static int write_all(int fd, const char *data, size_t length)
{
    size_t done = 0;
    while (done < length) {
        const ssize_t n = write(fd, &data[done], length - done);
        if (n < 0 && errno == EINTR) {
            continue;
        }
        if (n <= 0) {
            return n < 0 ? errno : EIO;
        }
        done += (size_t)n;
    }
    return 0;
}

/**
 * @brief Gives the temporary file at @p fd its data, owner, group, permissions and times, then
 * syncs it.
 *
 * @details The permissions are set after fchown(), which can clear the set-user-ID and
 * set-group-ID bits. It is needed so that the file is complete and on the disk before it is
 * renamed over the old one. It is used by files_write().
 *
 * @param[in] fd          The temporary file.
 * @param[in] data        Its bytes.
 * @param[in] length      How many there are.
 * @param[in] attributes  Its owner, group and permissions, and its times when keep_times is set.
 *
 * @return 0, or an error number.
 */
[[nodiscard]] static int fill(int fd, const char *data, size_t length, const struct files_attributes *attributes)
{
    int error = write_all(fd, data, length);
    if (error == 0 && fchown(fd, attributes->owner, attributes->group) != 0) {
        error = errno;
    }
    if (error == 0 && fchmod(fd, attributes->mode) != 0) {
        error = errno;
    }
    if (error == 0 && attributes->keep_times && futimens(fd, attributes->times) != 0) {
        error = errno;
    }
    if (error == 0 && fsync(fd) != 0) {
        error = errno;
    }
    return error;
}

/**
 * @brief Syncs the folder at @p path, so a rename in it is on the disk too.
 *
 * @details It is needed because a rename is on the disk only once its folder is. It is used last
 * in files_write().
 *
 * @param[in] path  The folder.
 *
 * @return 0, or an error number.
 */
[[nodiscard]] static int sync_folder(const char *path)
{
    const int fd = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) {
        return errno;
    }
    const int error = fsync(fd) == 0 ? 0 : errno;
    (void)close(fd);
    return error;
}

int files_write(const char *path, const char *data, size_t length, const struct files_attributes *attributes)
{
    // The folder the file is in, and the temporary file's name there.
    const char *slash = strrchr(path, '/');
    // egpuctl's paths are absolute.
    if (slash == nullptr) {
        return EINVAL;
    }
    char folder[SYSFS_PATH_SIZE];
    char temporary[SYSFS_PATH_SIZE];
    if (!sysfs_path(folder, "%.*s", (int)(slash == path ? 1 : slash - path), path) || !sysfs_path(temporary, "%s.egpuctl-XXXXXX", path)) {
        return ENAMETOOLONG;
    }

    // mkostemp() makes a file of its own, with a name nobody else has, and never follows a link.
    const int fd = mkostemp(temporary, O_CLOEXEC);
    if (fd < 0) {
        return errno;
    }
    int error = fill(fd, data, length, attributes);
    if (close(fd) != 0 && error == 0) {
        error = errno;
    }
    // rename() replaces a file that has the name, or a link itself, which it never follows.
    if (error == 0 && rename(temporary, path) != 0) {
        error = errno;
    }
    if (error != 0) {
        (void)unlink(temporary);
        return error;
    }
    return sync_folder(folder);
}

int files_remove(const char *path)
{
    return unlink(path) == 0 ? 0 : errno;
}
