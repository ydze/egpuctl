// test_json.c - unit tests for json.c: members, escapes, the size limit and overflow.

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "check.h"
#include "json.h"

static struct json json;          // 16 KB each: static, not on the stack
static char big[JSON_SIZE + 64];

// json_end() must report WANT_OK, and the line must read WANT (when it fits).
static void expect(int line, bool ok, bool want_ok, const char *want)
{
    const bool right = ok == want_ok
        && (!want_ok || (strcmp(json.text, want) == 0 && json.length == strlen(json.text)));
    if (!check_that(right, line, "json")) {
        printf("  ok %d (want %d)\n  got  [%.200s]\n  want [%.200s]\n", ok, want_ok, json.text,
               want_ok ? want : "(overflow)");
    }
}

#define EXPECT(want) expect(__LINE__, json_end(&json), true, want)
#define EXPECT_OVERFLOW() expect(__LINE__, json_end(&json), false, nullptr)

int main(void)
{
    json_begin(&json);
    EXPECT("{}");

    json_begin(&json);
    json_add_int(&json, "v", 1);
    json_add_string(&json, "event", "info");
    json_add_bool(&json, "yes", true);
    json_add_bool(&json, "no", false);
    json_add_int(&json, "negative", -42);
    json_add_int(&json, "min", LLONG_MIN);
    json_add_int(&json, "max", LLONG_MAX);
    EXPECT("{\"v\":1,\"event\":\"info\",\"yes\":true,\"no\":false,\"negative\":-42,"
           "\"min\":-9223372036854775808,\"max\":9223372036854775807}");

    // Escapes
    json_begin(&json);
    json_add_string(&json, "s", "quote \" backslash \\ newline \n return \r tab \t");
    EXPECT("{\"s\":\"quote \\\" backslash \\\\ newline \\n return \\r tab \\t\"}");

    json_begin(&json);
    json_add_string(&json, "s", "\x01\x08\x0b\x0c\x1b\x1f\x7f");
    EXPECT("{\"s\":\"\\u0001\\u0008\\u000b\\u000c\\u001b\\u001f\\u007f\"}");

    json_begin(&json);
    json_add_string(&json, "s", "\xc3\xa4 \x80 \xff");
    EXPECT("{\"s\":\"\\ufffd\\ufffd \\ufffd \\ufffd\"}");

    json_begin(&json);
    json_add_string(&json, "s", " !#$%&'()*+,-./09:;<=>?@AZ[]^_`az{|}~");
    EXPECT("{\"s\":\" !#$%&'()*+,-./09:;<=>?@AZ[]^_`az{|}~\"}");

    json_begin(&json);
    json_add_string(&json, "empty", "");
    EXPECT("{\"empty\":\"\"}");

    // The longest line that fits: {"s":"aaa...a"} takes 8 bytes besides the a's, plus the NUL.
    memset(big, 0, sizeof big);
    memset(big, 'a', JSON_SIZE - 9);
    json_begin(&json);
    json_add_string(&json, "s", big);
    CHECK(json_end(&json) && json.length == JSON_SIZE - 1 && strlen(json.text) == JSON_SIZE - 1);

    // One byte more doesn't fit
    big[JSON_SIZE - 9] = 'a';
    json_begin(&json);
    json_add_string(&json, "s", big);
    EXPECT_OVERFLOW();

    // An escape that doesn't fit whole
    memset(big, 0, sizeof big);
    memset(big, 'a', JSON_SIZE - 12);
    big[JSON_SIZE - 12] = '\x01';
    json_begin(&json);
    json_add_string(&json, "s", big);
    EXPECT_OVERFLOW();

    // After an overflow, nothing more is added, and the object stays failed
    memset(big, 0, sizeof big);
    memset(big, 'b', JSON_SIZE);
    json_begin(&json);
    json_add_string(&json, "s", big);
    json_add_int(&json, "n", 1);
    json_add_bool(&json, "b", true);
    EXPECT_OVERFLOW();
    CHECK(json.length < JSON_SIZE && json.text[json.length] == '\0');

    // json_begin() starts over after an overflow
    json_begin(&json);
    json_add_int(&json, "n", 0);
    EXPECT("{\"n\":0}");

    return check_summary();
}
