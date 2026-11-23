// sysfs.c - small files from /sys and /proc. See sysfs.h.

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

// Reads all of FD into TEXT and leaves room for the NUL. Asking for one byte more than fits
// tells a file that just fits from a longer one.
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

// sysfs_read() and sysfs_read_followed(): FOLLOW_LINK, whether a link at the end of PATH is
// followed
[[nodiscard]] static enum sysfs_status read_file(const char *path, char *text, size_t size,
                                                 bool follow_link)
{
    if (size == 0) {
        return SYSFS_TOO_LONG;
    }
    text[0] = '\0';

    // O_NONBLOCK, so a FIFO in the way can't make open() hang; fstat() then turns it away.
    const int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY
                                  | (follow_link ? 0 : O_NOFOLLOW));
    if (fd < 0) {
        return errno == ENOENT || errno == ENOTDIR ? SYSFS_MISSING : SYSFS_UNREADABLE;
    }
    struct stat st;
    size_t length = 0;
    enum sysfs_status status = SYSFS_UNREADABLE;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode)) {
        status = read_all(fd, text, size, &length);
    }
    (void)close(fd);   // nothing to lose: the file was only read

    if (status == SYSFS_OK && memchr(text, '\0', length) != nullptr) {
        status = SYSFS_MALFORMED;   // a NUL would hide the rest of the value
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
    // No O_CREAT: only a file that is there. O_TRUNC, as v4's echo opened it: sysfs ignores
    // it, and a regular file elsewhere, such as the tests' fakes, then holds TEXT alone.
    // O_NONBLOCK, so a FIFO in the way can't make open() hang; fstat() then turns it away.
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
        written = false;   // a file system may report a failed write only here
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
        return SYSFS_TOO_LONG;   // readlink() filled the buffer: the target may be cut
    }
    size_t end = (size_t)n;
    while (end > 0 && target[end - 1] == '/') {
        end--;   // a trailing slash isn't part of the name
    }
    size_t start = end;
    while (start > 0 && target[start - 1] != '/') {
        start--;
    }
    const size_t length = end - start;
    if (length == 0) {
        return SYSFS_MALFORMED;   // it points to "/"
    }
    if (length >= size) {
        return SYSFS_TOO_LONG;
    }
    (void)snprintf(name, size, "%.*s", (int)length, &target[start]);   // fits: checked above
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
            return false;   // the kernel writes lowercase digits only
        }
        if (digit > max || result > (max - digit) / 16u) {
            return false;   // result * 16 + digit would be above MAX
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
