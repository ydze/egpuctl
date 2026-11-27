// fuzz_egpu.c - fuzzes egpu_parse_path(), which takes the PCI path from the end of a resolved
// sysfs path, against a naive version that splits the whole path first; and egpu_join(), which
// lists what it found, as v4 printed ${CHAIN[*]}.
//
// The input is the path, as text. A path longer than SYSFS_PATH_SIZE never comes from
// realpath(), but egpu_parse_path() must take any: one with more PCI devices than EGPU_PATH_MAX
// fails, with nothing kept.

#include "egpu.h"
#include "fuzz.h"

static struct egpu egpu;   // static: it's over 4 KB

// egpu_parse_path() written another way: every part of PATH, LENGTH bytes, between slashes
// first, then the ones at its end that are PCI addresses, the last one first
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
    size_t found = 0;   // the PCI addresses at the end of the path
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
        FUZZ_CHECK(strlen(egpu.path[i]) == PCI_ADDRESS_SIZE - 1
                   && memcmp(egpu.path[i], &path[starts[p]], PCI_ADDRESS_SIZE - 1) == 0);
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
