/**
 * @file json.c
 * @brief Implementation of json.h: a JSON writer and a reader of what it writes, in fixed buffers.
 *
 * @details The writer appends to the object's buffer and marks the object, instead of writing
 * past it, when something doesn't fit or goes where it can't; it keeps one bit per level to know
 * whether an array or an object is open. The reader walks a flat object byte by byte and takes
 * exactly what the writer writes: its escapes, its integers, no white space. Both are needed in
 * one file so that what one writes, the other reads back, and nothing else. It runs for every
 * line --json prints, and whenever a record is written or read.
 *
 * @see json.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "json.h"

#include <limits.h>
#include <stdio.h>
#include <string.h>

// ---- Writing

/**
 * @brief Appends @p length bytes to the object, or marks it if they don't fit with the NUL.
 *
 * @details Copies the bytes after what is there and keeps the text NUL-terminated; once the
 * object is marked, it appends nothing more. It is needed as the one place that writes into the
 * buffer, so that nothing is ever written past it (C2). It is used for every piece of every
 * object.
 *
 * @param[in,out] json    The object being built.
 * @param[in]     bytes   The bytes to append.
 * @param[in]     length  How many.
 */
static void append(struct json *json, const char *bytes, size_t length)
{
    if (json->overflow || length >= sizeof json->text - json->length) {
        json->overflow = true;
        return;
    }
    memcpy(&json->text[json->length], bytes, length);
    json->length += length;
    json->text[json->length] = '\0';
}

/**
 * @brief Appends a NUL-terminated text to the object, as it is.
 *
 * @details Appends @p text without escaping it. It is needed for what egpuctl writes itself and
 * needs no escapes: member names, true, false and null. It is used for each of those.
 *
 * @param[in,out] json  The object being built.
 * @param[in]     text  NUL-terminated text that needs no escapes.
 */
static void append_text(struct json *json, const char *text)
{
    append(json, text, strlen(text));
}

/**
 * @brief Appends @p value as a JSON string.
 *
 * @details Puts quotes around the value, escapes quotes, backslashes and control codes, and
 * writes every byte outside ASCII as U+FFFD. It is needed so that the result is valid JSON and
 * valid UTF-8, whatever @p value holds. It is used for every string value.
 *
 * @param[in,out] json   The object being built.
 * @param[in]     value  NUL-terminated text, of any bytes.
 */
static void append_quoted(struct json *json, const char *value)
{
    static const char hex[] = "0123456789abcdef";
    append(json, "\"", 1);
    for (const unsigned char *p = (const unsigned char *)value; *p != '\0'; p++) {
        switch (*p) {
        case '"':
            append(json, "\\\"", 2);
            break;
        case '\\':
            append(json, "\\\\", 2);
            break;
        case '\n':
            append(json, "\\n", 2);
            break;
        case '\r':
            append(json, "\\r", 2);
            break;
        case '\t':
            append(json, "\\t", 2);
            break;
        default: {
            const unsigned c = *p;
            if (c < 0x20 || c == 0x7f) {
                const char escape[] = { '\\', 'u', '0', '0', hex[c >> 4u], hex[c & 0xfu] };
                append(json, escape, sizeof escape);
            } else if (c >= 0x80) {
                append(json, "\\ufffd", 6);
            } else {
                append(json, (const char *)p, 1);
            }
            break;
        }
        }
    }
    append(json, "\"", 1);
}

/**
 * @brief Tells whether the innermost object or array that is open is an array.
 *
 * @details Reads the bit of the innermost level. It is needed because a member in an object has a
 * name and a value in an array has none. It is used before each member, and when a nested object
 * or array is closed.
 *
 * @param[in] json  The object being built.
 *
 * @retval true   The innermost one is an array.
 * @retval false  It is an object, or nothing is open.
 */
static bool in_array(const struct json *json)
{
    return json->depth > 0 && ((json->arrays >> (json->depth - 1)) & 1u) != 0;
}

/**
 * @brief Starts a member: the comma before it if one is needed, then "name": in an object.
 *
 * @details Writes the separator and, in an object, the quoted name and a colon. @p name must be
 * nullptr in an array and a name in an object; anything else, or a member after json_end(), marks
 * the object. It is needed so that every kind of value is placed the same way. It is used at the
 * start of every member.
 *
 * @param[in,out] json  The object being built.
 * @param[in]     name  The member's name, or nullptr in an array.
 */
static void append_name(struct json *json, const char *name)
{
    if (json->depth == 0 || in_array(json) != (name == nullptr)) {
        // After json_end(), or a name where none goes, or none where one must.
        json->overflow = true;
        return;
    }
    if (json->has_member) {
        append(json, ",", 1);
    }
    json->has_member = true;
    if (name != nullptr) {
        append(json, "\"", 1);
        append_text(json, name);
        append(json, "\":", 2);
    }
}

/**
 * @brief Opens a nested object, or an array, as the member @p name.
 *
 * @details Starts the member, opens it, and records whether the new level is an array; past
 * JSON_DEPTH_MAX it marks the object. It is needed so that objects and arrays open the same way.
 * It is used by json_begin_object() and json_begin_array().
 *
 * @param[in,out] json   The object being built.
 * @param[in]     name   The member's name, or nullptr in an array.
 * @param[in]     array  Whether to open an array instead of an object.
 */
static void open_nested(struct json *json, const char *name, bool array)
{
    append_name(json, name);
    if (json->depth == 0 || json->depth == JSON_DEPTH_MAX) {
        json->overflow = true;
        return;
    }
    append(json, array ? "[" : "{", 1);
    if (array) {
        json->arrays |= 1u << json->depth;
    } else {
        json->arrays &= ~(1u << json->depth);
    }
    json->depth++;
    json->has_member = false;
}

/**
 * @brief Closes the innermost object or array, which must be of the kind given.
 *
 * @details Closes the innermost level if it is of the kind given and not the outermost object,
 * which json_end() closes; anything else marks the object. It is needed so that a close that
 * doesn't match its open can't make broken JSON. It is used by json_end_object() and
 * json_end_array().
 *
 * @param[in,out] json   The object being built.
 * @param[in]     array  Whether an array is to be closed, instead of an object.
 */
static void close_nested(struct json *json, bool array)
{
    if (json->depth < 2 || in_array(json) != array) {
        json->overflow = true;
        return;
    }
    append(json, array ? "]" : "}", 1);
    json->depth--;
    json->has_member = true;
}

void json_begin(struct json *json)
{
    json->length = 0;
    json->text[0] = '\0';
    json->depth = 1;
    json->arrays = 0;
    json->has_member = false;
    json->overflow = false;
    append(json, "{", 1);
}

void json_add_string(struct json *json, const char *name, const char *value)
{
    append_name(json, name);
    append_quoted(json, value);
}

void json_add_int(struct json *json, const char *name, long long value)
{
    // The longest long long, "-9223372036854775808", fits.
    char number[24];
    const int length = snprintf(number, sizeof number, "%lld", value);
    if (length < 0 || (size_t)length >= sizeof number) {
        json->overflow = true;
        return;
    }
    append_name(json, name);
    append(json, number, (size_t)length);
}

void json_add_bool(struct json *json, const char *name, bool value)
{
    append_name(json, name);
    append_text(json, value ? "true" : "false");
}

void json_add_null(struct json *json, const char *name)
{
    append_name(json, name);
    append_text(json, "null");
}

void json_begin_object(struct json *json, const char *name)
{
    open_nested(json, name, false);
}

void json_end_object(struct json *json)
{
    close_nested(json, false);
}

void json_begin_array(struct json *json, const char *name)
{
    open_nested(json, name, true);
}

void json_end_array(struct json *json)
{
    close_nested(json, true);
}

bool json_end(struct json *json)
{
    if (json->depth != 1) {
        // An object or array is still open, or the object has ended already.
        json->overflow = true;
    }
    append(json, "}", 1);
    json->depth = 0;
    return !json->overflow;
}

// ---- Reading

/**
 * @brief Tells whether the text ends right after the object, apart from at most one line break.
 *
 * @details Skips one line break, if there is one, and checks that the text ends there. It is
 * needed because nothing may follow a record's line but its file's line break, which sysfs_read()
 * removes but another caller may leave there. It is used where the object's closing brace has been
 * read.
 *
 * @param[in] p  The text right after the object.
 *
 * @retval true   Nothing follows but at most one line break.
 * @retval false  Something else follows.
 */
[[nodiscard]] static bool at_end(const char *p)
{
    if (*p == '\n') {
        p++;
    }
    return *p == '\0';
}

/**
 * @brief Returns the value of a hexadecimal digit, lowercase as json.c writes it.
 *
 * @details Accepts 0-9 and a-f only. It is needed to read the escapes the writer makes for
 * control codes: a backslash, u, 00 and two hexadecimal digits. It is used for the last two digits
 * of such an escape.
 *
 * @param[in] c  A character.
 *
 * @return Its value, 0 to 15, or -1 if it is no such digit.
 */
[[nodiscard]] static int hex_digit(char c)
{
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
    }
    return -1;
}

/**
 * @brief Reads a member's name in quotes, of lowercase letters, digits and '_'.
 *
 * @details Reads the name at @p at and moves @p at past its closing quote. A name of any other
 * characters, an empty one, or one too long for @p name is an error. It is needed because member
 * names are egpuctl's own, so anything else means the text isn't one of its records. It is used
 * at the start of every member.
 *
 * @param[in,out] at    Where the name's opening quote is; on success, right after its closing
 *                      quote.
 * @param[out]    name  Receives the name, NUL-terminated.
 *
 * @retval true   The name is in @p name.
 * @retval false  There is no such name at @p at.
 */
[[nodiscard]] static bool read_name(const char **at, char name[static JSON_NAME_SIZE])
{
    const char *p = *at;
    if (*p != '"') {
        return false;
    }
    p++;
    size_t n = 0;
    while ((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_') {
        if (n == JSON_NAME_SIZE - 1) {
            return false;
        }
        name[n++] = *p++;
    }
    name[n] = '\0';
    if (n == 0 || *p != '"') {
        return false;
    }
    *at = p + 1;
    return true;
}

/**
 * @brief Reads the escape that starts with the backslash at @p p, if it is one json.c writes.
 *
 * @details Takes the escapes json.c writes, a backslash and then: a quote, a backslash, n, r or t;
 * u and fffd, the code of U+FFFD, which gives '?' for a byte json.c couldn't keep; or u, 00 and
 * two hexadecimal digits, for the other control codes and DEL. Any other escape is an error, the
 * one for a NUL among them, as it would cut the string short. Taking only the writer's escapes is
 * needed so that a string reads back as it was written, or not at all. It is used for each
 * backslash in a string.
 *
 * @param[in]  p     The backslash.
 * @param[out] byte  Receives the byte the escape stands for.
 *
 * @return Where the next character starts, or nullptr if this is no escape json.c writes.
 */
[[nodiscard]] static const char *read_escape(const char *p, char *byte)
{
    switch (p[1]) {
    case '"':
        *byte = '"';
        return p + 2;
    case '\\':
        *byte = '\\';
        return p + 2;
    case 'n':
        *byte = '\n';
        return p + 2;
    case 'r':
        *byte = '\r';
        return p + 2;
    case 't':
        *byte = '\t';
        return p + 2;
    case 'u':
        break;
    default:
        return nullptr;
    }
    if (strncmp(&p[2], "fffd", 4) == 0) {
        // A byte outside ASCII, which json.c couldn't keep.
        *byte = '?';
        return p + 6;
    }
    const int high = p[2] == '0' && p[3] == '0' ? hex_digit(p[4]) : -1;
    const int low = high >= 0 ? hex_digit(p[5]) : -1;
    const int code = high * 16 + low;
    // json.c writes only control codes and DEL this way, the line break, return and tab as
    // \n, \r and \t; and a NUL would cut the string short.
    if (low < 0 || code == 0 || code == '\n' || code == '\r' || code == '\t' || (code >= 0x20 && code != 0x7f)) {
        return nullptr;
    }
    *byte = (char)code;
    return p + 6;
}

/**
 * @brief Reads a string as json.c writes it: printable ASCII, with escapes.
 *
 * @details Reads from the opening quote at @p at to the closing one, undoing each escape, and
 * moves @p at past it. A control code, DEL or a byte outside ASCII that isn't escaped, an escape
 * json.c doesn't write, a missing closing quote, or a string too long for @p string is an error. It
 * is needed so that a string reads back exactly as it was written, but for its bytes outside ASCII,
 * which json.c couldn't keep. It is used for every string value.
 *
 * @param[in,out] at      Where the opening quote is; on success, right after the closing quote.
 * @param[out]    string  Receives the string, NUL-terminated.
 *
 * @retval true   The string is in @p string.
 * @retval false  There is no such string at @p at.
 */
[[nodiscard]] static bool read_string(const char **at, char string[static JSON_STRING_SIZE])
{
    // After the opening quote.
    const char *p = *at + 1;
    size_t n = 0;
    for (;;) {
        const unsigned char c = (unsigned char)*p;
        if (c == '"') {
            break;
        }
        // json.c escapes control codes and DEL and writes no byte outside ASCII. The text's
        // NUL, where a quote is missing, ends up here too.
        if (c < 0x20 || c >= 0x7f) {
            return false;
        }
        char byte = (char)c;
        if (c == '\\') {
            p = read_escape(p, &byte);
            if (p == nullptr) {
                return false;
            }
        } else {
            p++;
        }
        if (n == JSON_STRING_SIZE - 1) {
            return false;
        }
        string[n++] = byte;
    }
    string[n] = '\0';
    *at = p + 1;
    return true;
}

/**
 * @brief Reads an integer as json.c writes it, "%lld": no leading zeros, no "-0", no fraction.
 *
 * @details Reads an optional minus and decimal digits and moves @p at past them; leading zeros,
 * "-0", and a number outside long long are errors. It counts down from 0, as a negative number
 * has room for LLONG_MIN and a positive one doesn't. It is needed so that a number reads back
 * exactly as it was written, and no overflow can happen while it is read. It is used for every
 * integer value.
 *
 * @param[in,out] at     Where the number starts; on success, right after it.
 * @param[out]    value  Receives the number.
 *
 * @retval true   The number is in @p value.
 * @retval false  There is no such number at @p at.
 */
[[nodiscard]] static bool read_int(const char **at, long long *value)
{
    const char *p = *at;
    const bool negative = *p == '-';
    if (negative) {
        p++;
    }
    if (*p < '0' || *p > '9' || (*p == '0' && (negative || (p[1] >= '0' && p[1] <= '9')))) {
        return false;
    }
    // Counted down from 0, as a negative number has room for LLONG_MIN and a positive one doesn't.
    long long result = 0;
    while (*p >= '0' && *p <= '9') {
        const int digit = *p - '0';
        // Whether result * 10 - digit would be below LLONG_MIN.
        if (result < (LLONG_MIN + digit) / 10) {
            return false;
        }
        result = result * 10 - digit;
        p++;
    }
    if (!negative) {
        // One above LLONG_MAX.
        if (result == LLONG_MIN) {
            return false;
        }
        result = -result;
    }
    *value = result;
    *at = p;
    return true;
}

/**
 * @brief Reads a member's value: a string, an integer, true, false or null.
 *
 * @details Tells the type from the first character, reads the value into @p member and moves
 * @p at past it; any other value, a nested object or array among them, is an error. It is needed
 * because a record is flat: anything nested means the text isn't one of egpuctl's records. It is
 * used for every member, after its name and colon.
 *
 * @param[in,out] at      Where the value starts; on success, right after it.
 * @param[out]    member  Receives the value's type and the value.
 *
 * @retval true   The value is in @p member.
 * @retval false  There is no such value at @p at.
 */
[[nodiscard]] static bool read_value(const char **at, struct json_member *member)
{
    const char *p = *at;
    member->string[0] = '\0';
    member->number = 0;
    member->flag = false;
    bool ok = true;
    if (*p == '"') {
        member->type = JSON_STRING;
        ok = read_string(&p, member->string);
    } else if (*p == '-' || (*p >= '0' && *p <= '9')) {
        member->type = JSON_INT;
        ok = read_int(&p, &member->number);
    } else if (strncmp(p, "true", 4) == 0) {
        member->type = JSON_BOOL;
        member->flag = true;
        p += 4;
    } else if (strncmp(p, "false", 5) == 0) {
        member->type = JSON_BOOL;
        p += 5;
    } else if (strncmp(p, "null", 4) == 0) {
        member->type = JSON_NULL;
        p += 4;
    } else {
        // Nested objects and arrays too.
        return false;
    }
    *at = p;
    return ok;
}

void json_read_begin(struct json_reader *reader, const char *text)
{
    reader->next = text;
    reader->end = JSON_READ_MEMBER;
    if (text[0] != '{') {
        reader->end = JSON_READ_ERROR;
    } else if (text[1] == '}') {
        reader->end = at_end(&text[2]) ? JSON_READ_END : JSON_READ_ERROR;
    } else {
        reader->next = &text[1];
    }
}

enum json_read json_read_member(struct json_reader *reader, struct json_member *member)
{
    if (reader->end != JSON_READ_MEMBER) {
        return reader->end;
    }
    const char *p = reader->next;
    if (!read_name(&p, member->name) || *p != ':') {
        reader->end = JSON_READ_ERROR;
        return reader->end;
    }
    p++;
    if (!read_value(&p, member) || (*p != ',' && *p != '}')) {
        reader->end = JSON_READ_ERROR;
        return reader->end;
    }
    if (*p == '}') {
        // The last member. The next call reports whether the text ended right after it.
        reader->end = at_end(p + 1) ? JSON_READ_END : JSON_READ_ERROR;
    }
    reader->next = p + 1;
    return JSON_READ_MEMBER;
}
