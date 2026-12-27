/**
 * @file grub.c
 * @brief Implementation of grub.h: the parameters added to /etc/default/grub and removed from it,
 * and the GRUB menu rebuilt.
 *
 * @details Implements grub.h. An edit is built line by line into a buffer the caller gives, and
 * every byte put into it is checked against its room, so that an edit that doesn't fit fails
 * whole instead of being cut (C2). The menu is rebuilt by update-grub or grub-mkconfig, run
 * through program.c with a time limit. It runs in system --prepare and --restore, and their plans.
 *
 * @see grub.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "grub.h"

#include <string.h>

#include "output.h"
#include "program.h"
#include "texts.h"

/** @brief The start of the line where the parameters go, up to its opening quote. */
static constexpr char CMDLINE[] = "GRUB_CMDLINE_LINUX_DEFAULT=";

/** @brief The length of CMDLINE. */
static constexpr size_t CMDLINE_LENGTH = sizeof CMDLINE - 1;

/** @brief The length of GRUB_PARAMS. */
static constexpr size_t PARAMS_LENGTH = sizeof GRUB_PARAMS - 1;
static_assert(PARAMS_LENGTH <= FILES_CHUNK, "files_contains() can look for the parameters");

/**
 * @brief Time limit of update-grub in seconds (R1).
 *
 * @details update-grub runs grub-mkconfig, which looks at every kernel, every snapshot (grub-btrfs)
 * and, where os-prober is on, every other system on the disks. It takes a few seconds on the user's
 * computer, where os-prober is off, and can take far longer with it, so 5 minutes.
 */
static constexpr unsigned UPDATE_LIMIT = 300;

bool grub_next_line(const char *text, size_t length, size_t *pos, const char **line, size_t *line_length)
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

/**
 * @brief Tells whether @p line is where the parameters go.
 *
 * @details It is if it starts with GRUB_CMDLINE_LINUX_DEFAULT= and a quote, single or double. It
 * is needed so that the parameters go only into such a line. It is used by grub_has_cmdline() and
 * grub_add_params().
 *
 * @param[in] line    The line, without its line break.
 * @param[in] length  Its length in bytes.
 *
 * @retval true   The parameters go in this line.
 * @retval false  They don't.
 */
[[nodiscard]] static bool is_cmdline(const char *line, size_t length)
{
    return length > CMDLINE_LENGTH && memcmp(line, CMDLINE, CMDLINE_LENGTH) == 0 && (line[CMDLINE_LENGTH] == '"' || line[CMDLINE_LENGTH] == '\'');
}

bool grub_has_cmdline(const char *text, size_t length)
{
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        if (is_cmdline(line, line_length)) {
            return true;
        }
    }
    return false;
}

/** @brief An edited text as it is built. */
struct edit {
    /** Its buffer. */
    char *text;
    /** The buffer's size. */
    size_t size;
    /** How many bytes are in it. */
    size_t length;
    /** Whether something didn't fit; nothing more is put in then. */
    bool overflow;
};

/**
 * @brief Puts @p length bytes at the end of the edit, if they fit.
 *
 * @details Once something didn't fit, nothing more is put in, so the edit fails whole. It is
 * needed so that no edit is ever cut short (C2). It is used for each piece of each line of an
 * edit.
 *
 * @param[in,out] edit    The edit.
 * @param[in]     bytes   The bytes.
 * @param[in]     length  How many there are.
 */
static void put(struct edit *edit, const char *bytes, size_t length)
{
    if (edit->overflow || length > edit->size - edit->length) {
        edit->overflow = true;
        return;
    }
    memcpy(&edit->text[edit->length], bytes, length);
    edit->length += length;
}

/**
 * @brief Gives the edit's length, unless something didn't fit.
 *
 * @details It is needed so that both edits end alike. It is used last in grub_add_params() and
 * grub_remove_params().
 *
 * @param[in]  edit           The edit.
 * @param[out] edited_length  Receives its length; 0 if something didn't fit.
 *
 * @retval true   All of it fit.
 * @retval false  Something didn't.
 */
[[nodiscard]] static bool finish(const struct edit *edit, size_t *edited_length)
{
    *edited_length = edit->overflow ? 0 : edit->length;
    return !edit->overflow;
}

bool grub_add_params(const char *text, size_t length, char *edited, size_t size, size_t *edited_length)
{
    struct edit edit = {
        .text = edited,
        .size = size,
    };
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        // Where the rest of the line starts.
        size_t rest = 0;
        if (is_cmdline(line, line_length)) {
            // After the quote.
            rest = CMDLINE_LENGTH + 1;
            put(&edit, line, rest);
            put(&edit, GRUB_PARAMS, PARAMS_LENGTH);
            put(&edit, " ", 1);
        }
        put(&edit, &line[rest], line_length - rest);
        // Its line break, if it has one: a last line without one stays without.
        if ((size_t)(line - text) + line_length < length) {
            put(&edit, "\n", 1);
        }
    }
    return finish(&edit, edited_length);
}

/**
 * @brief Finds the first parameters in @p line; with @p space, the first that a space follows.
 *
 * @details It is needed because restore takes away the space prepare put after the parameters
 * with them, so the line reads as it did before, and the parameters alone where no space follows
 * them, as in a line edited by hand. It is used by grub_remove_params(), for each line.
 *
 * @param[in] line    The line, without its line break.
 * @param[in] length  Its length in bytes.
 * @param[in] space   Whether a space must follow them.
 *
 * @return Where they start in @p line, or nullptr.
 */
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

bool grub_remove_params(const char *text, size_t length, char *edited, size_t size, size_t *edited_length)
{
    struct edit edit = {
        .text = edited,
        .size = size,
    };
    size_t pos = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(text, length, &pos, &line, &line_length)) {
        // The first parameters that a space follows, with that space, or where there are none, the
        // first parameters alone.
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
        // Every line ends with a line break, the last one too.
        put(&edit, "\n", 1);
    }
    return finish(&edit, edited_length);
}

bool grub_menu_has_params(void)
{
    return files_contains(GRUB_MENU, GRUB_PARAMS);
}

void grub_update_menu(bool plan)
{
    // update-grub is Manjaro's way to rebuild the menu; where it is missing, grub-mkconfig, which
    // update-grub runs itself.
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
    if (plan) {
        output_info(TXT_GRUB_WOULD_UPDATE, program_name(program));
        return;
    }

    // Its lines become messages once it has finished, so that they reach the journal and the
    // JSON too; a message first says what takes the time.
    output_info(TXT_GRUB_UPDATING, program_name(program));
    // Static, as it is 64 KB.
    static struct program_result result;
    const bool exited_0 = program_run(program, args, PROGRAM_STDOUT_STDERR, UPDATE_LIMIT, &result);
    program_show_output(&result);
    if (!exited_0) {
        output_fail(RESULT_GRUB_UPDATE_FAILED, TXT_GRUB_UPDATE_FAILED);
    }
}
