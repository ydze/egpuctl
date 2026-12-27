/**
 * @file sysfs_driver.c
 * @brief Reads values through sysfs.c and prints what each read gave, for the check fakesys.
 *
 * @details For each pair of arguments, a query and a path, reads the path as the query says and
 * prints one line: "ok" and the value, or what went wrong; for kind and kind-follow, only the word
 * for what is there. The queries are read (sysfs_read()), hex16 and hex24 (sysfs_read_hex() up to
 * 0xffff and 0xffffff, as for a vendor and a class), yes-no (sysfs_read_yes_no()), lockdown
 * (whether the lockdown file's text blocks register writes), kind and kind-follow (sysfs_kind())
 * and link-name (sysfs_link_name()). It is needed so that the check can see sysfs.c read the
 * reference through the real paths, as egpuctl reads the real system. It runs only from
 * check_fakesys.py, on a fake system, as CTest's test fakesys.
 *
 * @par Usage
 * @verbatim
 *   sysfs_driver QUERY PATH [QUERY PATH ...]
 * @endverbatim
 * Exits with 0 once it has made every query, and with 2 at a query it doesn't know.
 *
 * @see sysfs.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "sysfs.h"

/**
 * @brief Gives the word the driver prints for @p status.
 *
 * @details Maps each enum sysfs_status to a word of its own. It is needed so that the check reads
 * a failure by its name. It is used for every read that doesn't give a value.
 *
 * @param[in] status  How the read ended.
 *
 * @return "ok", "missing", "unreadable", "too-long" or "malformed"; "?" for a value the enum
 *         doesn't have.
 */
static const char *status_name(enum sysfs_status status)
{
    switch (status) {
    case SYSFS_OK: return "ok";
    case SYSFS_MISSING: return "missing";
    case SYSFS_UNREADABLE: return "unreadable";
    case SYSFS_TOO_LONG: return "too-long";
    case SYSFS_MALFORMED: return "malformed";
    }
    return "?";
}

/**
 * @brief Gives the word the driver prints for @p kind.
 *
 * @details Maps each enum sysfs_kind to a word of its own. It is needed so that the check reads
 * what is at a path by its name. It is used for the queries kind and kind-follow.
 *
 * @param[in] kind  What sysfs_kind() found.
 *
 * @return "absent", "file", "directory", "link" or "other"; "?" for a value the enum doesn't have.
 */
static const char *kind_name(enum sysfs_kind kind)
{
    switch (kind) {
    case SYSFS_ABSENT: return "absent";
    case SYSFS_FILE: return "file";
    case SYSFS_DIRECTORY: return "directory";
    case SYSFS_LINK: return "link";
    case SYSFS_OTHER: return "other";
    }
    return "?";
}

/**
 * @brief Makes each query, and prints a line for each.
 *
 * @details Takes the arguments two at a time, a query and its path; an odd one left at the end is
 * ignored. It is needed as the driver's program. It runs once per case of the check fakesys.
 *
 * @param[in] argc  Number of arguments, the program's name included.
 * @param[in] argv  The queries and their paths.
 *
 * @retval 0  Every query was made.
 * @retval 2  A query it doesn't know.
 */
int main(int argc, char *argv[])
{
    for (int i = 1; i + 1 < argc; i += 2) {
        const char *query = argv[i];
        const char *path = argv[i + 1];
        char text[4096];
        unsigned value = 0;
        bool yes = false;
        enum sysfs_status status = SYSFS_OK;

        if (strcmp(query, "read") == 0) {
            status = sysfs_read(path, text, sizeof text);
        } else if (strcmp(query, "hex16") == 0) {
            status = sysfs_read_hex(path, 0xffff, &value);
            (void)snprintf(text, sizeof text, "0x%04x", value);
        } else if (strcmp(query, "hex24") == 0) {
            status = sysfs_read_hex(path, 0xffffff, &value);
            (void)snprintf(text, sizeof text, "0x%06x", value);
        } else if (strcmp(query, "yes-no") == 0) {
            status = sysfs_read_yes_no(path, &yes);
            (void)snprintf(text, sizeof text, "%s", yes ? "Y" : "N");
        } else if (strcmp(query, "lockdown") == 0) {
            status = sysfs_read(path, text, sizeof text);
            const bool blocks = sysfs_lockdown_blocks_writes(text);
            (void)snprintf(text, sizeof text, "%s", blocks ? "blocks" : "allows");
        } else if (strcmp(query, "kind") == 0 || strcmp(query, "kind-follow") == 0) {
            printf("%s\n", kind_name(sysfs_kind(path, strcmp(query, "kind-follow") == 0)));
            continue;
        } else if (strcmp(query, "link-name") == 0) {
            status = sysfs_link_name(path, text, sizeof text);
        } else {
            printf("unknown query %s\n", query);
            return 2;
        }
        if (status == SYSFS_OK) {
            printf("ok %s\n", text);
        } else {
            printf("%s\n", status_name(status));
        }
    }
    return 0;
}
