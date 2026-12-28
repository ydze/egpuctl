/**
 * @file files.h
 * @brief Files read whole, searched, written whole and removed (S6): those of system --prepare and
 * --restore in /etc and /boot, and the records in /run, which are only written here.
 *
 * @details A file is read as modprobe and update-grub read it, a link at the end of its path
 * followed, and only a regular file counts; it is written whole, through a temporary file renamed
 * over the old one (docs/helper/files.md). This care is needed because a block file or a GRUB file
 * left half written could break the blocks at the next boot, or the boot itself. It is used by
 * system --prepare and --restore, when a record is written, and when the block's check compares the
 * block file and the softdep file with what prepare writes.
 *
 * @see files.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_FILES_H
#define EGPUCTL_FILES_H

#include <stddef.h>
#include <sys/types.h>
#include <time.h>

/**
 * @brief The longest file read whole: room for any /etc/default/grub (2.5 KB on the user's
 * computer) and any block file someone would write.
 */
constexpr size_t FILES_SIZE = 65536;

/** @brief How much files_contains() reads at a time; the text it looks for is at most this long. */
constexpr size_t FILES_CHUNK = 4096;

/**
 * @brief A file's owner, group and permissions, which a file written whole gets, and its times,
 * which a backup keeps, as cp -a does.
 */
struct files_attributes {
    /** The permission bits, such as 0644. */
    mode_t mode;
    /** The owner. */
    uid_t owner;
    /** The group. */
    gid_t group;
    /** Whether the file keeps times; if false, it gets the time it is written. */
    bool keep_times;
    /** With keep_times, its access and modification times. */
    struct timespec times[2];
};

/** @brief The attributes of a file of egpuctl's own: owned by root, and readable by all. */
constexpr struct files_attributes FILES_NEW = {
    .mode = 0644,
};

/** @brief A file read whole. */
struct files_data {
    /** Its bytes, any of them: it isn't a C string. */
    char data[FILES_SIZE];
    /** How many bytes of data it holds. */
    size_t length;
    /** Its own attributes, times included: keep_times is set. */
    struct files_attributes attributes;
    /** After FILES_FAILED, why: an error number. */
    int error;
};

/** @brief How reading a file whole ended. */
enum files_status {
    /** Read whole. */
    FILES_OK,
    /** Not there, or not a regular file. */
    FILES_MISSING,
    /** Longer than FILES_SIZE. */
    FILES_TOO_LONG,
    /** There, but it couldn't be read. */
    FILES_FAILED,
};

/**
 * @brief Tells whether a regular file is at @p path, maybe behind a link.
 *
 * @details It is needed because only a regular file is read, searched or removed: a folder or a
 * device in its place is left alone. It is used by system --restore for each file it may remove,
 * and before a file is read whole or searched.
 *
 * @param[in] path  The path.
 *
 * @retval true   A regular file is there.
 * @retval false  Nothing is, or something else.
 */
[[nodiscard]] bool files_is_file(const char *path);

/**
 * @brief Reads the file at @p path whole into @p file.
 *
 * @details Its attributes come with it, so that a backup or an edited copy can have them. It is
 * needed so that a file is read and edited as a whole, never in part. It is used for
 * /etc/default/grub and the files in /etc/modprobe.d.
 *
 * @param[in]  path  The file.
 * @param[out] file  Receives its bytes and attributes; its length is 0 after any failure.
 *
 * @retval FILES_OK        The file is in @p file.
 * @retval FILES_MISSING   No regular file is there.
 * @retval FILES_TOO_LONG  It is longer than FILES_SIZE.
 * @retval FILES_FAILED    It couldn't be read; @p file says why.
 */
[[nodiscard]] enum files_status files_read(const char *path, struct files_data *file);

/**
 * @brief Tells whether the file at @p path holds @p text anywhere, however long the file is.
 *
 * @details It is needed because the GRUB menu grows with every system it lists, so it may be longer
 * than FILES_SIZE. It is used to check whether the GRUB menu has the parameters.
 *
 * @param[in] path  The file.
 * @param[in] text  The text, at most FILES_CHUNK bytes.
 *
 * @retval true   The file holds the text.
 * @retval false  It doesn't, it isn't there, or it can't be read.
 */
[[nodiscard]] bool files_contains(const char *path, const char *text);

/**
 * @brief Writes @p length bytes of @p data as the file at @p path, whole, with @p attributes.
 *
 * @details It is needed so that no reader and no crash ever meets a file half written
 * (docs/helper/files.md). It is used for the files in /etc/modprobe.d, for /etc/default/grub and
 * its backup, and for the records.
 *
 * @param[in] path        The file, an absolute path.
 * @param[in] data        Its bytes.
 * @param[in] length      How many there are.
 * @param[in] attributes  Its owner, group and permissions, and its times when keep_times is set.
 *
 * @return 0, or an error number: the old file is then as it was and the temporary file is gone,
 *         unless only the folder's sync failed, when the new file is in place already.
 */
[[nodiscard]] int files_write(const char *path, const char *data, size_t length, const struct files_attributes *attributes);

/**
 * @brief Removes the file at @p path.
 *
 * @details A link there is removed itself, never followed. It is needed to take away what prepare
 * wrote. It is used by system --restore, for the files in /etc/modprobe.d.
 *
 * @param[in] path  The file.
 *
 * @return 0, or an error number.
 */
[[nodiscard]] int files_remove(const char *path);

#endif
