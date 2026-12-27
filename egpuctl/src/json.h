/**
 * @file json.h
 * @brief JSON in fixed-size buffers (C2): objects built for the output and the records, and one
 * flat object read back.
 *
 * @details Builds one JSON object at a time in a fixed buffer, member by member, with nested
 * objects and arrays, and reads back a flat object of the kind it writes. Strings are escaped, so
 * that the line is always valid JSON in plain ASCII; member names are egpuctl's own and are written
 * as they are. When something doesn't fit, or a member is added where it can't go, the object is
 * marked and json_end() fails, so that a broken line is never printed. A writer of its own is
 * needed because egpuctl links no JSON library and every buffer must have a fixed size; the
 * reader takes only the form the writer writes, so that a text of any other form, such as a record
 * cut short, is an error. It is used for every line --json prints, and whenever a lock record or a
 * clock record is written or read.
 *
 * @par Example
 * Building {"event":"info","path":["0000:03:00.0"]}, where the value in the array has no name:
 * @code
 *   struct json json;
 *   json_begin(&json);
 *   json_add_string(&json, "event", "info");
 *   json_begin_array(&json, "path");
 *   json_add_string(&json, nullptr, "0000:03:00.0");
 *   json_end_array(&json);
 *   if (json_end(&json)) {
 *       // json.text holds the object.
 *   }
 * @endcode
 *
 * @see json.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_JSON_H
#define EGPUCTL_JSON_H

#include <stddef.h>

/** @brief Size of the buffer an object is built in, its NUL included. */
constexpr size_t JSON_SIZE = 16384;

/** @brief How deep objects and arrays nest at most, the outermost object included. */
constexpr unsigned JSON_DEPTH_MAX = 8;

/** @brief A JSON object being built, and how far it has got. */
struct json {
    /** The object so far, NUL-terminated. */
    char text[JSON_SIZE];
    /** Its length, without the NUL. */
    size_t length;
    /** Objects and arrays open, the outermost object included; 0 once json_end() closed it. */
    unsigned depth;
    /** Bit N set: what is open at depth N + 1 is an array. */
    unsigned arrays;
    /** Whether the next member needs a comma before it. */
    bool has_member;
    /** Something didn't fit, or went where it can't go: json_end() fails. */
    bool overflow;
};

/**
 * @brief Begins a new object in @p json.
 *
 * @details Empties @p json and opens its outermost object. It is needed because a struct json is
 * reused from one line to the next. It is used at the start of every JSON line and every record.
 *
 * @param[out] json  The object to begin.
 */
void json_begin(struct json *json);

/**
 * @brief Adds a string member, or a string value in an array.
 *
 * @details Adds the name, if any, and @p value in quotes, with quotes, backslashes and control
 * codes escaped and every byte outside ASCII as U+FFFD. Escaping is needed because a value can
 * hold anything, such as a driver's name or a message, and the line must stay valid JSON. It is
 * used for every text in a line or a record.
 *
 * @param[in,out] json   The object being built.
 * @param[in]     name   The member's name; nullptr in an array, where values have no names.
 * @param[in]     value  NUL-terminated text.
 */
void json_add_string(struct json *json, const char *name, const char *value);

/**
 * @brief Adds an integer member, or an integer value in an array.
 *
 * @details Adds the name, if any, and @p value in decimal, as "%lld" writes it. It is needed for
 * numbers such as a step's number, a link's speed or a time. It is used whenever a line or a
 * record holds a number.
 *
 * @param[in,out] json   The object being built.
 * @param[in]     name   The member's name; nullptr in an array.
 * @param[in]     value  The number.
 */
void json_add_int(struct json *json, const char *name, long long value);

/**
 * @brief Adds a member that is true or false, or such a value in an array.
 *
 * @details Adds the name, if any, and true or false. It is needed for what is either so or not,
 * such as a result's "ok". It is used whenever a line or a record holds a yes or no.
 *
 * @param[in,out] json   The object being built.
 * @param[in]     name   The member's name; nullptr in an array.
 * @param[in]     value  The value.
 */
void json_add_bool(struct json *json, const char *name, bool value);

/**
 * @brief Adds a member that is null, or null in an array.
 *
 * @details Adds the name, if any, and null. It is needed for a value that couldn't be read, or
 * that doesn't apply, such as GEN for an unlock: an empty value would say something else. It is
 * used where status reports such a value.
 *
 * @param[in,out] json  The object being built.
 * @param[in]     name  The member's name; nullptr in an array.
 */
void json_add_null(struct json *json, const char *name);

/**
 * @brief Opens a nested object, as a member or as a value in an array.
 *
 * @details Adds the name, if any, and opens the object; json_end_object() closes it. It is needed
 * for data that has parts, such as the lock, the link and each port in status. It is used where
 * a line groups members, up to JSON_DEPTH_MAX deep.
 *
 * @param[in,out] json  The object being built.
 * @param[in]     name  The member's name; nullptr in an array.
 */
void json_begin_object(struct json *json, const char *name);

/**
 * @brief Closes the nested object json_begin_object() opened.
 *
 * @details Closes the innermost level, which must be a nested object, not an array and not the
 * outermost object; anything else marks @p json. It is needed to end a nested object. It is used
 * once its members are added.
 *
 * @param[in,out] json  The object being built.
 */
void json_end_object(struct json *json);

/**
 * @brief Opens an array, as a member or as a value in another array.
 *
 * @details Adds the name, if any, and opens the array; json_end_array() closes it. Values in an
 * array have no names. It is needed for lists, such as the PCI path from the GPU up to the root
 * port. It is used where a line holds a list, up to JSON_DEPTH_MAX deep.
 *
 * @param[in,out] json  The object being built.
 * @param[in]     name  The member's name; nullptr in an array.
 */
void json_begin_array(struct json *json, const char *name);

/**
 * @brief Closes the array json_begin_array() opened.
 *
 * @details Closes the innermost level, which must be an array; anything else marks @p json. It is
 * needed to end a list. It is used once its values are added.
 *
 * @param[in,out] json  The object being built.
 */
void json_end_array(struct json *json);

/**
 * @brief Closes the outermost object, and tells whether the object is whole.
 *
 * @details Closes the object and reports whether everything fit and went where it can go, and
 * nothing is left open. It is needed so that a broken line is never printed or written: the
 * caller prints or writes json->text only when it returns true. It is used at the end of every
 * line and every record.
 *
 * @param[in,out] json  The object being built.
 *
 * @retval true   json->text holds the whole object.
 * @retval false  Something didn't fit or went where it can't go, or an object or array is still
 *                open; json->text is not to be used.
 */
[[nodiscard]] bool json_end(struct json *json);

// ---- Reading: one flat object, as json.c writes one

/** @brief Size of the longest member name kept, with its NUL; a longer one is an error (C2). */
constexpr size_t JSON_NAME_SIZE = 32;

/** @brief Size of the longest string value kept, with its NUL; a longer one is an error (C2). */
constexpr size_t JSON_STRING_SIZE = 2048;

/** @brief The type of a member's value, as json_read_member() found it. */
enum json_type {
    /** A string. */
    JSON_STRING,
    /** An integer. */
    JSON_INT,
    /** true or false. */
    JSON_BOOL,
    /** null. */
    JSON_NULL,
};

/** @brief One member of a flat object, as json_read_member() read it. */
struct json_member {
    /** Its name. */
    char name[JSON_NAME_SIZE];
    /** The type of its value. */
    enum json_type type;
    /**
     * For JSON_STRING: the value, with json.c's escapes undone. The escape for U+FFFD, which
     * json.c writes for a byte outside ASCII, gives '?'.
     */
    char string[JSON_STRING_SIZE];
    /** For JSON_INT: the value. */
    long long number;
    /** For JSON_BOOL: the value. */
    bool flag;
};

/** @brief What json_read_member() found. */
enum json_read {
    /** The next member, now in the member given. */
    JSON_READ_MEMBER,
    /** The end of the object, and of the text with it. */
    JSON_READ_END,
    /** The text isn't such an object. */
    JSON_READ_ERROR,
};

/** @brief A flat object being read, and where the reading has got to. */
struct json_reader {
    /** Where the next member starts, while there may be more; of no use once the reading ended. */
    const char *next;
    /** JSON_READ_MEMBER while there may be more members; otherwise how the reading ended. */
    enum json_read end;
};

/**
 * @brief Starts reading @p text as one flat object, as json.c writes one.
 *
 * @details Checks that @p text opens an object and gets @p reader ready for json_read_member().
 * The object must be as json.c writes it: no white space, nothing nested, and values that are
 * strings, integers, true, false or null; after it, at most one line break. It is needed to read
 * back a record egpuctl wrote. It is used whenever a lock record or a clock record is read.
 *
 * @param[out] reader  Receives where the reading starts.
 * @param[in]  text    NUL-terminated text to read.
 */
void json_read_begin(struct json_reader *reader, const char *text);

/**
 * @brief Reads the object's next member into @p member.
 *
 * @details Reads a name, of lowercase letters, digits and '_', and its value. Once the end or an
 * error is reached, it is returned again on every call. Only a text that reached JSON_READ_END is
 * such an object: until then, a member may come from a text that turns out to be broken further
 * on. It is needed to read a record member by member, so that the caller can check each one. It
 * is used in a loop after json_read_begin(), until it no longer returns JSON_READ_MEMBER.
 *
 * @param[in,out] reader  The object being read.
 * @param[out]    member  Receives the member.
 *
 * @retval JSON_READ_MEMBER  The next member is in @p member.
 * @retval JSON_READ_END     The object and the text have ended.
 * @retval JSON_READ_ERROR   The text isn't such an object.
 *
 * @note Whether a name comes twice is for the caller to judge.
 */
[[nodiscard]] enum json_read json_read_member(struct json_reader *reader, struct json_member *member);

#endif
