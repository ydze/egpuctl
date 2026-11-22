// json.c - one JSON object in a fixed-size buffer. See json.h.

#include "json.h"

#include <stdio.h>
#include <string.h>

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

// "name": with the comma before it if needed
static void append_name(struct json *json, const char *name)
{
    if (json->has_member) {
        append(json, ",", 1);
    }
    json->has_member = true;
    append(json, "\"", 1);
    append_text(json, name);
    append(json, "\":", 2);
}

void json_begin(struct json *json)
{
    json->length = 0;
    json->text[0] = '\0';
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

bool json_end(struct json *json)
{
    append(json, "}", 1);
    return !json->overflow;
}
