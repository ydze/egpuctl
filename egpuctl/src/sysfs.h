// sysfs.h - small files from /sys and /proc, read safely, and the values in them; and a value
// written to a sysfs attribute, such as power/control.
//
// A value is read whole into a fixed buffer (C2): a file that doesn't fit is an error, never
// a cut value. Only regular files are read, a symbolic link at the end of a path is followed
// only by sysfs_read_followed(), and the kernel's trailing line break is removed. The parsers
// accept exactly what the kernel writes.

#ifndef EGPUCTL_SYSFS_H
#define EGPUCTL_SYSFS_H

#include <limits.h>
#include <stddef.h>

// A path with its NUL: any path Linux can open fits.
constexpr size_t SYSFS_PATH_SIZE = PATH_MAX;

enum sysfs_status {
    SYSFS_OK,
    SYSFS_MISSING,      // not there
    SYSFS_UNREADABLE,   // there, but not a readable regular file (sysfs_link_name: not a link)
    SYSFS_TOO_LONG,     // it doesn't fit the buffer
    SYSFS_MALFORMED,    // not in the form the kernel writes
};

enum sysfs_kind {
    SYSFS_ABSENT,
    SYSFS_FILE,
    SYSFS_DIRECTORY,
    SYSFS_LINK,
    SYSFS_OTHER,        // anything else, or it couldn't be checked
};

// Builds a path in PATH. False if it doesn't fit (C2); PATH is then empty.
[[nodiscard, gnu::format(printf, 2, 3)]]
bool sysfs_path(char path[static SYSFS_PATH_SIZE], const char *format, ...);

// Reads the file at PATH into TEXT, SIZE bytes with the NUL, without its trailing line break.
// TEXT is empty after any failure.
[[nodiscard]] enum sysfs_status sysfs_read(const char *path, char *text, size_t size);

// The same, but a link at the end of PATH is followed, as v4's [[ -f ]] and grep follow one:
// for a file only root can write that is read for what it holds, the block file in
// /etc/modprobe.d. What the link leads to must still be a regular file.
[[nodiscard]] enum sysfs_status sysfs_read_followed(const char *path, char *text, size_t size);

// Writes TEXT to the attribute at PATH, as v4's echo did, so TEXT ends with its line break:
// "on\n". Only to a regular file that is there already: never through a link at the end of
// PATH, never making a file. False if it couldn't be written whole, or the kernel refused it.
[[nodiscard]] bool sysfs_write(const char *path, const char *text);

// A hexadecimal value as the kernel writes it, such as a vendor ("0x10de") or a class
// ("0x030000"), up to MAX.
[[nodiscard]] enum sysfs_status sysfs_read_hex(const char *path, unsigned max, unsigned *value);

// A boolean module parameter, "Y" or "N", such as thunderbolt's clx.
[[nodiscard]] enum sysfs_status sysfs_read_yes_no(const char *path, bool *value);

// What PATH is. FOLLOW_LINK: a link at its end counts as what it points to.
[[nodiscard]] enum sysfs_kind sysfs_kind(const char *path, bool follow_link);

// The last part of where the link at PATH points, such as "nvidia" for the driver link of a
// device bound to the NVIDIA driver.
[[nodiscard]] enum sysfs_status sysfs_link_name(const char *path, char *name, size_t size);

// The parsers behind sysfs_read_hex() and sysfs_read_yes_no()
[[nodiscard]] bool sysfs_parse_hex(const char *text, unsigned max, unsigned *value);
[[nodiscard]] bool sysfs_parse_yes_no(const char *text, bool *value);

// Whether the text of /sys/kernel/security/lockdown says lockdown blocks PCI register
// writes. v4's test: "[integrity]" or "[confidentiality]" anywhere in it.
[[nodiscard]] bool sysfs_lockdown_blocks_writes(const char *text);

#endif
