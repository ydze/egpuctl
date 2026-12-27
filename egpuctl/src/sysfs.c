/**
 * @file sysfs.c
 * @brief Implementation of sysfs.h: small files read and written with plain system calls.
 *
 * @details Implements sysfs.h with open(), fstat(), read() and write(), readlink(), stat() and
 * lstat(). A file is opened with O_NOFOLLOW unless a link at the end of its path is to be followed,
 * O_NONBLOCK so that a FIFO can't make open() hang, and O_CLOEXEC so that no program egpuctl starts
 * inherits it. Keeping every check in this one file, the file's type, the buffer's size, a NUL
 * inside a value and a link at the end of a path, is needed so that a review finds them all and no
 * caller can skip one. It runs whenever egpuctl reads or writes one of these files, or checks what
 * is at a path.
 *
 * @see sysfs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "sysfs.h"

#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

bool sysfs_path(char path[static SYSFS_PATH_SIZE], const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    const int length = vsnprintf(path, SYSFS_PATH_SIZE, format, ap);
    va_end(ap);
    if (length < 0 || (size_t)length >= SYSFS_PATH_SIZE) {
        path[0] = '\0';
        return false;
    }
    return true;
}

/**
 * @brief Reads everything from @p fd into @p text, and tells a file that just fits from a
 * longer one.
 *
 * @details Reads until the end of the file, keeping the last byte of @p text free for the
 * caller's NUL. Once the rest is full, it reads one more byte aside: none means the file just
 * fit, one means it is too long. That extra read is needed because a value must be read whole
 * or not at all (C2), and until then a file that fills the buffer exactly looks the same as a
 * longer one. It is used once a file is open and known to be a regular file.
 *
 * @param[in]  fd      Open file, read from its current offset to its end.
 * @param[out] text    Receives the bytes read, not NUL-terminated.
 * @param[in]  size    Size of @p text in bytes.
 * @param[out] length  Number of bytes read; set only on success.
 *
 * @retval SYSFS_OK          Read to the end; @p length holds the count.
 * @retval SYSFS_TOO_LONG    The file holds more than @p size - 1 bytes.
 * @retval SYSFS_UNREADABLE  read() failed, other than by an interrupting signal (EINTR).
 *
 * @pre @p size is at least 1.
 */
[[nodiscard]] static enum sysfs_status read_all(int fd, char *text, size_t size, size_t *length)
{
    size_t used = 0;
    for (;;) {
        char extra;
        const bool full = used == size - 1;
        const ssize_t n = read(fd, full ? &extra : &text[used], full ? 1 : size - 1 - used);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return SYSFS_UNREADABLE;
        }
        if (n == 0) {
            *length = used;
            return SYSFS_OK;
        }
        if (full) {
            return SYSFS_TOO_LONG;
        }
        used += (size_t)n;
    }
}

/**
 * @brief Reads the small file at @p path into @p text, following a link at its end or not.
 *
 * @details Opens the file without blocking, checks that it is a regular file, reads it whole with
 * read_all(), refuses a NUL byte inside the value and removes one trailing line break. It is
 * needed so that sysfs_read() and sysfs_read_followed() share every check and differ only in
 * @p follow_link. It runs for every read of a small file, whether a link is followed or not.
 *
 * @param[in]  path         Absolute path of the file.
 * @param[out] text         Receives the value, NUL-terminated; empty after any failure.
 * @param[in]  size         Size of @p text in bytes, the NUL included.
 * @param[in]  follow_link  Whether a link at the end of @p path is followed.
 *
 * @return The results sysfs_read() documents.
 */
[[nodiscard]] static enum sysfs_status read_file(const char *path, char *text, size_t size, bool follow_link)
{
    if (size == 0) {
        return SYSFS_TOO_LONG;
    }
    text[0] = '\0';

    // O_NONBLOCK, so a FIFO in the way can't make open() hang; fstat() then turns it away.
    const int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY | (follow_link ? 0 : O_NOFOLLOW));
    if (fd < 0) {
        return errno == ENOENT || errno == ENOTDIR ? SYSFS_MISSING : SYSFS_UNREADABLE;
    }
    struct stat st;
    size_t length = 0;
    enum sysfs_status status = SYSFS_UNREADABLE;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode)) {
        status = read_all(fd, text, size, &length);
    }
    // Nothing to lose if close() fails: the file was only read.
    (void)close(fd);

    if (status == SYSFS_OK && memchr(text, '\0', length) != nullptr) {
        // A NUL would hide the rest of the value.
        status = SYSFS_MALFORMED;
    }
    if (status != SYSFS_OK) {
        text[0] = '\0';
        return status;
    }
    text[length] = '\0';
    if (length > 0 && text[length - 1] == '\n') {
        text[length - 1] = '\0';
    }
    return SYSFS_OK;
}

enum sysfs_status sysfs_read(const char *path, char *text, size_t size)
{
    return read_file(path, text, size, false);
}

enum sysfs_status sysfs_read_followed(const char *path, char *text, size_t size)
{
    return read_file(path, text, size, true);
}

bool sysfs_write(const char *path, const char *text)
{
    // No O_CREAT: only a file that is there. O_TRUNC, as a shell's > opens it: sysfs ignores it,
    // and a regular file elsewhere, such as the tests' fakes, then holds the value alone.
    // O_NONBLOCK, so a FIFO in the way can't make open() hang: open() fails on one that nothing
    // reads, and fstat() turns any other away.
    const int fd = open(path, O_WRONLY | O_TRUNC | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY);
    if (fd < 0) {
        return false;
    }
    struct stat st;
    bool written = fstat(fd, &st) == 0 && S_ISREG(st.st_mode);
    const size_t length = strlen(text);
    size_t done = 0;
    while (written && done < length) {
        // sysfs takes the whole value in one write() and reports there what the kernel did
        // with it, such as EINVAL for a value it doesn't take.
        const ssize_t n = write(fd, &text[done], length - done);
        if (n > 0) {
            done += (size_t)n;
        } else if (n == 0 || errno != EINTR) {
            written = false;
        }
    }
    if (close(fd) != 0) {
        // A file system may report a failed write only here.
        written = false;
    }
    return written;
}

enum sysfs_status sysfs_read_hex(const char *path, unsigned max, unsigned *value)
{
    char text[32];
    const enum sysfs_status status = sysfs_read(path, text, sizeof text);
    if (status != SYSFS_OK) {
        return status;
    }
    return sysfs_parse_hex(text, max, value) ? SYSFS_OK : SYSFS_MALFORMED;
}

enum sysfs_status sysfs_read_yes_no(const char *path, bool *value)
{
    char text[8];
    const enum sysfs_status status = sysfs_read(path, text, sizeof text);
    if (status != SYSFS_OK) {
        return status;
    }
    return sysfs_parse_yes_no(text, value) ? SYSFS_OK : SYSFS_MALFORMED;
}

enum sysfs_kind sysfs_kind(const char *path, bool follow_link)
{
    struct stat st;
    if ((follow_link ? stat(path, &st) : lstat(path, &st)) != 0) {
        return errno == ENOENT || errno == ENOTDIR ? SYSFS_ABSENT : SYSFS_OTHER;
    }
    if (S_ISREG(st.st_mode)) {
        return SYSFS_FILE;
    }
    if (S_ISDIR(st.st_mode)) {
        return SYSFS_DIRECTORY;
    }
    if (S_ISLNK(st.st_mode)) {
        return SYSFS_LINK;
    }
    return SYSFS_OTHER;
}

enum sysfs_status sysfs_link_name(const char *path, char *name, size_t size)
{
    if (size == 0) {
        return SYSFS_TOO_LONG;
    }
    name[0] = '\0';
    char target[SYSFS_PATH_SIZE];
    const ssize_t n = readlink(path, target, sizeof target);
    if (n < 0) {
        return errno == ENOENT || errno == ENOTDIR ? SYSFS_MISSING : SYSFS_UNREADABLE;
    }
    if ((size_t)n >= sizeof target) {
        // readlink() filled the buffer, so the target may be cut.
        return SYSFS_TOO_LONG;
    }
    size_t end = (size_t)n;
    // A trailing slash isn't part of the name.
    while (end > 0 && target[end - 1] == '/') {
        end--;
    }
    size_t start = end;
    while (start > 0 && target[start - 1] != '/') {
        start--;
    }
    const size_t length = end - start;
    if (length == 0) {
        // The link points to "/".
        return SYSFS_MALFORMED;
    }
    if (length >= size) {
        return SYSFS_TOO_LONG;
    }
    // It fits: length < size was checked above.
    (void)snprintf(name, size, "%.*s", (int)length, &target[start]);
    return SYSFS_OK;
}

bool sysfs_parse_hex(const char *text, unsigned max, unsigned *value)
{
    if (text[0] != '0' || text[1] != 'x' || text[2] == '\0') {
        return false;
    }
    unsigned result = 0;
    for (const char *p = &text[2]; *p != '\0'; p++) {
        unsigned digit;
        if (*p >= '0' && *p <= '9') {
            digit = (unsigned)(*p - '0');
        } else if (*p >= 'a' && *p <= 'f') {
            digit = (unsigned)(*p - 'a') + 10u;
        } else {
            // The kernel writes lowercase digits only.
            return false;
        }
        // Whether result * 16 + digit would be above max, without computing it, which could
        // overflow.
        if (digit > max || result > (max - digit) / 16u) {
            return false;
        }
        result = result * 16u + digit;
    }
    *value = result;
    return true;
}

bool sysfs_parse_yes_no(const char *text, bool *value)
{
    if (strcmp(text, "Y") == 0) {
        *value = true;
        return true;
    }
    if (strcmp(text, "N") == 0) {
        *value = false;
        return true;
    }
    return false;
}

bool sysfs_lockdown_blocks_writes(const char *text)
{
    return strstr(text, "[integrity]") != nullptr || strstr(text, "[confidentiality]") != nullptr;
}
