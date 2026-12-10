/**
 * @file fuzz_host.c
 * @brief Fuzz target of host.c: its tests of the laptop's driver blocks, each against a naive
 * version, as grep or bash would make it, and its reader of what modprobe --show-depends printed.
 *
 * @details host_cmdline_blacklists() gets the input as /proc/cmdline, against grep -F for
 * "modprobe.blacklist=nvidia" anywhere in it; host_block_text_blocks() gets it as the block
 * file, against grep for a line that starts "install nvidia /bin/false".
 * host_block_text_in_place() and host_softdep_text_in_place() get the input's bytes as the block
 * file or the softdep file, NUL bytes too, against bash's "$(<FILE)" == "$TEXT", where $(<) drops
 * NUL bytes and the line breaks at the end. host_parse_depends() gets the input as modprobe
 * --show-depends printed it, without its NUL bytes as program.c keeps it, against a reader that
 * splits the lines first and reads each with regular expressions (regex.h): the verdict, the
 * module and the very line that decided it. It is needed because these tests decide what status
 * shows of the blocks, whether system --prepare writes its files, and whether link --lock trusts
 * the driver not to load, and a file or an output no test thought of must neither crash them nor
 * give the wrong answer (C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see host.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <regex.h>

#include "fuzz.h"
#include "host.h"

/**
 * @name The lines of modprobe --show-depends
 * The regular expressions naive_line() reads each line with, which LLVMFuzzerInitialize()
 * compiles.
 */
/** @{ */
/** "insmod PATH OPTIONS": the path. */
static regex_t insmod;
/** The last part of a path. */
static regex_t file_of;
/** "builtin NAME": the name. */
static regex_t builtin;
/** An install line of /bin/false, alone or before its options. */
static regex_t blocking;
/** Any other install line. */
static regex_t install;
/** @} */

int LLVMFuzzerInitialize(int *, char ***)
{
    if (regcomp(&insmod, "^insmod ([^ ]*)", REG_EXTENDED) != 0 || regcomp(&file_of, "([^/]*)$", REG_EXTENDED) != 0 || regcomp(&builtin, "^builtin (.*)$", REG_EXTENDED) != 0 || regcomp(&blocking, "^install /bin/false( .*)?$", REG_EXTENDED | REG_NOSUB) != 0 || regcomp(&install, "^install ", REG_EXTENDED | REG_NOSUB) != 0) {
        abort();
    }
    return 0;
}

/**
 * @brief Tells whether @p text holds @p word at @p at, compared byte by byte.
 *
 * @details It is needed for the naive searches, which look at every place in the text. It is
 * used by naive_blacklists() and naive_blocks().
 *
 * @param[in] text  The text, NUL-terminated.
 * @param[in] at    Where to look, at most the text's length.
 * @param[in] word  The word to look for.
 *
 * @retval true   The text holds the word there.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool holds_at(const char *text, size_t at, const char *word)
{
    for (size_t i = 0; word[i] != '\0'; i++) {
        // Also where TEXT ends: its NUL fits no byte of WORD
        if (text[at + i] != word[i]) {
            return false;
        }
    }
    return true;
}

/**
 * @brief The test of the boot blacklist as grep -F for "modprobe.blacklist=nvidia" makes it, by
 * a search of its own.
 *
 * @details It is needed as the naive version host_cmdline_blacklists() is checked against. It is
 * used for each input.
 *
 * @param[in] cmdline  The input as /proc/cmdline.
 *
 * @retval true   It holds the blacklist.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool naive_blacklists(const char *cmdline)
{
    for (size_t at = 0; cmdline[at] != '\0'; at++) {
        if (holds_at(cmdline, at, "modprobe.blacklist=nvidia")) {
            return true;
        }
    }
    return false;
}

/**
 * @brief The test of the block file as grep for a line that starts "install nvidia /bin/false"
 * makes it, by a search of its own.
 *
 * @details It is needed as the naive version host_block_text_blocks() is checked against. It is
 * used for each input.
 *
 * @param[in] text  The input as the block file.
 *
 * @retval true   A line starts that way.
 * @retval false  None does.
 */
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

/**
 * @brief The test that a file holds what prepare writes, as bash's "$(<FILE)" == "$TEXT".
 *
 * @details Drops the file's NUL bytes and the line breaks at its end, as $(<) does, and the text's
 * line breaks at its end too, then compares. It is needed as the naive version
 * host_block_text_in_place() and host_softdep_text_in_place() are checked against. It is used for
 * each input, once for each file.
 *
 * @param[in] data  The input's bytes, as the file.
 * @param[in] size  How many.
 * @param[in] text  What prepare writes into the file.
 *
 * @retval true   The file holds the text.
 * @retval false  It doesn't.
 */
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

/**
 * @brief Returns the one of host_modules that a module's @p name is, or nullptr.
 *
 * @details Takes the name's bytes up to its first '.', with '-' read as '_', as modprobe does. It
 * is needed to name the module a line loads. It is used by naive_line().
 *
 * @param[in] name  The name, from a path's last part or after "builtin".
 *
 * @return The entry of host_modules, or nullptr if it is none of the four.
 */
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

/**
 * @brief Reads one line of modprobe --show-depends with the regular expressions.
 *
 * @details An insmod line loads the module its path names, and one with an empty path can't be
 * judged; a builtin line loads the module it names, and one without a name can't be judged; an
 * install line counts, and can't be judged unless it runs /bin/false; any other line can't be
 * judged. It is needed by check_depends() for each line.
 *
 * @param[in]     line      The line, a C string.
 * @param[out]    module    Receives the module the line loads, if it is one of the four.
 * @param[out]    unknown   Receives whether egpuctl can't judge the line.
 * @param[in,out] installs  Counts the install lines.
 *
 * @retval true   The line loads one of the four modules.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool naive_line(const char *line, const char **module, bool *unknown, size_t *installs)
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

/**
 * @brief Checks host_parse_depends() against a reading that splits the lines first and reads
 * each whole with regex.h.
 *
 * @details The first line that loads one of the four modules decides; before it, the first line
 * egpuctl can't judge makes the verdict unknown; output with neither and no install line is
 * unknown too, without a line. The verdict, the module and the line that decided it must be the
 * same. It is needed because status and link --lock tell from this whether a load would get past
 * the block. It runs for each input, last.
 *
 * @param[in] text    The output, as program.c keeps it.
 * @param[in] length  Its length.
 */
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
    // A module that loads, the first
    bool decided = false;
    // A line egpuctl can't judge, the first
    bool unknown = false;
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
    FUZZ_CHECK(host_block_text_in_place(bytes, size) == naive_in_place(data, size, HOST_BLOCK_TEXT));
    FUZZ_CHECK(host_softdep_text_in_place(bytes, size) == naive_in_place(data, size, HOST_SOFTDEP_TEXT));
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
