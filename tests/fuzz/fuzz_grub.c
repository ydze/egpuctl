// fuzz_grub.c - fuzzes grub.c's reading and editing of /etc/default/grub, on the input's bytes as
// the file, any bytes: NUL bytes and a last line without a line break too. Each against a naive
// version of v4's own command:
//   - grub_has_params(): grep -qF -- "$PARAMS", the parameters anywhere;
//   - grub_has_cmdline(): grep -qE "^GRUB_CMDLINE_LINUX_DEFAULT=[\"']", v4's expression through
//     regex.h, line by line;
//   - grub_add_params(): sed -E "s/^(GRUB_CMDLINE_LINUX_DEFAULT=[\"'])/\1$PARAMS /", the same
//     expression, the parameters and a space where its match ends;
//   - grub_remove_params(): v4's awk, i = index($0, p " "), or where that is 0, index($0, p), the
//     parameters cut out there, and print, which ends every line with a line break;
// each edit into buffers of their own size: one with room, one just big enough, one a byte short.
// And undo after prepare gives the file back, with a line break at its end, when the file didn't
// hold the parameters before.
//
// Then the menu's search, files_contains(), v4's grep -qF over /boot/grub/grub.cfg, on the input
// as a file in a scratch folder of the current directory: it reads FILES_CHUNK bytes at a time,
// so the parameters must be found wherever they are, and so must each piece of the input that
// straddles the end of a chunk.

#include <fcntl.h>
#include <regex.h>
#include <unistd.h>

#include "fuzz.h"
#include "grub.h"

static constexpr size_t PARAMS_LENGTH = sizeof GRUB_PARAMS - 1;

static char params_space[sizeof GRUB_PARAMS + 1];   // awk's p " "
static regex_t cmdline;                             // v4's ^(GRUB_CMDLINE_LINUX_DEFAULT=["'])

static char folder[] = "/tmp/egpuctl-fuzz-grub.XXXXXX";
static char menu_path[sizeof folder + 8];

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

[[nodiscard]] static char *buffer(size_t size)
{
    char *bytes = malloc(size > 0 ? size : 1);
    if (bytes == nullptr) {
        abort();
    }
    return bytes;
}

// Where LENGTH bytes at TEXT first hold WORD, of WORD_LENGTH bytes; LENGTH if nowhere. A search
// of its own, place by place, not memmem().
[[nodiscard]] static size_t find(const char *text, size_t length, const char *word,
                                 size_t word_length)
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

// Where the line that starts at START ends: at its line break, or at the end of TEXT
[[nodiscard]] static size_t line_end(const char *text, size_t length, size_t start)
{
    const char *newline = memchr(&text[start], '\n', length - start);
    return newline != nullptr ? (size_t)(newline - text) : length;
}

// v4's expression on LINE, LENGTH bytes: where its match ends, after the opening quote, or 0 if
// the line doesn't start so. A NUL byte ends the text regex.h sees, but in the bytes the
// expression matches there is none.
[[nodiscard]] static size_t cmdline_match(const char *line, size_t length)
{
    char *text = fuzz_string(line, length);
    regmatch_t match[1];
    const bool found = regexec(&cmdline, text, 1, match, 0) == 0;
    free(text);
    return found ? (size_t)match[0].rm_eo : 0;
}

// What a naive edit makes, in a buffer with room for any result: a test that ran past it would
// stop here
struct out {
    char *bytes;
    size_t size;
    size_t used;
};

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

// sed, line by line
static void naive_add(const char *text, size_t length, struct out *out)
{
    for (size_t start = 0; start < length;) {
        const size_t end = line_end(text, length, start);
        const char *line = &text[start];
        const size_t line_length = end - start;
        const size_t rest = cmdline_match(line, line_length);   // where it goes on as it was
        if (rest > 0) {
            append(out, line, rest);
            append(out, params_space, PARAMS_LENGTH + 1);
        }
        append(out, &line[rest], line_length - rest);
        if (end < length) {
            append(out, "\n", 1);   // sed leaves a last line without one so
        }
        start = end + 1;
    }
}

// awk, line by line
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

// EDIT of TEXT into buffers of several sizes, each of its own size, must give WANT, of
// WANT_LENGTH bytes, or fail if it doesn't fit (C2)
static void check_edit(bool (*edit)(const char *, size_t, char *, size_t, size_t *),
                       const char *text, size_t length, const char *want, size_t want_length)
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

// The menu's search: TEXT, SIZE bytes, as a file, searched for the parameters, which must be
// found exactly when TEXT holds them; and for each 8 bytes of it that straddle the end of a
// chunk, which must be found, when they hold no NUL byte, as a C string can't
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
    FUZZ_CHECK(files_contains(menu_path, GRUB_PARAMS)
               == (find(text, size, GRUB_PARAMS, PARAMS_LENGTH) < size));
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
    if (size > FILES_SIZE) {
        return 0;   // longer than any file prepare and undo edit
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

    // Room for any edit: each line that takes the parameters is longer than their place, and awk
    // adds one line break at most
    const size_t room = size + (size / 28 + 1) * (PARAMS_LENGTH + 1);
    struct out added = { .bytes = buffer(room), .size = room };
    struct out removed = { .bytes = buffer(size + 1), .size = size + 1 };
    naive_add(text, size, &added);
    naive_remove(text, size, &removed);
    check_edit(grub_add_params, text, size, added.bytes, added.used);
    check_edit(grub_remove_params, text, size, removed.bytes, removed.used);

    // Undo after prepare: the file as it was, with a line break at its end
    if (!grub_has_params(text, size) && added.used <= GRUB_EDITED_SIZE) {
        char *undone = buffer(GRUB_EDITED_SIZE);
        size_t undone_length = 0;
        FUZZ_CHECK(grub_remove_params(added.bytes, added.used, undone, GRUB_EDITED_SIZE,
                                      &undone_length));
        const bool broken = size > 0 && text[size - 1] != '\n';   // a last line without one
        FUZZ_CHECK(undone_length == size + (broken ? 1 : 0)
                   && (size == 0 || memcmp(undone, text, size) == 0)
                   && (!broken || undone[size] == '\n'));
        free(undone);
    }
    free(added.bytes);
    free(removed.bytes);
    check_search(text, size);
    free(text);
    return 0;
}
