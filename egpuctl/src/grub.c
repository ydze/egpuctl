// grub.c - the kernel parameters in /etc/default/grub, and the GRUB menu. See grub.h.

#include "grub.h"

#include <string.h>

#include "output.h"
#include "program.h"
#include "texts.h"

static constexpr char CMDLINE[] = "GRUB_CMDLINE_LINUX_DEFAULT=";
static constexpr size_t CMDLINE_LENGTH = sizeof CMDLINE - 1;
static constexpr size_t PARAMS_LENGTH = sizeof GRUB_PARAMS - 1;
static_assert(PARAMS_LENGTH <= FILES_CHUNK, "files_contains() can look for the parameters");

// update-grub runs grub-mkconfig, which looks at every kernel, every other system on the disks
// (os-prober) and every snapshot (grub-btrfs): well under a minute here, so 5 minutes (R1)
static constexpr unsigned UPDATE_LIMIT = 300;

bool grub_next_line(const char *text, size_t length, size_t *pos, const char **line,
                    size_t *line_length)
{
    if (*pos >= length) {
        return false;
    }
    const char *start = &text[*pos];
    const char *newline = memchr(start, '\n', length - *pos);
    *line = start;
    *line_length = newline != nullptr ? (size_t)(newline - start) : length - *pos;
    *pos += *line_length + (newline != nullptr ? 1 : 0);
    return true;
}

bool grub_has_params(const char *text, size_t length)
{
    return memmem(text, length, GRUB_PARAMS, PARAMS_LENGTH) != nullptr;
}

bool grub_is_cmdline(const char *line, size_t length)
{
    return length > CMDLINE_LENGTH && memcmp(line, CMDLINE, CMDLINE_LENGTH) == 0
           && (line[CMDLINE_LENGTH] == '"' || line[CMDLINE_LENGTH] == '\'');
}

bool grub_has_cmdline(const char *text, size_t length)
{
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        if (grub_is_cmdline(line, line_length)) {
            return true;
        }
    }
    return false;
}

// An edited text as it is built: its buffer, what is in it, and whether something didn't fit
struct edit {
    char *text;
    size_t size;
    size_t length;
    bool overflow;
};

static void put(struct edit *edit, const char *bytes, size_t length)
{
    if (edit->overflow || length > edit->size - edit->length) {
        edit->overflow = true;
        return;
    }
    memcpy(&edit->text[edit->length], bytes, length);
    edit->length += length;
}

// The edit's length, or false if something didn't fit
[[nodiscard]] static bool finish(const struct edit *edit, size_t *edited_length)
{
    *edited_length = edit->overflow ? 0 : edit->length;
    return !edit->overflow;
}

bool grub_add_params(const char *text, size_t length, char *edited, size_t size,
                     size_t *edited_length)
{
    struct edit edit = { .text = edited, .size = size };
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        size_t rest = 0;   // where the rest of the line starts
        if (grub_is_cmdline(line, line_length)) {
            rest = CMDLINE_LENGTH + 1;   // after the quote
            put(&edit, line, rest);
            put(&edit, GRUB_PARAMS, PARAMS_LENGTH);
            put(&edit, " ", 1);
        }
        put(&edit, &line[rest], line_length - rest);
        // Its line break, if it has one: sed leaves a last line without one as it is.
        if ((size_t)(line - text) + line_length < length) {
            put(&edit, "\n", 1);
        }
    }
    return finish(&edit, edited_length);
}

// The first parameters in LINE; with SPACE, the first that a space follows. Or nullptr.
[[nodiscard]] static const char *find_params(const char *line, size_t length, bool space)
{
    const char *from = line;
    const char *end = &line[length];
    for (;;) {
        const char *found = memmem(from, (size_t)(end - from), GRUB_PARAMS, PARAMS_LENGTH);
        if (found == nullptr || !space) {
            return found;
        }
        const char *after = &found[PARAMS_LENGTH];
        if (after < end && *after == ' ') {
            return found;
        }
        from = &found[1];
    }
}

bool grub_remove_params(const char *text, size_t length, char *edited, size_t size,
                        size_t *edited_length)
{
    struct edit edit = { .text = edited, .size = size };
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        // awk: i = index($0, p " "), and where that is 0, i = index($0, p)
        size_t cut = PARAMS_LENGTH + 1;
        const char *found = find_params(line, line_length, true);
        if (found == nullptr) {
            cut = PARAMS_LENGTH;
            found = find_params(line, line_length, false);
        }
        if (found == nullptr) {
            put(&edit, line, line_length);
        } else {
            const size_t at = (size_t)(found - line);
            put(&edit, line, at);
            put(&edit, &found[cut], line_length - at - cut);
        }
        put(&edit, "\n", 1);   // awk's print ends every line with one
    }
    return finish(&edit, edited_length);
}

bool grub_menu_has_params(void)
{
    return files_contains(GRUB_MENU, GRUB_PARAMS);
}

void grub_update_menu(bool dry_run)
{
    // v4: command -v update-grub, or else command -v grub-mkconfig
    static const char *const update_grub[] = { nullptr };
    static const char *const grub_mkconfig[] = { "-o", GRUB_MENU, nullptr };
    enum program program = PROGRAM_UPDATE_GRUB;
    const char *const *args = update_grub;
    if (!program_installed(PROGRAM_UPDATE_GRUB)) {
        if (!program_installed(PROGRAM_GRUB_MKCONFIG)) {
            output_fail(RESULT_NO_GRUB_TOOL, TXT_GRUB_NO_TOOL);
        }
        program = PROGRAM_GRUB_MKCONFIG;
        args = grub_mkconfig;
    }
    if (dry_run) {
        output_info(TXT_GRUB_WOULD_UPDATE, program_name(program));
        return;
    }

    // v4 let it print to the terminal as it went. Here its lines become messages once it has
    // finished, so a message first says what takes the time.
    output_info(TXT_GRUB_UPDATING, program_name(program));
    static struct program_result result;   // static: it's over 8 KB
    const bool exited_0 = program_run(program, args, PROGRAM_STDOUT_STDERR, UPDATE_LIMIT,
                                      &result);
    program_show_output(&result);
    if (!exited_0) {
        output_fail(RESULT_GRUB_UPDATE_FAILED, TXT_GRUB_UPDATE_FAILED);
    }
}
