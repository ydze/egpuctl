// json.c - JSON in fixed-size buffers. See json.h.

#include "json.h"

#include <limits.h>
#include <stdio.h>
#include <string.h>

// ---- writing

// Appends LENGTH bytes, or marks the object if they don't fit with the terminating NUL.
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

static void append_text(struct json *json, const char *text)
{
    append(json, text, strlen(text));
}

// A JSON string. Quotes, backslashes and control codes are escaped, and every byte outside
// ASCII becomes U+FFFD, so the result is valid JSON and valid UTF-8 whatever VALUE holds.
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

// Whether the innermost object or array that is open is an array
static bool in_array(const struct json *json)
{
    return json->depth > 0 && ((json->arrays >> (json->depth - 1)) & 1u) != 0;
}

// Starts a member: the comma before it if needed, then "name": in an object. NAME must be
// nullptr in an array and a name in an object; anything else marks the object.
static void append_name(struct json *json, const char *name)
{
    if (json->depth == 0 || in_array(json) != (name == nullptr)) {
        json->overflow = true;   // after json_end(), or a name where none goes, or none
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

// Opens an object, or an array if ARRAY, as the member NAME.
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

// Closes the innermost object, or array if ARRAY. It must be one, and not the outermost object,
// which json_end() closes.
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
    char number[24];   // the longest long long, "-9223372036854775808", fits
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
        json->overflow = true;   // an object or array is still open, or it has ended already
    }
    append(json, "}", 1);
    json->depth = 0;
    return !json->overflow;
}

// ---- reading

// After the object: at most one line break, then the end of the text
[[nodiscard]] static bool at_end(const char *p)
{
    if (*p == '\n') {
        p++;
    }
    return *p == '\0';
}

// The value of a lowercase hex digit, as json.c writes them, or -1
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

// "name", of lowercase letters, digits and '_'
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

// The escape after a backslash at P, as json.c writes them, into BYTE. Gives where the next
// character starts, or nullptr.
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
        *byte = '?';   // a byte outside ASCII, which json.c couldn't keep
        return p + 6;
    }
    const int high = p[2] == '0' && p[3] == '0' ? hex_digit(p[4]) : -1;
    const int low = high >= 0 ? hex_digit(p[5]) : -1;
    const int code = high * 16 + low;
    // json.c writes only control codes and DEL this way, the line break, return and tab as
    // \n, \r and \t; and a NUL would cut the string short.
    if (low < 0 || code == 0 || code == '\n' || code == '\r' || code == '\t'
        || (code >= 0x20 && code != 0x7f)) {
        return nullptr;
    }
    *byte = (char)code;
    return p + 6;
}

// A string as json.c writes it: printable ASCII, with quotes, backslashes and control codes
// escaped
[[nodiscard]] static bool read_string(const char **at, char string[static JSON_STRING_SIZE])
{
    const char *p = *at + 1;   // after the opening quote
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

// An integer as json.c writes it, "%lld": no leading zeros, no "-0", no fraction or exponent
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
    // Counted down from 0, as a negative number has room for LLONG_MIN
    long long result = 0;
    while (*p >= '0' && *p <= '9') {
        const int digit = *p - '0';
        if (result < (LLONG_MIN + digit) / 10) {
            return false;   // result * 10 - digit would be below LLONG_MIN
        }
        result = result * 10 - digit;
        p++;
    }
    if (!negative) {
        if (result == LLONG_MIN) {
            return false;   // one above LLONG_MAX
        }
        result = -result;
    }
    *value = result;
    *at = p;
    return true;
}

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
        return false;   // nested objects and arrays too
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
