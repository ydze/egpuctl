// fuzz_json.c - fuzzes json.c, the reader and the writer.
//
// The reader: the input as text, read as one flat object. A member it gives has a name of the
// form json.h names and a string of bytes 0x01 to 0x7f. If the object reads to its end, the
// writer writes its members back, and they must read back the same; and since json.c's escapes
// are the only ones the reader takes, the writer must give the input back byte for byte, without
// its line break, unless it held json.c's escape for a byte outside ASCII (U+FFFD), which reads
// as '?'.
//
// The writer: the input as a list of things to add, strings and numbers of its bytes, objects and
// arrays, some where they can't go. A model written here builds the line they must give, with
// escapes of its own. json_end() must succeed exactly when the model's line is valid and fits
// JSON_SIZE, and then give it byte for byte. A flat object it wrote must read back as written,
// each byte outside ASCII as '?', unless a string is longer than the reader keeps.

#include "fuzz.h"
#include "json.h"

static struct json json;   // static: it's 16 KB
static struct json_member member;
static struct json_member other;

// ---- the reader

[[nodiscard]] static bool same_member(const struct json_member *a, const struct json_member *b)
{
    if (strcmp(a->name, b->name) != 0 || a->type != b->type) {
        return false;
    }
    switch (a->type) {
    case JSON_STRING:
        return strcmp(a->string, b->string) == 0;
    case JSON_INT:
        return a->number == b->number;
    case JSON_BOOL:
        return a->flag == b->flag;
    case JSON_NULL:
        return true;
    }
    return false;
}

static void check_form(const struct json_member *m)
{
    const size_t name = strnlen(m->name, JSON_NAME_SIZE);
    FUZZ_CHECK(name > 0 && name < JSON_NAME_SIZE
               && strspn(m->name, "abcdefghijklmnopqrstuvwxyz0123456789_") == name);
    const size_t string = strnlen(m->string, JSON_STRING_SIZE);
    FUZZ_CHECK(string < JSON_STRING_SIZE && (m->type == JSON_STRING || string == 0));
    for (size_t i = 0; i < string; i++) {
        FUZZ_CHECK((unsigned char)m->string[i] <= 0x7f);
    }
}

static void add_member(struct json *out, const struct json_member *m)
{
    switch (m->type) {
    case JSON_STRING:
        json_add_string(out, m->name, m->string);
        break;
    case JSON_INT:
        json_add_int(out, m->name, m->number);
        break;
    case JSON_BOOL:
        json_add_bool(out, m->name, m->flag);
        break;
    case JSON_NULL:
        json_add_null(out, m->name);
        break;
    }
}

static void check_reader(const char *text)
{
    struct json_reader reader;
    json_read_begin(&reader, text);
    json_begin(&json);
    enum json_read got = JSON_READ_MEMBER;
    while ((got = json_read_member(&reader, &member)) == JSON_READ_MEMBER) {
        check_form(&member);
        add_member(&json, &member);
    }
    FUZZ_CHECK(json_read_member(&reader, &member) == got);   // once ended, it stays so
    if (got != JSON_READ_END || !json_end(&json)) {
        return;   // not such an object, or written back it doesn't fit JSON_SIZE
    }

    // What the writer wrote reads back as the input did, member by member
    struct json_reader first;
    struct json_reader second;
    json_read_begin(&first, text);
    json_read_begin(&second, json.text);
    for (;;) {
        const enum json_read a = json_read_member(&first, &member);
        const enum json_read b = json_read_member(&second, &other);
        FUZZ_CHECK(a == b);
        if (a != JSON_READ_MEMBER) {
            break;
        }
        FUZZ_CHECK(same_member(&member, &other));
    }
    if (strstr(text, "ufffd") == nullptr) {
        size_t length = strlen(text);
        length -= length > 0 && text[length - 1] == '\n' ? 1 : 0;
        FUZZ_CHECK(json.length == length && memcmp(json.text, text, length) == 0);
    }
}

// ---- the writer

// The line the writer must give, built with escapes of its own. It keeps counting what doesn't
// fit, so it knows the length a line would have.
static struct {
    char text[2 * JSON_SIZE];
    size_t length;
    bool valid;            // nothing went where it can't
    unsigned depth;        // as json.h counts it: the outermost object is 1
    bool array[JSON_DEPTH_MAX + 1];   // array[N]: the one open at depth N is an array
    bool has_member;
    bool nested;           // an object or array was opened in it
} model;

static void put(const char *bytes, size_t length)
{
    if (model.length <= sizeof model.text && length <= sizeof model.text - model.length) {
        memcpy(&model.text[model.length], bytes, length);
    }
    model.length += length;
}

static void put_text(const char *text)
{
    put(text, strlen(text));
}

static void put_string(const char *value)
{
    put_text("\"");
    for (const unsigned char *p = (const unsigned char *)value; *p != '\0'; p++) {
        char escaped[8] = { (char)*p };
        switch (*p) {
        case '"':
            put_text("\\\"");
            break;
        case '\\':
            put_text("\\\\");
            break;
        case '\n':
            put_text("\\n");
            break;
        case '\r':
            put_text("\\r");
            break;
        case '\t':
            put_text("\\t");
            break;
        default:
            if (*p >= 0x80) {
                put_text("\\ufffd");
            } else if (*p < 0x20 || *p == 0x7f) {
                (void)snprintf(escaped, sizeof escaped, "\\u%04x", *p);
                put_text(escaped);
            } else {
                put(escaped, 1);
            }
            break;
        }
    }
    put_text("\"");
}

// A member starts: in an object it has a NAME, in an array none
static void put_name(const char *name)
{
    if (model.depth == 0 || model.array[model.depth] != (name == nullptr)) {
        model.valid = false;
        return;
    }
    if (model.has_member) {
        put_text(",");
    }
    model.has_member = true;
    if (name != nullptr) {
        put_text("\"");
        put_text(name);
        put_text("\":");
    }
}

static void model_open(const char *name, bool array)
{
    put_name(name);
    if (model.depth == 0 || model.depth == JSON_DEPTH_MAX) {
        model.valid = false;
        return;
    }
    put_text(array ? "[" : "{");
    model.depth++;
    model.array[model.depth] = array;
    model.has_member = false;
    model.nested = true;
}

static void model_close(bool array)
{
    if (model.depth < 2 || model.array[model.depth] != array) {
        model.valid = false;
        return;
    }
    put_text(array ? "]" : "}");
    model.depth--;
    model.has_member = true;
}

// One thing to add, as the input gives it
struct op {
    const char *name;   // nullptr: none
    char *string;
    long long number;
    unsigned kind;      // see check_writer()
    bool flag;
};

// Member names json.c is given: egpuctl's own, of lowercase letters, digits and '_'; and none
static const char *const names[] = {
    nullptr, "v", "event", "text", "ok", "port_lnkctl2", "a", "x_1",
};

// The ops in DATA: each a byte, the low 3 bits its kind and the next 3 its name, then what it
// adds: a string of the next N bytes (N one byte, or two if bit 6 is set), NUL bytes left out; a
// number of the next 8 bytes; a flag of bit 7
[[nodiscard]] static size_t read_ops(const uint8_t *data, size_t size, struct op *ops, size_t max)
{
    size_t count = 0;
    size_t pos = 0;
    while (pos < size && count < max) {
        const unsigned byte = data[pos++];
        struct op *op = &ops[count++];
        *op = (struct op){ .kind = byte & 7u, .name = names[(byte >> 3u) & 7u],
                           .flag = (byte & 0x80u) != 0 };
        if (op->kind == 0) {
            size_t length = pos < size ? data[pos++] : 0;
            if ((byte & 0x40u) != 0 && pos < size) {
                length = length << 8u | (size_t)data[pos++];
            }
            length = length < size - pos ? length : size - pos;
            op->string = fuzz_string(&data[pos], length);
            size_t kept = 0;
            for (size_t i = 0; i < length; i++) {
                if (data[pos + i] != '\0') {
                    op->string[kept++] = (char)data[pos + i];
                }
            }
            op->string[kept] = '\0';
            pos += length;
        } else if (op->kind == 1) {
            uint8_t bytes[8] = {};
            for (size_t i = 0; i < 8 && pos < size; i++) {
                bytes[i] = data[pos++];
            }
            memcpy(&op->number, bytes, sizeof op->number);
        }
    }
    return count;
}

static void check_writer(const uint8_t *data, size_t size)
{
    static struct op ops[256];
    const size_t count = read_ops(data, size, ops, sizeof ops / sizeof ops[0]);

    json_begin(&json);
    model.length = 0;
    model.valid = true;
    model.depth = 1;
    model.array[1] = false;
    model.has_member = false;
    model.nested = false;
    put_text("{");
    bool long_string = false;   // one the reader doesn't keep
    for (size_t i = 0; i < count; i++) {
        const struct op *op = &ops[i];
        char number[24];
        switch (op->kind) {
        case 0:
            json_add_string(&json, op->name, op->string);
            put_name(op->name);
            put_string(op->string);
            long_string = long_string || strlen(op->string) >= JSON_STRING_SIZE;
            break;
        case 1:
            json_add_int(&json, op->name, op->number);
            put_name(op->name);
            (void)snprintf(number, sizeof number, "%lld", op->number);
            put_text(number);
            break;
        case 2:
            json_add_bool(&json, op->name, op->flag);
            put_name(op->name);
            put_text(op->flag ? "true" : "false");
            break;
        case 3:
            json_add_null(&json, op->name);
            put_name(op->name);
            put_text("null");
            break;
        case 4:
            json_begin_object(&json, op->name);
            model_open(op->name, false);
            break;
        case 5:
            json_end_object(&json);
            model_close(false);
            break;
        case 6:
            json_begin_array(&json, op->name);
            model_open(op->name, true);
            break;
        default:
            json_end_array(&json);
            model_close(true);
            break;
        }
    }
    model.valid = model.valid && model.depth == 1;
    put_text("}");
    const bool fits = model.length < JSON_SIZE;
    FUZZ_CHECK(json_end(&json) == (model.valid && fits));
    if (model.valid && fits) {
        FUZZ_CHECK(json.length == model.length && memcmp(json.text, model.text, model.length) == 0
                   && json.text[json.length] == '\0');
    }

    // A flat object reads back as written
    if (model.valid && fits && !model.nested) {
        struct json_reader reader;
        json_read_begin(&reader, json.text);
        for (size_t i = 0; i < count; i++) {
            const struct op *op = &ops[i];
            const enum json_read got = json_read_member(&reader, &member);
            if (long_string && got == JSON_READ_ERROR) {
                break;   // at a string longer than the reader keeps
            }
            FUZZ_CHECK(got == JSON_READ_MEMBER && strcmp(member.name, op->name) == 0);
            switch (op->kind) {
            case 0:
                FUZZ_CHECK(member.type == JSON_STRING);
                for (size_t c = 0;; c++) {
                    const unsigned char written = (unsigned char)op->string[c];
                    const unsigned char read = (unsigned char)member.string[c];
                    FUZZ_CHECK(read == (written >= 0x80 ? '?' : written));
                    if (written == '\0') {
                        break;
                    }
                }
                break;
            case 1:
                FUZZ_CHECK(member.type == JSON_INT && member.number == op->number);
                break;
            case 2:
                FUZZ_CHECK(member.type == JSON_BOOL && member.flag == op->flag);
                break;
            default:
                FUZZ_CHECK(member.type == JSON_NULL);
                break;
            }
        }
        if (!long_string) {
            FUZZ_CHECK(json_read_member(&reader, &member) == JSON_READ_END);
        }
    }

    for (size_t i = 0; i < count; i++) {
        free(ops[i].string);
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    check_reader(text);
    free(text);
    check_writer(data, size);
    return 0;
}
