// json.h - one JSON object, built in a fixed-size buffer (C2), for --json's output lines.
//
//   struct json json;
//   json_begin(&json);
//   json_add_string(&json, "event", "info");
//   if (json_end(&json)) ... json.text is {"event":"info"}
//
// Strings are escaped so the line is always valid JSON in plain ASCII. Member names are
// egpuctl's own and are written as they are. When something doesn't fit, the object is
// marked and json_end() fails, so a cut-off line is never printed.

#ifndef EGPUCTL_JSON_H
#define EGPUCTL_JSON_H

#include <stddef.h>

constexpr size_t JSON_SIZE = 16384;

struct json {
    char text[JSON_SIZE];
    size_t length;
    bool has_member;   // the next member needs a comma before it
    bool overflow;     // something didn't fit
};

void json_begin(struct json *json);
void json_add_string(struct json *json, const char *name, const char *value);
void json_add_int(struct json *json, const char *name, long long value);
void json_add_bool(struct json *json, const char *name, bool value);

// Closes the object. False if anything didn't fit; json->text is then not to be used.
[[nodiscard]] bool json_end(struct json *json);

#endif
