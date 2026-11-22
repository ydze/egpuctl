// sysfs_driver.c - reads values through sysfs.c, for check_fakesys.py.
//
//   sysfs_driver QUERY PATH [QUERY PATH ...]
//
// QUERY is read, hex16, hex24, yes-no, lockdown, kind, kind-follow or link-name. Prints one
// line per query: "ok" and the value, or what went wrong.

#include <stdio.h>
#include <string.h>

#include "sysfs.h"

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
