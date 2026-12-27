/**
 * @file sysfs.h
 * @brief Safe reads of small files, chiefly in /sys and /proc, and writes to sysfs attributes.
 *
 * @details Reads a file's value whole into a fixed buffer, without the kernel's trailing line
 * break, parses values in the forms the kernel writes them, tells what is at a path and where a
 * link points, and writes a value to an attribute that is already there. Only regular files are
 * read or written, and of the reads and writes only sysfs_read_followed() follows a symbolic link
 * at the end of a path. These rules are needed because egpuctl runs as root and decides from these
 * values which device is the eGPU and whether a command may go on: a value cut to fit its buffer
 * (C2), or one read from a FIFO or through a link where the kernel keeps a plain file, must be an
 * error, never a value acted on. It is used whenever a command looks in /sys or /proc for the state
 * of a device, a module or the kernel, or reads the block file or one of egpuctl's records in
 * /run/egpuctl, and when link --lock turns off runtime power management on the path to the GPU and
 * on the GPU's other functions.
 *
 * @see sysfs.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_SYSFS_H
#define EGPUCTL_SYSFS_H

#include <limits.h>
#include <stddef.h>

/** @brief Size of a path buffer, its NUL included: any path Linux can open fits. */
constexpr size_t SYSFS_PATH_SIZE = PATH_MAX;

/** @brief How reading a file, or a link, ended. */
enum sysfs_status {
    /** Read whole, and in the expected form. */
    SYSFS_OK,
    /** Nothing is at the path. */
    SYSFS_MISSING,
    /** Something is there, but not a readable regular file; for sysfs_link_name(), not a link. */
    SYSFS_UNREADABLE,
    /** The value doesn't fit its buffer. */
    SYSFS_TOO_LONG,
    /** The value isn't in the form the kernel writes. */
    SYSFS_MALFORMED,
};

/** @brief What is at a path, as sysfs_kind() tells it. */
enum sysfs_kind {
    /** Nothing. */
    SYSFS_ABSENT,
    /** A regular file. */
    SYSFS_FILE,
    /** A directory. */
    SYSFS_DIRECTORY,
    /** A symbolic link. */
    SYSFS_LINK,
    /** Anything else, or what is there couldn't be checked. */
    SYSFS_OTHER,
};

/**
 * @brief Builds a path in @p path from a printf-style @p format and its arguments.
 *
 * @details Formats the path into a buffer of SYSFS_PATH_SIZE bytes and reports whether all of it
 * fit. It is needed because a path cut short by its buffer names another file than the one
 * meant, which egpuctl would then read or write as root (C2). It is used for every path egpuctl
 * puts together: to a device or a module, and to the folder and the temporary file of a file it
 * writes (files.c).
 *
 * @param[out] path    Receives the path; empty if it doesn't fit.
 * @param[in]  format  printf format of the path.
 * @param[in]  ...     The format's arguments.
 *
 * @retval true   The whole path is in @p path.
 * @retval false  It didn't fit, or formatting failed; @p path is empty.
 */
[[nodiscard, gnu::format(printf, 2, 3)]] bool sysfs_path(char path[static SYSFS_PATH_SIZE], const char *format, ...);

/**
 * @brief Reads the value of the small file at @p path into @p text.
 *
 * @details Reads the whole file into @p text and removes the kernel's trailing line break; a
 * symbolic link at the end of @p path is not followed. Reading this way is needed so that a
 * value is either whole or an error: a file too long for @p text, anything but a regular file,
 * and a NUL byte inside the value are all refused instead of read in part. It is used for every
 * value egpuctl reads itself in /sys and /proc, such as a device's power state, the lockdown mode
 * and the kernel command line, and for the records in /run/egpuctl.
 *
 * @param[in]  path  Absolute path of the file.
 * @param[out] text  Receives the value, NUL-terminated; empty after any failure.
 * @param[in]  size  Size of @p text in bytes, the NUL included.
 *
 * @retval SYSFS_OK          The value is in @p text.
 * @retval SYSFS_MISSING     Nothing is at @p path.
 * @retval SYSFS_UNREADABLE  Something is there, but not a regular file that can be read.
 * @retval SYSFS_TOO_LONG    The value doesn't fit @p text, or @p size is 0.
 * @retval SYSFS_MALFORMED   The file holds a NUL byte, which would hide the rest of the value.
 *
 * @see sysfs_read_followed() to follow a link at the end of @p path.
 */
[[nodiscard]] enum sysfs_status sysfs_read(const char *path, char *text, size_t size);

/**
 * @brief Reads the value of the small file at @p path into @p text, following a link at its end.
 *
 * @details Works as sysfs_read(), but opens what a symbolic link at the end of @p path points to,
 * which must still be a regular file. It is needed for files that modprobe reads through a link,
 * so that egpuctl judges them as modprobe does. It is used for files that only root can write and
 * that are read only for what they hold, such as the block file in /etc/modprobe.d.
 *
 * @param[in]  path  Absolute path of the file, or of a link to it.
 * @param[out] text  Receives the value, NUL-terminated; empty after any failure.
 * @param[in]  size  Size of @p text in bytes, the NUL included.
 *
 * @return The results sysfs_read() documents, for the file the link leads to.
 */
[[nodiscard]] enum sysfs_status sysfs_read_followed(const char *path, char *text, size_t size);

/**
 * @brief Writes @p text to the sysfs attribute at @p path.
 *
 * @details Writes all of @p text to a regular file that is already there, as echo writes it, so
 * @p text ends with its line break: "on\n". It never follows a link at the end of @p path and
 * never makes a file, and it reports a value the kernel refused, which sysfs reports from
 * write(). This care is needed because egpuctl writes as root: a link or a FIFO where an
 * attribute should be must neither redirect the write nor make it hang. It is used when link
 * --lock sets power/control to "on" on each device on the path to the GPU and on each function of
 * the GPU, which keeps them out of runtime suspend.
 *
 * @param[in] path  Absolute path of the attribute.
 * @param[in] text  The value, with its trailing line break.
 *
 * @retval true   The kernel took the whole value.
 * @retval false  The file isn't there or isn't a regular file, not all of @p text was written,
 *                or the kernel refused it.
 *
 * @warning Changes the system: the kernel acts on the value at once.
 */
[[nodiscard]] bool sysfs_write(const char *path, const char *text);

/**
 * @brief Reads a hexadecimal value, such as a PCI vendor ("0x10de") or class ("0x030000").
 *
 * @details Reads the file at @p path as sysfs_read() does and parses its text with
 * sysfs_parse_hex(): "0x" and lowercase hexadecimal digits, as the kernel writes them, up to
 * @p max. It is needed because egpuctl tells the GPU from other devices by these numbers, and a
 * number read wrong would make it pick the wrong device. It is used when egpuctl looks for the eGPU
 * among the PCI devices.
 *
 * @param[in]  path   Absolute path of the file.
 * @param[in]  max    Largest value accepted.
 * @param[out] value  Receives the number; set only on success.
 *
 * @retval SYSFS_OK         The number is in @p value.
 * @retval SYSFS_MALFORMED  The text isn't such a number, or the number is above @p max.
 * @return Otherwise the failure sysfs_read() reported.
 */
[[nodiscard]] enum sysfs_status sysfs_read_hex(const char *path, unsigned max, unsigned *value);

/**
 * @brief Reads a boolean module parameter, "Y" or "N", such as thunderbolt's clx.
 *
 * @details Reads the file at @p path as sysfs_read() does and accepts exactly "Y" or "N", as the
 * kernel writes a boolean parameter. It is needed so that a parameter that can't be read, or
 * holds anything else, is told apart from "N". It is used in the checks of link --lock, which warn
 * when thunderbolt's CLx low-power states are on.
 *
 * @param[in]  path   Absolute path of the parameter's file.
 * @param[out] value  Receives true for "Y" and false for "N"; set only on success.
 *
 * @retval SYSFS_OK         The value is in @p value.
 * @retval SYSFS_MALFORMED  The text is neither "Y" nor "N".
 * @return Otherwise the failure sysfs_read() reported.
 */
[[nodiscard]] enum sysfs_status sysfs_read_yes_no(const char *path, bool *value);

/**
 * @brief Tells what is at @p path: nothing, a regular file, a directory, a link or something else.
 *
 * @details Looks at @p path with lstat(), or with stat() when @p follow_link is set, and maps the
 * file's type to an enum sysfs_kind. It is needed because the kernel shows a device or a loaded
 * module as a directory, and a bound driver as a link. It is used whenever a command checks
 * whether a device, a module or a driver link is there: a GPU's directory and its functions, the
 * driver's directory in /sys/module, a device's driver link.
 *
 * @param[in] path         Absolute path to look at.
 * @param[in] follow_link  Whether a link at the end of @p path counts as what it points to.
 *
 * @return What is at @p path; SYSFS_OTHER also when it couldn't be looked at.
 */
[[nodiscard]] enum sysfs_kind sysfs_kind(const char *path, bool follow_link);

/**
 * @brief Reads the last part of where the symbolic link at @p path points.
 *
 * @details Reads the link with readlink() and keeps the last part of its target, without a
 * trailing slash: for the driver link of a device bound to the NVIDIA driver, "nvidia". It is
 * needed to name, in a message, the driver a device is bound to. It is used when the checks
 * before link locks or unlocks find the GPU bound to a driver.
 *
 * @param[in]  path  Absolute path of the link.
 * @param[out] name  Receives the name, NUL-terminated; empty after any failure.
 * @param[in]  size  Size of @p name in bytes, the NUL included.
 *
 * @retval SYSFS_OK          The name is in @p name.
 * @retval SYSFS_MISSING     Nothing is at @p path.
 * @retval SYSFS_UNREADABLE  @p path isn't a link, or it couldn't be read.
 * @retval SYSFS_TOO_LONG    The target doesn't fit a path buffer, the name doesn't fit @p name,
 *                           or @p size is 0.
 * @retval SYSFS_MALFORMED   The link points to "/", which has no last part.
 */
[[nodiscard]] enum sysfs_status sysfs_link_name(const char *path, char *name, size_t size);

/**
 * @brief Parses @p text as a hexadecimal number in the kernel's form, up to @p max.
 *
 * @details Accepts "0x" followed by one or more lowercase hexadecimal digits, the form in which
 * the kernel writes these values, and nothing else: no uppercase, no spaces, no sign. Taking
 * exactly that form is needed so that a file which isn't what egpuctl expects is an error, not a
 * number; and keeping the parser apart from sysfs_read_hex() lets the unit tests and the fuzzer
 * give it any text. It is used each time sysfs_read_hex() has read a value.
 *
 * @param[in]  text   NUL-terminated text to parse.
 * @param[in]  max    Largest value accepted.
 * @param[out] value  Receives the number; set only on success.
 *
 * @retval true   @p text is such a number, and it is at most @p max.
 * @retval false  Otherwise.
 */
[[nodiscard]] bool sysfs_parse_hex(const char *text, unsigned max, unsigned *value);

/**
 * @brief Parses @p text as a boolean module parameter, "Y" or "N".
 *
 * @details Accepts exactly "Y" or "N", the kernel's form for a boolean parameter, and nothing
 * else. Taking exactly that form is needed so that a parameter holding anything else is an
 * error, not "N"; and keeping the parser apart from sysfs_read_yes_no() lets the unit tests and
 * the fuzzer give it any text. It is used each time sysfs_read_yes_no() has read a value.
 *
 * @param[in]  text   NUL-terminated text to parse.
 * @param[out] value  Receives true for "Y" and false for "N"; set only on success.
 *
 * @retval true   @p text is "Y" or "N".
 * @retval false  Otherwise.
 */
[[nodiscard]] bool sysfs_parse_yes_no(const char *text, bool *value);

/**
 * @brief Tells whether the text of /sys/kernel/security/lockdown says lockdown blocks PCI
 * register writes.
 *
 * @details Looks for "[integrity]" or "[confidentiality]" anywhere in @p text: the kernel shows
 * the active mode in brackets, and in either of these two modes it refuses writes to PCI
 * configuration space from user space. It is needed so that a command stops at its start with a
 * message that says why, before it has changed anything. It is used in the preflight check at the
 * start of every command that looks at the system.
 *
 * @param[in] text  Contents of the lockdown file, NUL-terminated.
 *
 * @retval true   Lockdown is in integrity or confidentiality mode.
 * @retval false  It is off ("[none]"), or the text has neither mode in brackets.
 */
[[nodiscard]] bool sysfs_lockdown_blocks_writes(const char *text);

#endif
