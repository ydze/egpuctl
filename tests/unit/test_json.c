/**
 * @file test_json.c
 * @brief Unit test of json.c: the writer's members, nesting, escapes, size limit and overflow; then
 * the reader, on what the writer writes and on what it doesn't.
 *
 * @details Writes objects with every kind of member, every escape and every byte, nested as deep as
 * the writer goes and a level deeper, as long as the longest line that fits and a byte longer, and
 * members where they can't go, each of which must mark the object as failed; then reads back
 * lines as the writer writes them, many forms it doesn't write, the longest name and string kept
 * and ones a byte longer, and every byte the writer can be given. It is needed because every result
 * line and every record egpuctl writes goes through the writer, and the tray, status and the
 * records depend on lines that are whole and valid; and because the reader reads the records in
 * /run, which it must take exactly as written or refuse. It runs as CTest's test json.
 *
 * @see json.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "check.h"
#include "json.h"

/** @brief The object being written; static, as it is 16 KB. */
static struct json json;

/** @brief A string longer than any line that fits; static, as it is over 16 KB. */
static char big[JSON_SIZE + 64];

/** @brief The member the reader gives back; static, as it is over 2 KB. */
static struct json_member member;

/**
 * @brief Checks that json_end() reported @p want_ok and, if it did, that the line reads @p want.
 *
 * @details Compares the line, and checks that its length is the one the writer keeps. A failure
 * prints what it got and what it wanted. It is needed so that each object is one line of the test.
 * It is used through EXPECT() and EXPECT_OVERFLOW().
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] ok       What json_end() returned.
 * @param[in] want_ok  What it must return.
 * @param[in] want     The line it must give, when it fits; nullptr for an overflow.
 */
static void expect(int line, bool ok, bool want_ok, const char *want)
{
    const bool right = ok == want_ok && (!want_ok || (strcmp(json.text, want) == 0 && json.length == strlen(json.text)));
    if (!check_that(right, line, "json")) {
        printf("  ok %d (want %d)\n  got  [%.200s]\n  want [%.200s]\n", ok, want_ok, json.text, want_ok ? want : "(overflow)");
    }
}

/** @brief Ends the object, which must fit, and checks that it reads @p want. */
#define EXPECT(want) expect(__LINE__, json_end(&json), true, want)

/** @brief Ends the object, which must have failed: an overflow or a member where it can't go. */
#define EXPECT_OVERFLOW() expect(__LINE__, json_end(&json), false, nullptr)

/**
 * @brief Checks that the reader finds exactly @p want in @p text.
 *
 * @details Reads up to 64 members and writes each as a line "name=value": a string as s:...,
 * an integer as i:..., a boolean as b:1 or b:0, null as n; then "end" or "error" for how the read
 * ended, and checks that one more read ends the same way. A failure prints the text, what it got
 * and what it wanted. It is needed so that each text is one line of the test. It is used through
 * READ().
 *
 * @param[in] line  The test's line, which a failure names.
 * @param[in] text  The line to read.
 * @param[in] want  The members and the end it must find.
 */
static void check_read(int line, const char *text, const char *want)
{
    static char got[8192];
    size_t used = 0;
    struct json_reader reader;
    json_read_begin(&reader, text);
    enum json_read read = JSON_READ_MEMBER;
    for (int n = 0; n < 64; n++) {
        read = json_read_member(&reader, &member);
        if (read != JSON_READ_MEMBER) {
            break;
        }
        switch (member.type) {
        case JSON_STRING:
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s=s:%s\n", member.name, member.string);
            break;
        case JSON_INT:
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s=i:%lld\n", member.name, member.number);
            break;
        case JSON_BOOL:
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s=b:%d\n", member.name, member.flag);
            break;
        case JSON_NULL:
            used += (size_t)snprintf(&got[used], sizeof got - used, "%s=n\n", member.name);
            break;
        }
    }
    (void)snprintf(&got[used], sizeof got - used, "%s", read == JSON_READ_END ? "end" : read == JSON_READ_ERROR ? "error" : "more");
    // Once it has ended, it stays there.
    const bool stays = json_read_member(&reader, &member) == read;
    if (!check_that(strcmp(got, want) == 0 && stays, line, "json_read")) {
        printf("  [%.200s]\n  got  [%.300s]%s\n  want [%.300s]\n", text, got, stays ? "" : " (and then something else)", want);
    }
}

/** @brief Checks that the reader finds exactly @p want in @p text, with check_read(). */
#define READ(text, want) check_read(__LINE__, text, want)

/**
 * @brief Writes {"s":"..."}, with @p piece @p count times in its string, into @p to.
 *
 * @details It is needed for strings too long to write out in the test: the longest one the reader
 * keeps, and one a byte longer. It is used for those strings, of plain bytes and of escapes.
 *
 * @param[out] to     Receives the line, NUL-terminated.
 * @param[in]  size   Size of @p to, which must have room for the line.
 * @param[in]  piece  What the string repeats.
 * @param[in]  count  How many times.
 */
static void one_string(char *to, size_t size, const char *piece, size_t count)
{
    size_t used = (size_t)snprintf(to, size, "{\"s\":\"");
    for (size_t i = 0; i < count; i++) {
        used += (size_t)snprintf(&to[used], size - used, "%s", piece);
    }
    (void)snprintf(&to[used], size - used, "\"}");
}

/**
 * @brief Runs the test: the writer, nesting, then the reader.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test json.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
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
    EXPECT("{\"v\":1,\"event\":\"info\",\"yes\":true,\"no\":false,\"negative\":-42,\"min\":-9223372036854775808,\"max\":9223372036854775807}");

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

    // ---- nesting

    json_begin(&json);
    json_add_null(&json, "none");
    json_begin_object(&json, "lock");
    json_add_string(&json, "state", "applies");
    json_add_int(&json, "gen", 4);
    json_end_object(&json);
    json_begin_array(&json, "path");
    json_add_string(&json, nullptr, "0000:03:00.0");
    json_add_string(&json, nullptr, "0000:02:00.0");
    json_end_array(&json);
    json_begin_array(&json, "ports");
    json_begin_object(&json, nullptr);
    json_add_bool(&json, "autonomous", false);
    json_add_null(&json, "l1ss");
    json_end_object(&json);
    json_begin_object(&json, nullptr);
    json_end_object(&json);
    json_end_array(&json);
    json_begin_array(&json, "empty");
    json_end_array(&json);
    json_begin_array(&json, "mixed");
    json_add_int(&json, nullptr, -1);
    json_add_bool(&json, nullptr, true);
    json_add_null(&json, nullptr);
    json_begin_array(&json, nullptr);
    json_end_array(&json);
    json_end_array(&json);
    json_add_int(&json, "after", 1);
    EXPECT("{\"none\":null,\"lock\":{\"state\":\"applies\",\"gen\":4},\"path\":[\"0000:03:00.0\",\"0000:02:00.0\"],\"ports\":[{\"autonomous\":false,\"l1ss\":null},{}],\"empty\":[],\"mixed\":[-1,true,null,[]],\"after\":1}");

    // As deep as it goes: the outermost object and seven more
    json_begin(&json);
    for (unsigned depth = 1; depth < JSON_DEPTH_MAX; depth++) {
        json_begin_array(&json, depth == 1 ? "deep" : nullptr);
    }
    for (unsigned depth = 1; depth < JSON_DEPTH_MAX; depth++) {
        json_end_array(&json);
    }
    EXPECT("{\"deep\":[[[[[[[]]]]]]]}");
    json_begin(&json);
    for (unsigned depth = 1; depth <= JSON_DEPTH_MAX; depth++) {
        json_begin_array(&json, depth == 1 ? "deep" : nullptr);
    }
    EXPECT_OVERFLOW();

    // A member where it can't go marks the object: a name in an array, none in an object,
    // the wrong close, a close too many, something left open, or more after the end.
    json_begin(&json);
    json_begin_array(&json, "a");
    json_add_int(&json, "named", 1);
    json_end_array(&json);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_add_int(&json, nullptr, 1);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_begin_object(&json, nullptr);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_begin_object(&json, "o");
    json_end_array(&json);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_begin_array(&json, "a");
    json_end_object(&json);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_end_object(&json);
    EXPECT_OVERFLOW();
    json_begin(&json);
    json_begin_object(&json, "open");
    EXPECT_OVERFLOW();
    json_begin(&json);
    EXPECT("{}");
    json_add_int(&json, "late", 1);
    EXPECT_OVERFLOW();

    // ---- reading

    READ("{}", "end");
    READ("{}\n", "end");
    READ("{\"a\":1}", "a=i:1\nend");
    READ("{\"a\":1}\n", "a=i:1\nend");
    READ("{\"v\":1,\"text\":\"Setup finished\",\"ok\":true,\"no\":false,\"none\":null,\"neg\":-42,\"zero\":0}", "v=i:1\ntext=s:Setup finished\nok=b:1\nno=b:0\nnone=n\nneg=i:-42\nzero=i:0\nend");
    READ("{\"min\":-9223372036854775808,\"max\":9223372036854775807}", "min=i:-9223372036854775808\nmax=i:9223372036854775807\nend");
    READ("{\"a_1\":\"\",\"b\":\"\\\"\\\\\\n\\r\\t\"}", "a_1=s:\nb=s:\"\\\n\r\t\nend");
    READ("{\"c\":\"\\u0001\\u001f\\u007f\\ufffd\"}", "c=s:\x01\x1f\x7f?\nend");
    // A name twice, for the caller to judge
    READ("{\"twice\":1,\"twice\":2}", "twice=i:1\ntwice=i:2\nend");

    // What json.c doesn't write
    READ("", "error");
    READ("{", "error");
    READ("[]", "error");
    READ(" {}", "error");
    READ("{} ", "error");
    READ("{}\n\n", "error");
    READ("{}x", "error");
    READ("{,}", "error");
    READ("{\"a\":1,}", "a=i:1\nerror");
    READ("{\"a\":1}x", "a=i:1\nerror");
    READ("{\"a\":1}{}", "a=i:1\nerror");
    READ("{\"a\":1 }", "error");
    READ("{\"a\": 1}", "error");
    READ("{ \"a\":1}", "error");
    READ("{\"a\"}", "error");
    READ("{\"a\":}", "error");
    READ("{\"a\"=1}", "error");
    READ("{a:1}", "error");
    READ("{\"\":1}", "error");
    READ("{\"A\":1}", "error");
    READ("{\"a-b\":1}", "error");
    READ("{\"\\u0061\":1}", "error");
    READ("{\"a\":{}}", "error");
    READ("{\"a\":[]}", "error");
    READ("{\"a\":tru}", "error");
    READ("{\"a\":truex}", "error");
    READ("{\"a\":True}", "error");
    READ("{\"a\":nul}", "error");
    READ("{\"a\":'x'}", "error");
    // Integers: no sign but a minus, no leading zero, no fraction, exponent or overflow
    READ("{\"a\":+1}", "error");
    READ("{\"a\":-0}", "error");
    READ("{\"a\":01}", "error");
    READ("{\"a\":-}", "error");
    READ("{\"a\":1.0}", "error");
    READ("{\"a\":1e3}", "error");
    READ("{\"a\":0x1}", "error");
    READ("{\"a\":9223372036854775808}", "error");
    READ("{\"a\":-9223372036854775809}", "error");
    READ("{\"a\":99999999999999999999999}", "error");
    // Strings: printable ASCII and json.c's escapes only
    READ("{\"a\":\"x}", "error");
    READ("{\"a\":\"x", "error");
    READ("{\"a\":\"\\", "error");
    READ("{\"a\":\"\x01\"}", "error");
    READ("{\"a\":\"\t\"}", "error");
    READ("{\"a\":\"\x7f\"}", "error");
    READ("{\"a\":\"\xc3\xa4\"}", "error");
    READ("{\"a\":\"\\/\"}", "error");
    READ("{\"a\":\"\\b\"}", "error");
    READ("{\"a\":\"\\x41\"}", "error");
    // A NUL would cut the string short.
    READ("{\"a\":\"\\u0000\"}", "error");
    // json.c writes \n, \r and \t as such.
    READ("{\"a\":\"\\u000a\"}", "error");
    READ("{\"a\":\"\\u000d\"}", "error");
    READ("{\"a\":\"\\u0009\"}", "error");
    // A printable character, which json.c writes as it is.
    READ("{\"a\":\"\\u0020\"}", "error");
    READ("{\"a\":\"\\u0041\"}", "error");
    // A character outside ASCII, whose bytes json.c writes as U+FFFD.
    READ("{\"a\":\"\\u00e4\"}", "error");
    // json.c's hex digits are lowercase.
    READ("{\"a\":\"\\u001F\"}", "error");
    READ("{\"a\":\"\\uFFFD\"}", "error");
    // Too few digits, and a code json.c never writes.
    READ("{\"a\":\"\\u00\"}", "error");
    READ("{\"a\":\"\\u0\"}", "error");
    READ("{\"a\":\"\\u\"}", "error");
    READ("{\"a\":\"\\ufffe\"}", "error");

    // The longest name and string kept, and ones a byte longer
    READ("{\"abcdefghijklmnopqrstuvwxyz01234\":1}", "abcdefghijklmnopqrstuvwxyz01234=i:1\nend");
    READ("{\"abcdefghijklmnopqrstuvwxyz012345\":1}", "error");
    static char text[2 * JSON_STRING_SIZE + 64];
    static char want[JSON_STRING_SIZE + 64];
    one_string(text, sizeof text, "a", JSON_STRING_SIZE - 1);
    (void)snprintf(want, sizeof want, "s=s:%.*s\nend", (int)JSON_STRING_SIZE - 1, &text[6]);
    READ(text, want);
    one_string(text, sizeof text, "a", JSON_STRING_SIZE);
    READ(text, "error");
    // An escape counts as the one byte it stands for.
    one_string(text, sizeof text, "\\n", JSON_STRING_SIZE - 1);
    struct json_reader reader;
    json_read_begin(&reader, text);
    CHECK(json_read_member(&reader, &member) == JSON_READ_MEMBER && strlen(member.string) == JSON_STRING_SIZE - 1 && json_read_member(&reader, &member) == JSON_READ_END);
    one_string(text, sizeof text, "\\n", JSON_STRING_SIZE);
    READ(text, "error");

    // What json.c writes, it reads back: every byte but NUL, control codes as themselves, and
    // a byte outside ASCII as '?'.
    char every[256];
    char back[256];
    for (unsigned c = 1; c < 256; c++) {
        every[c - 1] = (char)c;
        back[c - 1] = c < 0x80 ? (char)c : '?';
    }
    every[255] = back[255] = '\0';
    json_begin(&json);
    json_add_string(&json, "every", every);
    json_add_int(&json, "min", LLONG_MIN);
    json_add_bool(&json, "t", true);
    json_add_null(&json, "n");
    CHECK(json_end(&json));
    json_read_begin(&reader, json.text);
    CHECK(json_read_member(&reader, &member) == JSON_READ_MEMBER && member.type == JSON_STRING && strcmp(member.name, "every") == 0 && strcmp(member.string, back) == 0);
    CHECK(json_read_member(&reader, &member) == JSON_READ_MEMBER && member.type == JSON_INT && member.number == LLONG_MIN);
    CHECK(json_read_member(&reader, &member) == JSON_READ_MEMBER && member.type == JSON_BOOL && member.flag);
    CHECK(json_read_member(&reader, &member) == JSON_READ_MEMBER && member.type == JSON_NULL);
    CHECK(json_read_member(&reader, &member) == JSON_READ_END);

    return check_summary();
}
