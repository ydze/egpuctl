// test_grub.c - unit tests for grub.c's text functions: v4's grep, sed and awk on the GRUB file.
//
// Each result here is what v4's own commands gave for the same bytes, run with LC_ALL=C in step
// 10. check_blocks.py runs v4's sed and awk on the fake GRUB files of its scenarios too.

#include <stdio.h>
#include <string.h>

#include "check.h"
#include "grub.h"

#define P "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0"
#define CMDLINE "GRUB_CMDLINE_LINUX_DEFAULT="

static char edited[GRUB_EDITED_SIZE];

// Prints BYTES so a failure shows them, line breaks, NUL bytes and all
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

// EDIT, grub_add_params or grub_remove_params, on TEXT gives WANT
static void check_edit(int line, bool (*edit)(const char *, size_t, char *, size_t, size_t *),
                       const char *name, const char *text, size_t length, const char *want,
                       size_t want_length)
{
    size_t got_length = 12345;
    const bool ok = edit(text, length, edited, sizeof edited, &got_length);
    if (!check_that(ok && got_length == want_length && memcmp(edited, want, want_length) == 0,
                    line, name)) {
        print_bytes("text", text, length);
        print_bytes("got ", edited, ok ? got_length : 0);
        print_bytes("want", want, want_length);
    }
}

#define ADD(text, want) \
    check_edit(__LINE__, grub_add_params, "grub_add_params", (text), sizeof (text) - 1, \
               (want), sizeof (want) - 1)
#define REMOVE(text, want) \
    check_edit(__LINE__, grub_remove_params, "grub_remove_params", (text), sizeof (text) - 1, \
               (want), sizeof (want) - 1)
#define HAS_PARAMS(text) grub_has_params((text), sizeof (text) - 1)
#define HAS_CMDLINE(text) grub_has_cmdline((text), sizeof (text) - 1)

// Manjaro's /etc/default/grub, in part, before v4's prepare and after it
#define MANJARO_BEFORE \
    "GRUB_DEFAULT=saved\n" \
    "GRUB_TIMEOUT=5\n" \
    "GRUB_DISTRIBUTOR=\"Manjaro\"\n" \
    CMDLINE "\"quiet splash udev.log_priority=3\"\n" \
    "GRUB_CMDLINE_LINUX=\"\"\n" \
    "\n" \
    "# Uncomment to enable booting from LUKS encrypted devices\n" \
    "#GRUB_ENABLE_CRYPTODISK=y\n"
#define MANJARO_AFTER \
    "GRUB_DEFAULT=saved\n" \
    "GRUB_TIMEOUT=5\n" \
    "GRUB_DISTRIBUTOR=\"Manjaro\"\n" \
    CMDLINE "\"" P " quiet splash udev.log_priority=3\"\n" \
    "GRUB_CMDLINE_LINUX=\"\"\n" \
    "\n" \
    "# Uncomment to enable booting from LUKS encrypted devices\n" \
    "#GRUB_ENABLE_CRYPTODISK=y\n"

int main(void)
{
    static_assert(sizeof P == sizeof GRUB_PARAMS);
    CHECK(strcmp(GRUB_PARAMS, P) == 0);

    // Lines, as sed and awk read them
    static const char text[] = "a\n\nbc\nd";
    size_t pos = 0;
    const char *line = nullptr;
    size_t length = 0;
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[0]
          && length == 1 && pos == 2);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[2]
          && length == 0 && pos == 3);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[3]
          && length == 2 && pos == 6);
    CHECK(grub_next_line(text, sizeof text - 1, &pos, &line, &length) && line == &text[6]
          && length == 1 && pos == 7);
    CHECK(!grub_next_line(text, sizeof text - 1, &pos, &line, &length));
    pos = 0;
    CHECK(!grub_next_line("", 0, &pos, &line, &length));   // an empty file has no line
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
    CHECK(!HAS_PARAMS("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm\n"
                      "thunderbolt.clx=0"));
    CHECK(!HAS_PARAMS("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm  "
                      "thunderbolt.clx=0"));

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
    // A NUL byte doesn't end a line, as sed reads it. v4's grep took a file with one for binary
    // and split it there; then sed changed nothing and v4 failed after its backup.
    CHECK(!HAS_CMDLINE("x\0" CMDLINE "'quiet'"));

    // sed: after the opening quote of every such line; the rest as it was
    ADD(MANJARO_BEFORE, MANJARO_AFTER);
    ADD(CMDLINE "'quiet'\n", CMDLINE "'" P " quiet'\n");
    ADD(CMDLINE "\"quiet\"\n", CMDLINE "\"" P " quiet\"\n");
    ADD(CMDLINE "'quiet'", CMDLINE "'" P " quiet'");           // no line break added
    ADD(CMDLINE "'quiet'\r\n", CMDLINE "'" P " quiet'\r\n");   // Windows line breaks kept
    ADD(CMDLINE "''\n", CMDLINE "'" P " '\n");
    ADD(CMDLINE "'", CMDLINE "'" P " ");
    ADD(CMDLINE "'a\0b'\n", CMDLINE "'" P " a\0b'\n");
    ADD(CMDLINE "'a'\n" CMDLINE "\"b\"\n", CMDLINE "'" P " a'\n" CMDLINE "\"" P " b\"\n");
    ADD(CMDLINE "'" P "'\n", CMDLINE "'" P " " P "'\n");      // sed doesn't look, grep did
    ADD("", "");
    ADD("\n\n", "\n\n");
    ADD("#" CMDLINE "'a'\n " CMDLINE "'b'\n" CMDLINE "c\nGRUB_CMDLINE_LINUX='d'",
        "#" CMDLINE "'a'\n " CMDLINE "'b'\n" CMDLINE "c\nGRUB_CMDLINE_LINUX='d'");

    // awk: the first "P " goes, or where there is none, the first P; every line ends with a
    // line break
    REMOVE(MANJARO_AFTER, MANJARO_BEFORE);
    REMOVE(CMDLINE "'" P " quiet'\n", CMDLINE "'quiet'\n");
    REMOVE(CMDLINE "'quiet " P "'\n", CMDLINE "'quiet '\n");
    REMOVE(CMDLINE "'" P "'\n", CMDLINE "''\n");
    REMOVE(CMDLINE "'" P " " P "'\n", CMDLINE "'" P "'\n");
    REMOVE(CMDLINE "'x " P "' # " P " y\n", CMDLINE "'x " P "' # y\n");   // the one before a
                                                                           // space, though later
    REMOVE(CMDLINE "'" P " q'", CMDLINE "'q'\n");               // a line break added
    REMOVE(CMDLINE "'" P " q'\r\n", CMDLINE "'q'\r\n");
    REMOVE("# " P "\n" CMDLINE "'" P " q'\n", "# \n" CMDLINE "'q'\n");   // every line
    REMOVE("x\0" P " y\n", "x\0y\n");
    REMOVE("a\n\nb", "a\n\nb\n");
    REMOVE("\n", "\n");
    REMOVE("", "");

    // A result that doesn't fit is an error (C2), and one that just fits isn't.
    size_t got = 0;
    static const char before[] = CMDLINE "'q'\n";
    static const char after[] = CMDLINE "'" P " q'\n";
    CHECK(grub_add_params(before, sizeof before - 1, edited, sizeof after - 1, &got)
          && got == sizeof after - 1);
    CHECK(!grub_add_params(before, sizeof before - 1, edited, sizeof after - 2, &got)
          && got == 0);
    CHECK(grub_remove_params(after, sizeof after - 1, edited, sizeof before - 1, &got)
          && got == sizeof before - 1);
    CHECK(!grub_remove_params(after, sizeof after - 1, edited, sizeof before - 2, &got)
          && got == 0);
    CHECK(!grub_remove_params("x", 1, edited, 1, &got));       // no room for awk's line break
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
