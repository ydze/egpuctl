// fuzz_host.c - fuzzes host.c's tests of the laptop's driver blocks, each against a naive version
// of v4's test:
//   - host_cmdline_blacklists(), on the input as /proc/cmdline: grep -F for
//     "modprobe.blacklist=nvidia" anywhere in it;
//   - host_block_text_blocks(), on the input as the block file: grep for a line that starts
//     "install nvidia /bin/false";
//   - host_block_text_in_place(), on the input's bytes as the block file, NUL bytes too: bash's
//     "$(<FILE)" == "$MODCONF_TEXT", where $(<) drops NUL bytes and the line breaks at the end.

#include "fuzz.h"
#include "host.h"

// TEXT holds WORD at AT, compared byte by byte
[[nodiscard]] static bool holds_at(const char *text, size_t at, const char *word)
{
    for (size_t i = 0; word[i] != '\0'; i++) {
        if (text[at + i] != word[i]) {   // also where TEXT ends: its NUL fits no byte of WORD
            return false;
        }
    }
    return true;
}

[[nodiscard]] static bool naive_blacklists(const char *cmdline)
{
    for (size_t at = 0; cmdline[at] != '\0'; at++) {
        if (holds_at(cmdline, at, "modprobe.blacklist=nvidia")) {
            return true;
        }
    }
    return false;
}

[[nodiscard]] static bool naive_blocks(const char *text)
{
    for (size_t at = 0;; at++) {
        if ((at == 0 || text[at - 1] == '\n') && holds_at(text, at, "install nvidia /bin/false")) {
            return true;
        }
        if (text[at] == '\0') {
            return false;
        }
    }
}

[[nodiscard]] static bool naive_in_place(const uint8_t *data, size_t size)
{
    // $(<FILE): the bytes without NUL bytes, then without the line breaks at their end
    char *read = malloc(size + 1);
    if (read == nullptr) {
        abort();
    }
    size_t length = 0;
    for (size_t i = 0; i < size; i++) {
        if (data[i] != '\0') {
            read[length++] = (char)data[i];
        }
    }
    while (length > 0 && read[length - 1] == '\n') {
        length--;
    }
    // "$MODCONF_TEXT": v4's text, the same way; it ends with one line break
    size_t wanted = sizeof HOST_BLOCK_TEXT - 1;
    while (wanted > 0 && HOST_BLOCK_TEXT[wanted - 1] == '\n') {
        wanted--;
    }
    const bool same = length == wanted && memcmp(read, HOST_BLOCK_TEXT, wanted) == 0;
    free(read);
    return same;
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    FUZZ_CHECK(host_cmdline_blacklists(text) == naive_blacklists(text));
    FUZZ_CHECK(host_block_text_blocks(text) == naive_blocks(text));
    free(text);
    char *bytes = fuzz_copy(data, size);
    FUZZ_CHECK(host_block_text_in_place(bytes, size) == naive_in_place(data, size));
    free(bytes);
    return 0;
}
