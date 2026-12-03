// files.h - the files system --prepare and --restore change in /etc and /boot: read whole,
// searched, written whole and removed (S6).
//
// Every file read here can be written only by root, and is read for what it holds, as v4 read
// it: a link at the end of a path is followed, as v4's [[ -f ]], grep and sed follow one, and
// only a regular file counts.
//
// A file is written whole: a temporary file next to it (NAME.egpuctl-XXXXXX), its data synced,
// then renamed over the old one, and the folder synced. A reader sees the old file or the new
// one, never a part of it, and a crash leaves the old one, at worst with the temporary file
// beside it. Its owner, group and permissions are always set, never left to the umask, and a
// link in the way is replaced, never followed.

#ifndef EGPUCTL_FILES_H
#define EGPUCTL_FILES_H

#include <stddef.h>
#include <sys/types.h>
#include <time.h>

// The longest file read whole: room for any /etc/default/grub (2.5 KB on this laptop) and any
// block file someone would write
constexpr size_t FILES_SIZE = 65536;

// How much files_contains() reads at a time. The text it looks for is at most this long.
constexpr size_t FILES_CHUNK = 4096;

// A file's owner, group and permissions, which a file written whole gets, and its times, which
// a backup keeps, as cp -a does
struct files_attributes {
    mode_t mode;                // the permission bits, such as 0644
    uid_t owner;
    gid_t group;
    bool keep_times;            // false: the file gets the time it is written
    struct timespec times[2];   // with keep_times: its access and modification times
};

// A file egpuctl creates: root's, and readable by all
constexpr struct files_attributes FILES_NEW = { .mode = 0644 };

// A file read whole
struct files_data {
    char data[FILES_SIZE];               // its bytes, any of them: it isn't a C string
    size_t length;
    struct files_attributes attributes;  // its own, times included (keep_times is set)
    int error;                           // after FILES_FAILED: why, an error number
};

enum files_status {
    FILES_OK,
    FILES_MISSING,    // not there, or not a regular file: v4's [[ -f ]] is false
    FILES_TOO_LONG,   // longer than FILES_SIZE
    FILES_FAILED,     // there, but it couldn't be read
};

// v4's [[ -f PATH ]]: a regular file is there, maybe behind a link
[[nodiscard]] bool files_is_file(const char *path);

// Reads the file at PATH whole into FILE. FILE's length is 0 after any failure.
[[nodiscard]] enum files_status files_read(const char *path, struct files_data *file);

// v4's grep -qF -- TEXT PATH: whether the file at PATH holds TEXT anywhere, however long the
// file is. TEXT is at most FILES_CHUNK bytes. False if it isn't there, or the file can't be
// read.
[[nodiscard]] bool files_contains(const char *path, const char *text);

// Writes LENGTH bytes of DATA as the file at PATH, whole, with ATTRIBUTES. 0, or an error
// number: the old file is then as it was and the temporary file is gone, unless only the
// folder's sync failed, when the new file is in place already.
[[nodiscard]] int files_write(const char *path, const char *data, size_t length,
                              const struct files_attributes *attributes);

// Removes the file at PATH. A link there is removed itself, never followed. 0, or an error
// number.
[[nodiscard]] int files_remove(const char *path);

#endif
