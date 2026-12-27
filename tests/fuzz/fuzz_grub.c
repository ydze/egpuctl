/**
 * @file fuzz_grub.c
 * @brief Fuzz target of grub.c: its reading and editing of /etc/default/grub, each against a
 * naive version of a grep, sed or awk command, and the search of GRUB's menu.
 *
 * @details The input's bytes are the file, any bytes, NUL bytes and a last line without a line
 * break too. grub_has_params() is checked against grep -qF -- "$PARAMS", the parameters anywhere;
 * grub_has_cmdline() against grep -qE "^GRUB_CMDLINE_LINUX_DEFAULT=[\"']", the expression through
 * regex.h, on each line as sed reads it, where grep would end one at a NUL byte too;
 * grub_add_params() against sed -E "s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\1$PARAMS /", the same
 * expression with the parameters and a space where its match ends; and grub_remove_params() against
 * an awk program, i = index($0, p " "), or where that is 0, index($0, p), the parameters cut out
 * there, and print, which ends every line with a line break. Each edit goes into three buffers,
 * each allocated at exactly its size: one with room, one just big enough, one a byte short. Restore
 * after prepare must give the file back, with a line break at its end, when the file didn't hold
 * the parameters before. Then files_contains(), as grep -qF over /boot/grub/grub.cfg, searches the
 * input as a file in a scratch folder in /tmp: it reads FILES_CHUNK bytes at a time, so the
 * parameters must be found wherever they are, and so must the 8 bytes that straddle the end of each
 * chunk. It is needed because system --prepare and --restore edit GRUB's settings as root, and a
 * file no test thought of must neither overrun a buffer nor be edited other than as sed and awk
 * would (C2, C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see grub.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <fcntl.h>
#include <regex.h>
#include <unistd.h>

#include "fuzz.h"
#include "grub.h"

/** @brief The length of the kernel parameters, GRUB_PARAMS, without its NUL. */
static constexpr size_t PARAMS_LENGTH = sizeof GRUB_PARAMS - 1;

/** @brief The parameters and a space: awk's p " ". */
static char params_space[sizeof GRUB_PARAMS + 1];

/** @brief The expression, ^(GRUB_CMDLINE_LINUX_DEFAULT=["']), as grep and sed take it. */
static regex_t cmdline;

/** @brief The scratch folder, which mkdtemp() names. */
static char folder[] = "/tmp/egpuctl-fuzz-grub.XXXXXX";

/** @brief The file the input is written to, as GRUB's menu, in the scratch folder. */
static char menu_path[sizeof folder + 8];

/**
 * @brief Removes the scratch folder, with the menu in it.
 *
 * @details It is needed so that the target leaves nothing in /tmp. It runs at exit, through
 * atexit().
 */
static void remove_folder(void)
{
    (void)unlink(menu_path);
    (void)rmdir(folder);
}

int LLVMFuzzerInitialize(int *, char ***)
{
    (void)snprintf(params_space, sizeof params_space, "%s ", GRUB_PARAMS);
    if (regcomp(&cmdline, "^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])", REG_EXTENDED) != 0) {
        abort();
    }
    if (mkdtemp(folder) == nullptr) {
        perror("fuzz_grub: a scratch folder");
        exit(1);
    }
    (void)snprintf(menu_path, sizeof menu_path, "%s/menu", folder);
    if (atexit(remove_folder) != 0) {
        exit(1);
    }
    return 0;
}

/**
 * @brief Allocates a zeroed buffer of exactly @p size bytes, at least one, and aborts if it can't.
 *
 * @details It is needed so that AddressSanitizer catches a write past an edit's buffer, and
 * zeroed so that the release build has no warning of a buffer passed on unwritten, as one is when
 * the input is empty. It is used for every buffer an edit writes into.
 *
 * @param[in] size  Its size.
 *
 * @return The buffer, which the caller frees.
 */
[[nodiscard]] static char *buffer(size_t size)
{
    char *bytes = calloc(size > 0 ? size : 1, 1);
    if (bytes == nullptr) {
        abort();
    }
    return bytes;
}

/**
 * @brief Returns where @p length bytes at @p text first hold @p word, of @p word_length bytes.
 *
 * @details A search of its own, place by place, not memmem(). It is needed for grep -F and awk's
 * index(). It is used by the naive versions and for each input.
 *
 * @param[in] text         The bytes.
 * @param[in] length       How many.
 * @param[in] word         The bytes to look for.
 * @param[in] word_length  How many.
 *
 * @return Where they are first, or @p length if nowhere.
 */
[[nodiscard]] static size_t find(const char *text, size_t length, const char *word, size_t word_length)
{
    if (word_length > length) {
        return length;
    }
    for (size_t at = 0; at <= length - word_length; at++) {
        if (memcmp(&text[at], word, word_length) == 0) {
            return at;
        }
    }
    return length;
}

/**
 * @brief Returns where the line that starts at @p start ends.
 *
 * @details It is needed to read the file line by line, as sed, awk and grep do. It is used by the
 * naive versions and for each input.
 *
 * @param[in] text    The bytes.
 * @param[in] length  How many.
 * @param[in] start   Where the line starts.
 *
 * @return Where its line break is, or @p length.
 */
[[nodiscard]] static size_t line_end(const char *text, size_t length, size_t start)
{
    const char *newline = memchr(&text[start], '\n', length - start);
    return newline != nullptr ? (size_t)(newline - text) : length;
}

/**
 * @brief Applies the expression to a line, through regex.h.
 *
 * @details A NUL byte ends the text regex.h sees, but the expression matches no NUL byte, so the
 * result is the same. It is needed for grep -E and sed. It is used by naive_add() and for each
 * input.
 *
 * @param[in] line    The line.
 * @param[in] length  Its length, without its line break.
 *
 * @return Where the match ends, after the opening quote, or 0 if the line doesn't start so.
 */
[[nodiscard]] static size_t cmdline_match(const char *line, size_t length)
{
    char *text = fuzz_string(line, length);
    regmatch_t match[1];
    const bool found = regexec(&cmdline, text, 1, match, 0) == 0;
    free(text);
    return found ? (size_t)match[0].rm_eo : 0;
}

/**
 * @brief What a naive edit makes, in a buffer with room for any result.
 *
 * @details Should the buffer be too small after all, append() aborts.
 */
struct out {
    /** The buffer. */
    char *bytes;
    /** Its size. */
    size_t size;
    /** How many bytes the edit has written. */
    size_t used;
};

/**
 * @brief Appends @p length bytes to @p out, and aborts if they don't fit.
 *
 * @details It is needed to build what a naive edit makes. It is used by naive_add() and
 * naive_remove().
 *
 * @param[in,out] out     The edit's result.
 * @param[in]     bytes   The bytes.
 * @param[in]     length  How many.
 */
static void append(struct out *out, const char *bytes, size_t length)
{
    if (length > out->size - out->used) {
        abort();
    }
    if (length > 0) {
        memcpy(&out->bytes[out->used], bytes, length);
    }
    out->used += length;
}

/**
 * @brief The sed command, line by line: the parameters and a space where the expression's match
 * ends.
 *
 * @details sed adds no line break to a last line without one. It is needed as the naive version
 * grub_add_params() is checked against. It is used for each input.
 *
 * @param[in]  text    The file.
 * @param[in]  length  Its length.
 * @param[out] out     Receives the file as sed leaves it.
 */
static void naive_add(const char *text, size_t length, struct out *out)
{
    for (size_t start = 0; start < length;) {
        const size_t end = line_end(text, length, start);
        const char *line = &text[start];
        const size_t line_length = end - start;
        // Where it goes on as it was
        const size_t rest = cmdline_match(line, line_length);
        if (rest > 0) {
            append(out, line, rest);
            append(out, params_space, PARAMS_LENGTH + 1);
        }
        append(out, &line[rest], line_length - rest);
        // A last line without one stays without
        if (end < length) {
            append(out, "\n", 1);
        }
        start = end + 1;
    }
}

/**
 * @brief The awk program, line by line: it cuts out the first parameters that a space follows, with
 * that space, or where there are none, the first parameters alone.
 *
 * @details print ends every line with a line break. It is needed as the naive version
 * grub_remove_params() is checked against. It is used for each input.
 *
 * @param[in]  text    The file.
 * @param[in]  length  Its length.
 * @param[out] out     Receives the file as awk leaves it.
 */
static void naive_remove(const char *text, size_t length, struct out *out)
{
    for (size_t start = 0; start < length;) {
        const size_t end = line_end(text, length, start);
        const char *line = &text[start];
        const size_t line_length = end - start;
        size_t at = find(line, line_length, params_space, PARAMS_LENGTH + 1);
        size_t cut = PARAMS_LENGTH + 1;
        if (at == line_length) {
            at = find(line, line_length, GRUB_PARAMS, PARAMS_LENGTH);
            cut = PARAMS_LENGTH;
        }
        if (at == line_length) {
            append(out, line, line_length);
        } else {
            append(out, line, at);
            append(out, &line[at + cut], line_length - at - cut);
        }
        append(out, "\n", 1);
        start = end + 1;
    }
}

/**
 * @brief Checks that @p edit of @p text gives @p want into buffers of several sizes, or fails
 * where it doesn't fit.
 *
 * @details Each buffer is allocated at exactly its size: GRUB_EDITED_SIZE, just big enough, or a
 * byte short. It is needed because a truncated edit must be an error, never a shorter file (C2). It
 * is used for each input, once for each edit.
 *
 * @param[in] edit         grub_add_params() or grub_remove_params().
 * @param[in] text         The file.
 * @param[in] length       Its length.
 * @param[in] want         What the edit must make.
 * @param[in] want_length  Its length.
 */
static void check_edit(bool (*edit)(const char *, size_t, char *, size_t, size_t *), const char *text, size_t length, const char *want, size_t want_length)
{
    const size_t sizes[] = { GRUB_EDITED_SIZE, want_length, want_length - 1 };
    for (size_t i = 0; i < (want_length > 0 ? 3u : 2u); i++) {
        char *edited = buffer(sizes[i]);
        size_t edited_length = 12345;
        const bool fits = want_length <= sizes[i];
        FUZZ_CHECK(edit(text, length, edited, sizes[i], &edited_length) == fits);
        FUZZ_CHECK(edited_length == (fits ? want_length : 0));
        FUZZ_CHECK(!fits || want_length == 0 || memcmp(edited, want, want_length) == 0);
        free(edited);
    }
}

/**
 * @brief Checks the menu's search, files_contains(), on @p text as a file.
 *
 * @details The parameters must be found exactly when the text holds them; and the 8 bytes that
 * straddle the end of each chunk must be found, unless they hold a NUL byte, which a C string
 * can't. It is needed because system --prepare rebuilds the menu only when the search doesn't find
 * the parameters in it. It runs for each input, last.
 *
 * @param[in] text  The input.
 * @param[in] size  Its size in bytes.
 */
static void check_search(const char *text, size_t size)
{
    const int fd = open(menu_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    size_t done = 0;
    while (fd >= 0 && done < size) {
        const ssize_t n = write(fd, &text[done], size - done);
        if (n <= 0) {
            break;
        }
        done += (size_t)n;
    }
    if (fd < 0 || done != size || close(fd) != 0) {
        perror("fuzz_grub: the scratch menu");
        abort();
    }
    FUZZ_CHECK(files_contains(menu_path, GRUB_PARAMS) == (find(text, size, GRUB_PARAMS, PARAMS_LENGTH) < size));
    for (size_t end = FILES_CHUNK; end + 5 <= size; end += FILES_CHUNK) {
        char *piece = fuzz_string(&text[end - 3], 8);
        if (strlen(piece) == 8) {
            FUZZ_CHECK(files_contains(menu_path, piece));
        }
        free(piece);
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    // Longer than any file prepare and restore edit
    if (size > FILES_SIZE) {
        return 0;
    }
    char *text = fuzz_copy(data, size);

    const bool has_params = find(text, size, GRUB_PARAMS, PARAMS_LENGTH) < size;
    FUZZ_CHECK(grub_has_params(text, size) == has_params);
    bool has_cmdline = false;
    for (size_t start = 0; start < size && !has_cmdline;) {
        const size_t end = line_end(text, size, start);
        has_cmdline = cmdline_match(&text[start], end - start) > 0;
        start = end + 1;
    }
    FUZZ_CHECK(grub_has_cmdline(text, size) == has_cmdline);

    // Room for any edit: a line that takes the parameters has at least the 28 bytes they go after,
    // and awk adds one line break at most
    const size_t room = size + (size / 28 + 1) * (PARAMS_LENGTH + 1);
    struct out added = {
        .bytes = buffer(room),
        .size = room,
    };
    struct out removed = {
        .bytes = buffer(size + 1),
        .size = size + 1,
    };
    naive_add(text, size, &added);
    naive_remove(text, size, &removed);
    check_edit(grub_add_params, text, size, added.bytes, added.used);
    check_edit(grub_remove_params, text, size, removed.bytes, removed.used);

    // Restore after prepare: the file as it was, with a line break at its end
    if (!grub_has_params(text, size) && added.used <= GRUB_EDITED_SIZE) {
        char *undone = buffer(GRUB_EDITED_SIZE);
        size_t undone_length = 0;
        FUZZ_CHECK(grub_remove_params(added.bytes, added.used, undone, GRUB_EDITED_SIZE, &undone_length));
        // Whether the file's last line has no line break
        const bool broken = size > 0 && text[size - 1] != '\n';
        FUZZ_CHECK(undone_length == size + (broken ? 1 : 0) && (size == 0 || memcmp(undone, text, size) == 0) && (!broken || undone[size] == '\n'));
        free(undone);
    }
    free(added.bytes);
    free(removed.bytes);
    check_search(text, size);
    free(text);
    return 0;
}
