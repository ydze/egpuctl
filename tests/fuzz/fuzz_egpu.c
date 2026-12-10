/**
 * @file fuzz_egpu.c
 * @brief Fuzz target of egpu.c: egpu_parse_path() on the input as a path, against a naive
 * version, and egpu_join() on what it found.
 *
 * @details egpu_parse_path() takes the PCI path from the end of a resolved sysfs path; it is
 * checked against a version that splits the whole path first. Then egpu_join() must list what it
 * found, the addresses separated by spaces, as link's messages show the path. The input is the
 * path, as text: a path longer than SYSFS_PATH_SIZE never comes from realpath(), but
 * egpu_parse_path() must take any, and one with more PCI devices than EGPU_PATH_MAX fails with
 * nothing kept. It is needed because the PCI path decides which port and which GPU link and clock
 * write to as root, and a path no test thought of must neither overrun the path's array nor give
 * the wrong devices (C2, C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see egpu.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "egpu.h"
#include "fuzz.h"

/** @brief What egpu_parse_path() fills; static, as it is over 4 KB. */
static struct egpu egpu;

/**
 * @brief Checks egpu_parse_path() and egpu_join() on @p path, against egpu_parse_path() written
 * another way.
 *
 * @details Splits the whole path at its slashes first, then counts the parts at its end that are
 * PCI addresses, the last one first. egpu_parse_path() must succeed exactly when there are at
 * most EGPU_PATH_MAX of them, and then give each, the GPU first; on failure it keeps none. Then
 * egpu_join() must list them with a space between, in a buffer of exactly EGPU_LIST_SIZE. It is
 * needed because egpu_find() takes the PCI path this way from the GPU's folder in sysfs. It runs
 * for each input.
 *
 * @param[in] path    The input as text.
 * @param[in] length  Its length.
 */
static void check_path(const char *path, size_t length)
{
    size_t parts = 1;
    for (size_t i = 0; i < length; i++) {
        parts += path[i] == '/' ? 1 : 0;
    }
    size_t *starts = calloc(parts, sizeof *starts);
    size_t *ends = calloc(parts, sizeof *ends);
    if (starts == nullptr || ends == nullptr) {
        abort();
    }
    size_t part = 0;
    starts[0] = 0;
    for (size_t i = 0; i <= length; i++) {
        if (i == length || path[i] == '/') {
            ends[part] = i;
            if (i < length) {
                starts[++part] = i + 1;
            }
        }
    }
    // The PCI addresses at the end of the path
    size_t found = 0;
    while (found < parts) {
        const size_t p = parts - 1 - found;
        char *name = fuzz_string(&path[starts[p]], ends[p] - starts[p]);
        const bool address = fuzz_is_pci_address(name);
        free(name);
        if (!address) {
            break;
        }
        found++;
    }

    memset(&egpu, 'Z', sizeof egpu);
    const bool ok = egpu_parse_path(path, &egpu);
    FUZZ_CHECK(ok == (found <= EGPU_PATH_MAX));
    FUZZ_CHECK(egpu.path_length == (ok ? found : 0));
    for (size_t i = 0; i < egpu.path_length; i++) {
        const size_t p = parts - 1 - i;
        FUZZ_CHECK(strlen(egpu.path[i]) == PCI_ADDRESS_SIZE - 1 && memcmp(egpu.path[i], &path[starts[p]], PCI_ADDRESS_SIZE - 1) == 0);
    }

    // egpu_join(): the addresses with a space between, in a buffer of exactly EGPU_LIST_SIZE
    char *joined = malloc(EGPU_LIST_SIZE);
    if (joined == nullptr) {
        abort();
    }
    egpu_join(joined, egpu.path, egpu.path_length);
    size_t at = 0;
    for (size_t i = 0; i < egpu.path_length; i++) {
        if (i > 0) {
            FUZZ_CHECK(joined[at++] == ' ');
        }
        FUZZ_CHECK(memcmp(&joined[at], egpu.path[i], PCI_ADDRESS_SIZE - 1) == 0);
        at += PCI_ADDRESS_SIZE - 1;
    }
    FUZZ_CHECK(joined[at] == '\0');
    free(joined);
    free(starts);
    free(ends);
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *path = fuzz_text(data, size, &length);
    check_path(path, length);
    free(path);
    return 0;
}
