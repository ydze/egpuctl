// test_egpu.c - unit tests for the parts of egpu.c that don't read sysfs: taking a resolved
// sysfs path apart into the PCI path, and joining addresses for a message. check_discover.py
// tests finding the eGPU itself, on fake systems.

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "egpu.h"

static struct egpu egpu;                                 // static: it's over 4 KB
static char deep[SYSFS_PATH_SIZE + PCI_ADDRESS_SIZE];    // a path one device too deep
static char text[EGPU_LIST_SIZE + 16];

// egpu_parse_path(PATH) must return WANT_OK and find WANT, with a space between addresses.
static void check_path(int line, const char *path, bool want_ok, const char *want)
{
    memset(&egpu, 0xa5, sizeof egpu);   // garbage, so a field it forgets shows up
    const bool ok = egpu_parse_path(path, &egpu);
    char got[EGPU_LIST_SIZE] = "";
    if (egpu.path_length <= EGPU_PATH_MAX) {
        egpu_join(got, egpu.path, egpu.path_length);
    }
    if (!check_that(ok == want_ok && strcmp(got, want) == 0, line, "egpu_parse_path")) {
        printf("  [%.100s]: got %d [%s], want %d [%s]\n", path, ok, got, want_ok, want);
    }
}

#define PATH(path, ok, want) check_path(__LINE__, path, ok, want)

int main(void)
{
    // This laptop: realpath() of /sys/bus/pci/devices/0000:03:00.0, and of its audio function
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.0", true,
         "0000:03:00.0 0000:02:00.0 0000:01:00.0 0000:00:01.1");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.1", true,
         "0000:03:00.1 0000:02:00.0 0000:01:00.0 0000:00:01.1");

    // A device on the host bridge, and the host bridge itself
    PATH("/sys/devices/pci0000:00/0000:00:08.1", true, "0000:00:08.1");
    PATH("/sys/devices/pci0000:00", true, "");

    // The PCI path ends at the first part that isn't a full PCI address
    PATH("/sys/devices/pci0000:00/0000:00:01.1/x/0000:03:00.0", true, "0000:03:00.0");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:1f.7", true, "0000:03:1f.7 0000:00:01.1");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:00.8", true, "");     // function 8
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:0A.0", true, "");     // capitals
    PATH("/sys/devices/pci0000:00/0000:00:01.1/10000:03:00.0", true, "");    // domain above ffff
    PATH("/sys/devices/pci0000:00/0000:00:01.1/000:03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:00.0x", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/x0000:03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000-03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/", true, "");    // the last part is empty

    // Paths realpath() never gives
    PATH("", true, "");
    PATH("/", true, "");
    PATH("/0000:03:00.0", true, "0000:03:00.0");
    PATH("//0000:03:00.0", true, "0000:03:00.0");
    PATH("0000:03:00.0", true, "0000:03:00.0");
    PATH("0000:02:00.0/0000:03:00.0", true, "0000:03:00.0 0000:02:00.0");

    // The deepest path that fits SYSFS_PATH_SIZE holds EGPU_PATH_MAX devices; one more is
    // refused.
    size_t used = 0;
    for (size_t i = 0; i < EGPU_PATH_MAX; i++) {
        used += (size_t)snprintf(&deep[used], sizeof deep - used, "/0000:%02zx:00.0", i % 256);
    }
    CHECK(used == SYSFS_PATH_SIZE - 1);
    CHECK(egpu_parse_path(deep, &egpu) && egpu.path_length == EGPU_PATH_MAX
          && strcmp(egpu.path[0], "0000:3a:00.0") == 0                    // 314 % 256 = 0x3a
          && strcmp(egpu.path[EGPU_PATH_MAX - 1], "0000:00:00.0") == 0);

    // ... and joined, it just fits EGPU_LIST_SIZE.
    memset(text, 'Z', sizeof text);
    egpu_join(text, egpu.path, egpu.path_length);
    bool untouched = true;
    for (size_t i = EGPU_LIST_SIZE; i < sizeof text; i++) {
        untouched = untouched && text[i] == 'Z';   // nothing written past EGPU_LIST_SIZE
    }
    CHECK(strlen(text) == EGPU_LIST_SIZE - 1 && untouched);
    CHECK(strncmp(text, "0000:3a:00.0 0000:39:00.0 ", 26) == 0);

    (void)snprintf(&deep[used], sizeof deep - used, "/0000:00:00.0");
    CHECK(!egpu_parse_path(deep, &egpu) && egpu.path_length == 0);

    // Joining
    static const char three[][PCI_ADDRESS_SIZE] = { "0000:03:00.0", "0000:02:00.0",
                                                    "0000:01:00.0" };
    egpu_join(text, three, 3);
    CHECK(strcmp(text, "0000:03:00.0 0000:02:00.0 0000:01:00.0") == 0);
    egpu_join(text, three, 1);
    CHECK(strcmp(text, "0000:03:00.0") == 0);
    egpu_join(text, three, 0);
    CHECK(strcmp(text, "") == 0);

    return check_summary();
}
