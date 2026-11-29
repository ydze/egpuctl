// fuzz_host.c - fuzzes host.c's tests of the laptop's driver blocks, each against a naive version
// of v4's test:
//   - host_cmdline_blacklists(), on the input as /proc/cmdline: grep -F for
//     "modprobe.blacklist=nvidia" anywhere in it;
//   - host_block_text_blocks(), on the input as the block file: grep for a line that starts
//     "install nvidia /bin/false";
//   - host_block_text_in_place() and host_softdep_text_in_place() (since step 17), on the input's
//     bytes as the block file or the softdep file, NUL bytes too: bash's "$(<FILE)" == "$TEXT",
//     where $(<) drops NUL bytes and the line breaks at the end;
//   - host_parse_depends() (since step 17), on the input as modprobe --show-depends printed it,
//     without its NUL bytes, as program.c keeps it: against one that splits the lines first and
//     reads each with regular expressions (regex.h).

#include <regex.h>

#include "fuzz.h"
#include "host.h"

static regex_t insmod;     // "insmod PATH OPTIONS": the path
static regex_t file_of;    // the last part of a path
static regex_t builtin;    // "builtin NAME": the name
static regex_t blocking;   // an install line of /bin/false, alone or before its options
static regex_t install;    // any other install line

int LLVMFuzzerInitialize(int *, char ***)
{
    if (regcomp(&insmod, "^insmod ([^ ]*)", REG_EXTENDED) != 0
        || regcomp(&file_of, "([^/]*)$", REG_EXTENDED) != 0
        || regcomp(&builtin, "^builtin (.*)$", REG_EXTENDED) != 0
        || regcomp(&blocking, "^install /bin/false( .*)?$", REG_EXTENDED | REG_NOSUB) != 0
        || regcomp(&install, "^install ", REG_EXTENDED | REG_NOSUB) != 0) {
        abort();
    }
    return 0;
}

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

[[nodiscard]] static bool naive_in_place(const uint8_t *data, size_t size, const char *text)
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
    // "$TEXT": the text, the same way; it ends with one line break
    size_t wanted = strlen(text);
    while (wanted > 0 && text[wanted - 1] == '\n') {
        wanted--;
    }
    const bool same = length == wanted && memcmp(read, text, wanted) == 0;
    free(read);
    return same;
}

// ---- modprobe --show-depends, read naively

// The one of host_modules that a module's NAME is, NAME's bytes up to the first '.' with '-'
// read as '_', or nullptr
[[nodiscard]] static const char *naive_module(const char *name)
{
    char *normal = fuzz_string(name, strcspn(name, "."));
    for (char *c = normal; *c != '\0'; c++) {
        if (*c == '-') {
            *c = '_';
        }
    }
    const char *found = nullptr;
    for (size_t i = 0; i < HOST_MODULES; i++) {
        if (strcmp(normal, host_modules[i]) == 0) {
            found = host_modules[i];
        }
    }
    free(normal);
    return found;
}

// One line, a C string: true if it loads one of the four (*MODULE set), else whether egpuctl can
// judge it (*UNKNOWN), and whether it is an install line (*INSTALLS counts it)
[[nodiscard]] static bool naive_line(const char *line, const char **module, bool *unknown,
                                     size_t *installs)
{
    regmatch_t match[2];
    *unknown = false;
    if (regexec(&insmod, line, 2, match, 0) == 0) {
        char *path = fuzz_string(line + match[1].rm_so, (size_t)(match[1].rm_eo - match[1].rm_so));
        regmatch_t file[2];
        if (path[0] == '\0') {
            *unknown = true;
        } else if (regexec(&file_of, path, 2, file, 0) == 0) {
            *module = naive_module(path + file[1].rm_so);
        }
        free(path);
        return *module != nullptr;
    }
    if (regexec(&builtin, line, 2, match, 0) == 0) {
        if (match[1].rm_so == match[1].rm_eo) {
            *unknown = true;
            return false;
        }
        *module = naive_module(line + match[1].rm_so);
        return *module != nullptr;
    }
    if (regexec(&install, line, 0, nullptr, 0) == 0) {
        (*installs)++;
        *unknown = regexec(&blocking, line, 0, nullptr, 0) != 0;
        return false;
    }
    *unknown = true;
    return false;
}

// host_parse_depends() written another way: the lines split first, each read whole with regex.h
static void check_depends(const char *text, size_t length)
{
    // The lines, each a C string: split where the line breaks are, a last one ending the text
    // making no empty line after it
    size_t count = 1;
    for (size_t i = 0; i < length; i++) {
        count += text[i] == '\n';
    }
    if (length > 0 && text[length - 1] == '\n') {
        count--;
    }
    if (length == 0) {
        count = 0;
    }
    enum host_depends want = HOST_DEPENDS_BLOCKED;
    const char *want_module = nullptr;
    size_t want_at = 0;
    size_t want_length = 0;
    bool decided = false;    // a module that loads, the first
    bool unknown = false;    // a line egpuctl can't judge, the first
    size_t installs = 0;
    size_t at = 0;
    for (size_t n = 0; n < count && !decided; n++) {
        size_t end = at;
        while (end < length && text[end] != '\n') {
            end++;
        }
        char *line = fuzz_string(text + at, end - at);
        const char *module = nullptr;
        bool line_unknown = false;
        if (naive_line(line, &module, &line_unknown, &installs)) {
            want = HOST_DEPENDS_LOADS;
            want_module = module;
            want_at = at;
            want_length = end - at;
            decided = true;
        } else if (line_unknown && !unknown) {
            unknown = true;
            want = HOST_DEPENDS_UNKNOWN;
            want_at = at;
            want_length = end - at;
        }
        free(line);
        at = end + 1;
    }
    const bool no_install = !decided && !unknown && installs == 0;
    if (no_install) {
        want = HOST_DEPENDS_UNKNOWN;
    }

    const struct host_depends_verdict got = host_parse_depends(text, length);
    FUZZ_CHECK(got.depends == want);
    FUZZ_CHECK(got.module == want_module);
    if (want == HOST_DEPENDS_BLOCKED) {
        return;
    }
    if (no_install) {
        FUZZ_CHECK(got.line == nullptr);
        return;
    }
    FUZZ_CHECK(got.line == text + want_at && got.line_length == want_length);
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    FUZZ_CHECK(host_cmdline_blacklists(text) == naive_blacklists(text));
    FUZZ_CHECK(host_block_text_blocks(text) == naive_blocks(text));
    free(text);
    char *bytes = fuzz_copy(data, size);
    FUZZ_CHECK(host_block_text_in_place(bytes, size) == naive_in_place(data, size,
                                                                        HOST_BLOCK_TEXT));
    FUZZ_CHECK(host_softdep_text_in_place(bytes, size) == naive_in_place(data, size,
                                                                          HOST_SOFTDEP_TEXT));
    free(bytes);

    // What modprobe printed, as program.c keeps it: its NUL bytes dropped, in a buffer of its
    // own size
    size_t kept = 0;
    for (size_t i = 0; i < size; i++) {
        kept += data[i] != '\0';
    }
    char *output = fuzz_copy(data, kept);
    kept = 0;
    for (size_t i = 0; i < size; i++) {
        if (data[i] != '\0') {
            output[kept++] = (char)data[i];
        }
    }
    check_depends(output, kept);
    free(output);
    return 0;
}
