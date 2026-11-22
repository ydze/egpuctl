// json.h - JSON in fixed-size buffers (C2): one object built for --json's output lines, and one
// flat object read back, the lock record.
//
//   struct json json;
//   json_begin(&json);
//   json_add_string(&json, "event", "info");
//   json_begin_array(&json, "path");
//   json_add_string(&json, nullptr, "0000:03:00.0");   // in an array, values have no names
//   json_end_array(&json);
//   if (json_end(&json)) ... json.text is {"event":"info","path":["0000:03:00.0"]}
//
// Strings are escaped so the line is always valid JSON in plain ASCII. Member names are
// egpuctl's own and are written as they are. When something doesn't fit, or a member is added
// where it can't go, the object is marked and json_end() fails, so a broken line is never
// printed.

#ifndef EGPUCTL_JSON_H
#define EGPUCTL_JSON_H

#include <stddef.h>

constexpr size_t JSON_SIZE = 16384;

// How deep objects and arrays nest, the outermost object included
constexpr unsigned JSON_DEPTH_MAX = 8;

struct json {
    char text[JSON_SIZE];
    size_t length;
    unsigned depth;    // objects and arrays open, the outermost object included
    unsigned arrays;   // bit N set: the one open at depth N + 1 is an array
    bool has_member;   // the next member needs a comma before it
    bool overflow;     // something didn't fit, or went where it can't
};

void json_begin(struct json *json);

// NAME is the member's name; in an array, where values have no names, it is nullptr.
void json_add_string(struct json *json, const char *name, const char *value);
void json_add_int(struct json *json, const char *name, long long value);
void json_add_bool(struct json *json, const char *name, bool value);
void json_add_null(struct json *json, const char *name);
void json_begin_object(struct json *json, const char *name);
void json_end_object(struct json *json);
void json_begin_array(struct json *json, const char *name);
void json_end_array(struct json *json);

// Closes the object. False if anything didn't fit or went where it can't, or an object or
// array is still open; json->text is then not to be used.
[[nodiscard]] bool json_end(struct json *json);

// ---- reading one flat object, as json.c writes one: no white space, nothing nested, and
// values that are strings, integers, true, false or null. Anything else is an error.

// The longest member name and string value kept, each with its NUL. Longer is an error (C2).
constexpr size_t JSON_NAME_SIZE = 32;
constexpr size_t JSON_STRING_SIZE = 2048;

enum json_type {
    JSON_STRING,
    JSON_INT,
    JSON_BOOL,
    JSON_NULL,
};

struct json_member {
    char name[JSON_NAME_SIZE];
    enum json_type type;
    char string[JSON_STRING_SIZE];   // JSON_STRING: the value, with json.c's escapes undone.
                                     // The one for U+FFFD, which json.c writes for a byte
                                     // outside ASCII, gives '?'.
    long long number;                // JSON_INT
    bool flag;                       // JSON_BOOL
};

enum json_read {
    JSON_READ_MEMBER,   // the next member is in MEMBER
    JSON_READ_END,      // the object has ended, and the text with it
    JSON_READ_ERROR,    // the text isn't such an object
};

struct json_reader {
    const char *next;    // where the next member, or the end of the object, starts
    enum json_read end;  // JSON_READ_MEMBER while there may be more; otherwise how it ended
};

// Starts reading TEXT: one object, as json.c writes it, then at most one line break.
void json_read_begin(struct json_reader *reader, const char *text);

// The object's next member, into MEMBER. Once the end or an error is reached, it is returned
// again on every call. Only a text that reached JSON_READ_END is such an object: until then, a
// member may come from a text that turns out to be broken further on. Names are checked only
// for their form: lowercase letters, digits and '_'. Whether one comes twice is for the caller
// to judge.
[[nodiscard]] enum json_read json_read_member(struct json_reader *reader,
                                              struct json_member *member);

#endif
