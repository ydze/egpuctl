/**
 * @file test_grub.c
 * @brief Unit test of grub.c's text functions on the GRUB file, against grep, sed and awk.
 *
 * @details Checks that grub.c reads a GRUB file's lines as sed and awk do, looks for the parameters
 * and for the line they go in as grep -qF and grep -qE do, and adds the parameters as the sed
 * command in check_blocks.py does and removes them as its awk program does, on Manjaro's GRUB file
 * and on many odd forms of the line: either quote, Windows line breaks, NUL bytes, no last line
 * break, a comment, the parameters twice; then results that just fit their buffer and ones a byte
 * too long for it, and a file whose every line would get the parameters. What a search or an edit
 * must give here is what those commands gave for the same bytes, run with LC_ALL=C, except for one
 * search of a file with a NUL byte, whose comment says why. It is needed because prepare and
 * restore edit /etc/default/grub as root through this code, and a wrong edit can stop the computer
 * from booting; a result too long for its buffer must be an error, never cut to fit (C2). It runs
 * as CTest's test grub; the check blocks runs the sed and the awk on the fake GRUB files of its
 * scenarios too.
 *
 * @see grub.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "grub.h"

/** @brief The kernel parameters, written out here, which GRUB_PARAMS must equal. */
#define P "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"

/** @brief The start of the line the parameters go in. */
#define CMDLINE "GRUB_CMDLINE_LINUX_DEFAULT="

/** @brief The edited file grub_add_params() and grub_remove_params() write. */
static char edited[GRUB_EDITED_SIZE];

/**
 * @brief Prints @p length bytes of @p bytes after @p label, every byte that isn't printable as an
 * escape.
 *
 * @details Prints printable ASCII as it is and every other byte, the backslash too, as "\xNN". It
 * is needed so that a failure shows line breaks, carriage returns and NUL bytes, which a GRUB file
 * can hold. It is used by check_edit() when a check fails.
 *
 * @param[in] label   What the bytes are: "text", "got " or "want".
 * @param[in] bytes   The bytes.
 * @param[in] length  How many of them.
 */
static void print_bytes(const char *label, const char *bytes, size_t length)
{
    printf("  %s [", label);
    for (size_t i = 0; i < length; i++) {
        const unsigned char c = (unsigned char)bytes[i];
        if (c >= 0x20 && c <= 0x7e && c != '\\') {
            putchar(c);
        } else {
            printf("\\x%02x", c);
        }
    }
    printf("]\n");
}

/**
 * @brief Checks that @p edit, grub_add_params() or grub_remove_params(), gives @p want for
 * @p text.
 *
 * @details Runs the edit into edited, with room to spare, and compares the result byte for byte.
 * A failure prints the text, what it got and what it wanted, byte for byte. It is needed so that
 * each edit is one line of the test. It is used through ADD() and REMOVE().
 *
 * @param[in] line         The test's line, which a failure names.
 * @param[in] edit         The edit to run.
 * @param[in] name         Its name, which a failure names.
 * @param[in] text         The GRUB file's text.
 * @param[in] length       Its length in bytes.
 * @param[in] want         What the edit must give.
 * @param[in] want_length  Its length in bytes.
 */
static void check_edit(int line, bool (*edit)(const char *, size_t, char *, size_t, size_t *), const char *name, const char *text, size_t length, const char *want, size_t want_length)
{
    size_t got_length = 12345;
    const bool ok = edit(text, length, edited, sizeof edited, &got_length);
    if (!check_that(ok && got_length == want_length && memcmp(edited, want, want_length) == 0, line, name)) {
        print_bytes("text", text, length);
        print_bytes("got ", edited, ok ? got_length : 0);
        print_bytes("want", want, want_length);
    }
}

/** @brief Checks that grub_add_params() turns the string literal @p text into @p want. */
#define ADD(text, want) check_edit(__LINE__, grub_add_params, "grub_add_params", (text), sizeof (text) - 1, (want), sizeof (want) - 1)

/** @brief Checks that grub_remove_params() turns the string literal @p text into @p want. */
#define REMOVE(text, want) check_edit(__LINE__, grub_remove_params, "grub_remove_params", (text), sizeof (text) - 1, (want), sizeof (want) - 1)

/** @brief grub_has_params(), grep -qF for the parameters, on the string literal @p text. */
#define HAS_PARAMS(text) grub_has_params((text), sizeof (text) - 1)

/** @brief grub_has_cmdline(), grep -qE for the line, on the string literal @p text. */
#define HAS_CMDLINE(text) grub_has_cmdline((text), sizeof (text) - 1)

/** @brief Manjaro's /etc/default/grub, in part, before prepare. */
#define MANJARO_BEFORE \
    "GRUB_DEFAULT=saved\n" \
    "GRUB_TIMEOUT=5\n" \
    "GRUB_DISTRIBUTOR=\"Manjaro\"\n" \
    CMDLINE "\"quiet splash udev.log_priority=3\"\n" \
    "GRUB_CMDLINE_LINUX=\"\"\n" \
    "\n" \
    "# Uncomment to enable booting from LUKS encrypted devices\n" \
    "#GRUB_ENABLE_CRYPTODISK=y\n"

/** @brief The same, after prepare. */
#define MANJARO_AFTER \
    "GRUB_DEFAULT=saved\n" \
    "GRUB_TIMEOUT=5\n" \
    "GRUB_DISTRIBUTOR=\"Manjaro\"\n" \
    CMDLINE "\"" P " quiet splash udev.log_priority=3\"\n" \
    "GRUB_CMDLINE_LINUX=\"\"\n" \
    "\n" \
    "# Uncomment to enable booting from LUKS encrypted devices\n" \
    "#GRUB_ENABLE_CRYPTODISK=y\n"

/**
 * @brief Runs the test: lines, the searches, the edits, and results that don't fit.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test grub.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    static_assert(sizeof P == sizeof GRUB_PARAMS);
    CHECK(strcmp(GRUB_PARAMS, P) == 0);

    // Lines, as sed and awk read them; an empty file has no line
    static const char text[] = "a\n\nbc\nd";
    size_t pos = 0;
    const char *line = nullptr;
    size_t length = 0;
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[0] && length == 1 && pos == 2);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[2] && length == 0 && pos == 3);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[3] && length == 2 && pos == 6);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[6] && length == 1 && pos == 7);
    CHECK(!grub_next_line(text, sizeof text - 1, &pos, &line, &length));
    pos = 0;
    CHECK(!grub_next_line("", 0, &pos, &line, &length));
    CHECK(grub_next_line("\n", 1, &pos, &line, &length) && length == 0 && pos == 1);
    CHECK(!grub_next_line("\n", 1, &pos, &line, &length));

    // grep -qF -- "$PARAMS": anywhere, in any line, a comment too
    CHECK(HAS_PARAMS(MANJARO_AFTER));
    CHECK(HAS_PARAMS(P));
    CHECK(HAS_PARAMS("# " P "\n"));
    CHECK(HAS_PARAMS("x\0" P "\0y"));
    CHECK(!HAS_PARAMS(MANJARO_BEFORE));
    CHECK(!HAS_PARAMS(""));
    CHECK(!HAS_PARAMS("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm"));
    CHECK(!HAS_PARAMS("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm\nthunderbolt.clx=0"));
    CHECK(!HAS_PARAMS("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm  thunderbolt.clx=0"));

    // grep -qE "^GRUB_CMDLINE_LINUX_DEFAULT=[\"']": at the start of a line, with a quote
    CHECK(HAS_CMDLINE(MANJARO_BEFORE));
    CHECK(HAS_CMDLINE(CMDLINE "'"));
    CHECK(HAS_CMDLINE("x\n" CMDLINE "\"y\""));
    CHECK(HAS_CMDLINE("x\r\n" CMDLINE "\"y\"\r\n"));
    CHECK(!HAS_CMDLINE(""));
    CHECK(!HAS_CMDLINE(CMDLINE));
    CHECK(!HAS_CMDLINE(CMDLINE "quiet"));
    CHECK(!HAS_CMDLINE(" " CMDLINE "'quiet'"));
    CHECK(!HAS_CMDLINE("#" CMDLINE "'quiet'"));
    CHECK(!HAS_CMDLINE("export " CMDLINE "'quiet'"));
    CHECK(!HAS_CMDLINE("GRUB_CMDLINE_LINUX_DEFAULT ='quiet'"));
    CHECK(!HAS_CMDLINE("GRUB_CMDLINE_LINUX='quiet'"));
    CHECK(!HAS_CMDLINE("grub_cmdline_linux_default='quiet'"));
    // A NUL byte doesn't end a line, as sed reads it. grep takes a file with one for binary and
    // splits it there, where sed would change nothing; the search reads lines as the edit does, so
    // prepare never finds a line it then doesn't edit.
    CHECK(!HAS_CMDLINE("x\0" CMDLINE "'quiet'"));

    // sed: after the opening quote of every such line; the rest as it was. No line break is added,
    // Windows line breaks are kept, and the parameters go in even where they are already, as sed
    // doesn't look for them: prepare does, with grub_has_params(), before the edit.
    ADD(MANJARO_BEFORE, MANJARO_AFTER);
    ADD(CMDLINE "'quiet'\n", CMDLINE "'" P " quiet'\n");
    ADD(CMDLINE "\"quiet\"\n", CMDLINE "\"" P " quiet\"\n");
    ADD(CMDLINE "'quiet'", CMDLINE "'" P " quiet'");
    ADD(CMDLINE "'quiet'\r\n", CMDLINE "'" P " quiet'\r\n");
    ADD(CMDLINE "''\n", CMDLINE "'" P " '\n");
    ADD(CMDLINE "'", CMDLINE "'" P " ");
    ADD(CMDLINE "'a\0b'\n", CMDLINE "'" P " a\0b'\n");
    ADD(CMDLINE "'a'\n" CMDLINE "\"b\"\n", CMDLINE "'" P " a'\n" CMDLINE "\"" P " b\"\n");
    ADD(CMDLINE "'" P "'\n", CMDLINE "'" P " " P "'\n");
    ADD("", "");
    ADD("\n\n", "\n\n");
    ADD("#" CMDLINE "'a'\n " CMDLINE "'b'\n" CMDLINE "c\nGRUB_CMDLINE_LINUX='d'", "#" CMDLINE "'a'\n " CMDLINE "'b'\n" CMDLINE "c\nGRUB_CMDLINE_LINUX='d'");

    // awk: the first "P " goes, or where there is none, the first P; every line ends with a
    // line break
    REMOVE(MANJARO_AFTER, MANJARO_BEFORE);
    REMOVE(CMDLINE "'" P " quiet'\n", CMDLINE "'quiet'\n");
    REMOVE(CMDLINE "'quiet " P "'\n", CMDLINE "'quiet '\n");
    REMOVE(CMDLINE "'" P "'\n", CMDLINE "''\n");
    REMOVE(CMDLINE "'" P " " P "'\n", CMDLINE "'" P "'\n");
    // The one before a space goes, though it comes later.
    REMOVE(CMDLINE "'x " P "' # " P " y\n", CMDLINE "'x " P "' # y\n");
    // A line break is added at the end.
    REMOVE(CMDLINE "'" P " q'", CMDLINE "'q'\n");
    REMOVE(CMDLINE "'" P " q'\r\n", CMDLINE "'q'\r\n");
    // Every line, a comment too.
    REMOVE("# " P "\n" CMDLINE "'" P " q'\n", "# \n" CMDLINE "'q'\n");
    REMOVE("x\0" P " y\n", "x\0y\n");
    REMOVE("a\n\nb", "a\n\nb\n");
    REMOVE("\n", "\n");
    REMOVE("", "");

    // A result that doesn't fit is an error (C2), and one that just fits isn't; awk's line break
    // needs room too.
    size_t got = 0;
    static const char before[] = CMDLINE "'q'\n";
    static const char after[] = CMDLINE "'" P " q'\n";
    CHECK(grub_add_params(before, sizeof before - 1, edited, sizeof after - 1, &got) && got == sizeof after - 1);
    CHECK(!grub_add_params(before, sizeof before - 1, edited, sizeof after - 2, &got) && got == 0);
    CHECK(grub_remove_params(after, sizeof after - 1, edited, sizeof before - 1, &got) && got == sizeof before - 1);
    CHECK(!grub_remove_params(after, sizeof after - 1, edited, sizeof before - 2, &got) && got == 0);
    CHECK(!grub_remove_params("x", 1, edited, 1, &got));
    CHECK(grub_add_params("", 0, edited, 0, &got) && got == 0);

    // Every line of the longest file there is to read, each with the parameters to add: over
    // GRUB_EDITED_SIZE, so it doesn't fit
    static char many[FILES_SIZE];
    static const char empty[] = CMDLINE "''\n";
    size_t used = 0;
    while (used + sizeof empty - 1 <= sizeof many) {
        memcpy(&many[used], empty, sizeof empty - 1);
        used += sizeof empty - 1;
    }
    CHECK(!grub_add_params(many, used, edited, sizeof edited, &got) && got == 0);

    return check_summary();
}
