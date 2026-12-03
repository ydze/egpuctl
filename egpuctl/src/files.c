// files.c - the files system --prepare and --restore change. See files.h.

#include "files.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>    // rename()
#include <stdlib.h>   // mkostemp()
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "sysfs.h"   // sysfs_path()

// The permission bits of a file's mode, the set-user-ID, set-group-ID and sticky bits included
static constexpr mode_t PERMISSIONS = 07777;

bool files_is_file(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
}

// Opens the regular file at PATH to read it, following a link at its end. A file descriptor, or
// -1 with errno set.
[[nodiscard]] static int open_regular(const char *path, struct stat *st)
{
    // O_NONBLOCK, so a FIFO in the way can't make open() hang; fstat() then turns it away.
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

// Reads all of FD into FILE. Asking for one byte more than fits tells a file that just fits from
// a longer one.
[[nodiscard]] static enum files_status read_all(int fd, struct files_data *file)
{
    size_t used = 0;
    for (;;) {
        char extra;
        const bool full = used == sizeof file->data;
        const ssize_t n = read(fd, full ? &extra : &file->data[used],
                               full ? 1 : sizeof file->data - used);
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
    (void)close(fd);   // nothing to lose: the file was only read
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
    // TEXT could start and go on into this one
    char buffer[2 * FILES_CHUNK];
    size_t kept = 0;
    bool found = false;
    for (;;) {
        const ssize_t n = read(fd, &buffer[kept], FILES_CHUNK);
        if (n < 0 && errno == EINTR) {
            continue;
        }
        if (n <= 0) {
            break;   // the end, or a read that failed: as for grep, TEXT isn't found then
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

// Writes all of DATA to FD. 0, or an error number.
[[nodiscard]] static int write_all(int fd, const char *data, size_t length)
{
    size_t done = 0;
    while (done < length) {
        const ssize_t n = write(fd, &data[done], length - done);
        if (n < 0 && errno == EINTR) {
            continue;
        }
        if (n <= 0) {
            return n < 0 ? errno : EIO;   // a write that writes nothing would never end
        }
        done += (size_t)n;
    }
    return 0;
}

// Gives the temporary file at FD its data, owner, group, permissions and times, then syncs it.
// 0, or an error number.
[[nodiscard]] static int fill(int fd, const char *data, size_t length,
                              const struct files_attributes *attributes)
{
    int error = write_all(fd, data, length);
    if (error == 0 && fchown(fd, attributes->owner, attributes->group) != 0) {
        error = errno;
    }
    // After fchown(), which can clear the set-user-ID and set-group-ID bits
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

// Syncs the folder at PATH, so a rename in it is on the disk too. 0, or an error number.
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

int files_write(const char *path, const char *data, size_t length,
                const struct files_attributes *attributes)
{
    // The folder the file is in, and the temporary file's name there
    const char *slash = strrchr(path, '/');
    if (slash == nullptr) {
        return EINVAL;   // egpuctl's paths are absolute
    }
    char folder[SYSFS_PATH_SIZE];
    char temporary[SYSFS_PATH_SIZE];
    if (!sysfs_path(folder, "%.*s", (int)(slash == path ? 1 : slash - path), path)
        || !sysfs_path(temporary, "%s.egpuctl-XXXXXX", path)) {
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
    // rename() replaces whatever has the name, a link too, and never follows one.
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
