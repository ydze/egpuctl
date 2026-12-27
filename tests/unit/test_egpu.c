/**
 * @file test_egpu.c
 * @brief Unit test of the parts of egpu.c that don't read sysfs: the PCI path taken from a sysfs
 * path, and addresses joined for a message.
 *
 * @details Gives egpu_parse_path() the paths realpath() gives on the reference, paths whose parts
 * aren't all PCI addresses, paths realpath() never gives for a PCI device, the deepest path that
 * fits, and one a device deeper; then joins addresses with egpu_join(), to the longest list that
 * fits its buffer. It is needed because egpuctl finds the port above the GPU, and every link whose
 * ASPM it turns off, from this path alone: an address read wrong, or a path cut short, would make
 * it write the registers of another device (C2). It runs as CTest's test egpu; the check discover
 * tests finding the eGPU itself, on fake systems.
 *
 * @see egpu.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "egpu.h"

/** @brief What egpu_parse_path() fills; static, as it is over 4 KB. */
static struct egpu egpu;

/** @brief A path of devices, with room for one more than the deepest that fits SYSFS_PATH_SIZE. */
static char deep[SYSFS_PATH_SIZE + PCI_ADDRESS_SIZE];

/** @brief What egpu_join() writes, with 16 bytes past EGPU_LIST_SIZE to show a write beyond it. */
static char text[EGPU_LIST_SIZE + 16];

/**
 * @brief Checks that egpu_parse_path() gives @p want_ok and the PCI path @p want for @p path.
 *
 * @details Fills the result with garbage first, so that a field the parser forgets to set shows,
 * then joins the path it found with egpu_join() and compares it with @p want, the addresses from
 * the GPU up, a space between each. A failure prints the path, what it got and what it wanted. It
 * is needed so that each case is one line of the test. It is used through PATH() for every path
 * the test gives but the two deepest.
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] path     The path to parse, as realpath() would give it.
 * @param[in] want_ok  What egpu_parse_path() must return.
 * @param[in] want     The path it must find, joined; empty for none.
 */
static void check_path(int line, const char *path, bool want_ok, const char *want)
{
    memset(&egpu, 0xa5, sizeof egpu);
    const bool ok = egpu_parse_path(path, &egpu);
    char got[EGPU_LIST_SIZE] = "";
    if (egpu.path_length <= EGPU_PATH_MAX) {
        egpu_join(got, egpu.path, egpu.path_length);
    }
    if (!check_that(ok == want_ok && strcmp(got, want) == 0, line, "egpu_parse_path")) {
        printf("  [%.100s]: got %d [%s], want %d [%s]\n", path, ok, got, want_ok, want);
    }
}

/** @brief Checks one path with check_path(), for the line it is on. */
#define PATH(path, ok, want) check_path(__LINE__, path, ok, want)

/**
 * @brief Runs the test: paths parsed, the deepest path, and addresses joined.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test egpu.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // The reference: realpath() of /sys/bus/pci/devices/0000:03:00.0, and of its audio function
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.0", true, "0000:03:00.0 0000:02:00.0 0000:01:00.0 0000:00:01.1");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.1", true, "0000:03:00.1 0000:02:00.0 0000:01:00.0 0000:00:01.1");

    // A device on the host bridge, and the host bridge itself
    PATH("/sys/devices/pci0000:00/0000:00:08.1", true, "0000:00:08.1");
    PATH("/sys/devices/pci0000:00", true, "");

    // The PCI path ends at the first part that isn't a full PCI address: a function 8, capitals,
    // a domain above ffff, a part too short, too long or with another separator, and an empty
    // last part. 1f.7, the last device and function a bus can have, still counts.
    PATH("/sys/devices/pci0000:00/0000:00:01.1/x/0000:03:00.0", true, "0000:03:00.0");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:1f.7", true, "0000:03:1f.7 0000:00:01.1");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:00.8", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:0A.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/10000:03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/000:03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000:03:00.0x", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/x0000:03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/0000-03:00.0", true, "");
    PATH("/sys/devices/pci0000:00/0000:00:01.1/", true, "");

    // Paths realpath() never gives for a PCI device
    PATH("", true, "");
    PATH("/", true, "");
    PATH("/0000:03:00.0", true, "0000:03:00.0");
    PATH("//0000:03:00.0", true, "0000:03:00.0");
    PATH("0000:03:00.0", true, "0000:03:00.0");
    PATH("0000:02:00.0/0000:03:00.0", true, "0000:03:00.0 0000:02:00.0");

    // The deepest path that fits SYSFS_PATH_SIZE holds EGPU_PATH_MAX devices; one more is
    // refused. The GPU, the last device in the path, is written with i = 314: 314 % 256 is 0x3a.
    size_t used = 0;
    for (size_t i = 0; i < EGPU_PATH_MAX; i++) {
        used += (size_t)snprintf(&deep[used], sizeof deep - used, "/0000:%02zx:00.0", i % 256);
    }
    CHECK(used == SYSFS_PATH_SIZE - 1);
    CHECK(egpu_parse_path(deep, &egpu) && egpu.path_length == EGPU_PATH_MAX && strcmp(egpu.path[0], "0000:3a:00.0") == 0 && strcmp(egpu.path[EGPU_PATH_MAX - 1], "0000:00:00.0") == 0);

    // ... and joined, it just fits EGPU_LIST_SIZE, with nothing written past it.
    memset(text, 'Z', sizeof text);
    egpu_join(text, egpu.path, egpu.path_length);
    bool untouched = true;
    for (size_t i = EGPU_LIST_SIZE; i < sizeof text; i++) {
        untouched = untouched && text[i] == 'Z';
    }
    CHECK(strlen(text) == EGPU_LIST_SIZE - 1 && untouched);
    CHECK(strncmp(text, "0000:3a:00.0 0000:39:00.0 ", 26) == 0);

    (void)snprintf(&deep[used], sizeof deep - used, "/0000:00:00.0");
    CHECK(!egpu_parse_path(deep, &egpu) && egpu.path_length == 0);

    // Joining
    static const char three[][PCI_ADDRESS_SIZE] = { "0000:03:00.0", "0000:02:00.0", "0000:01:00.0" };
    egpu_join(text, three, 3);
    CHECK(strcmp(text, "0000:03:00.0 0000:02:00.0 0000:01:00.0") == 0);
    egpu_join(text, three, 1);
    CHECK(strcmp(text, "0000:03:00.0") == 0);
    egpu_join(text, three, 0);
    CHECK(strcmp(text, "") == 0);

    return check_summary();
}
