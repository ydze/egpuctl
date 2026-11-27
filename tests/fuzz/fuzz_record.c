// fuzz_record.c - fuzzes the lock record (record.c): record_parse() and record_format().
//
// First the input as a record's line. One record_parse() refuses leaves the record empty, every
// member of it to the last byte of each array; one it takes keeps every rule of the format
// (record.h, State file in docs/DESIGN.md), and record_format() writes it as a line that reads
// back the same. Then the input as the members of a record run could write, as run fills them:
// record_format() must write every such record, and record_parse() read it back as written, with
// each control code of its text but the line break, and each byte outside ASCII, as '?'.

#include <limits.h>

#include "fuzz.h"
#include "record.h"

static struct record record;   // static: each is over 2 KB
static struct record again;
static struct json json;

[[nodiscard]] static bool all_zero(const void *bytes, size_t size)
{
    const unsigned char *p = bytes;
    for (size_t i = 0; i < size; i++) {
        if (p[i] != 0) {
            return false;
        }
    }
    return true;
}

[[nodiscard]] static bool is_empty(const struct record *r)
{
    return all_zero(r->version, sizeof r->version) && r->time == 0 && r->uptime == 0
           && !r->has_gpu && all_zero(r->gpu, sizeof r->gpu) && r->inode == 0
           && all_zero(r->port, sizeof r->port) && r->gen == 0
           && all_zero(r->clocks, sizeof r->clocks) && !r->ok
           && all_zero(r->code, sizeof r->code) && all_zero(r->text, sizeof r->text)
           && !r->has_lnkctl2 && r->port_lnkctl2 == 0 && r->gpu_lnkctl2 == 0;
}

[[nodiscard]] static bool same(const struct record *a, const struct record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime
           && a->has_gpu == b->has_gpu && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode
           && strcmp(a->port, b->port) == 0 && a->gen == b->gen
           && strcmp(a->clocks, b->clocks) == 0 && a->ok == b->ok
           && strcmp(a->code, b->code) == 0 && strcmp(a->text, b->text) == 0
           && a->has_lnkctl2 == b->has_lnkctl2 && a->port_lnkctl2 == b->port_lnkctl2
           && a->gpu_lnkctl2 == b->gpu_lnkctl2;
}

// A word of SIZE bytes at most, with its NUL, of the characters in ALLOWED
[[nodiscard]] static bool is_word(const char *word, size_t size, const char *allowed)
{
    const size_t length = strnlen(word, size);
    return length > 0 && length < size && strspn(word, allowed) == length;
}

// The rules of the format, each checked here again
static void check_rules(const struct record *r)
{
    static const char printable[] =
        " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`"
        "abcdefghijklmnopqrstuvwxyz{|}~";
    FUZZ_CHECK(is_word(r->version, sizeof r->version, printable));
    FUZZ_CHECK(r->time >= 0 && r->uptime >= 0);
    if (r->has_gpu) {
        FUZZ_CHECK(fuzz_is_pci_address(r->gpu) && fuzz_is_pci_address(r->port) && r->inode >= 0);
    } else {
        FUZZ_CHECK(r->gpu[0] == '\0' && r->port[0] == '\0' && r->inode == 0);
    }
    FUZZ_CHECK(r->gen >= 1 && r->gen <= 4);
    FUZZ_CHECK(strcmp(r->clocks, "low") == 0 || strcmp(r->clocks, "p0") == 0
               || strcmp(r->clocks, "none") == 0);
    FUZZ_CHECK(is_word(r->code, sizeof r->code, "abcdefghijklmnopqrstuvwxyz-"));
    FUZZ_CHECK(r->ok == (strcmp(r->code, "done") == 0));
    const size_t text = strnlen(r->text, sizeof r->text);
    FUZZ_CHECK(text < sizeof r->text);
    for (size_t i = 0; i < text; i++) {
        FUZZ_CHECK(r->text[i] == '\n' || (r->text[i] >= 0x20 && r->text[i] <= 0x7e));
    }
    FUZZ_CHECK(!r->has_lnkctl2 || r->has_gpu);
    FUZZ_CHECK(!r->ok || r->has_lnkctl2);
    if (r->has_lnkctl2) {
        FUZZ_CHECK(r->port_lnkctl2 <= UINT16_MAX && r->gpu_lnkctl2 <= UINT16_MAX);
    } else {
        FUZZ_CHECK(r->port_lnkctl2 == 0 && r->gpu_lnkctl2 == 0);
    }
}

static void check_parse(const char *text)
{
    memset(&record, 'Z', sizeof record);   // garbage, so what it doesn't set shows
    if (!record_parse(text, &record)) {
        FUZZ_CHECK(is_empty(&record));
        return;
    }
    check_rules(&record);
    FUZZ_CHECK(record_format(&record, &json));
    memset(&again, 'Z', sizeof again);
    FUZZ_CHECK(record_parse(json.text, &again) && same(&record, &again));
}

// ---- a record as run writes one, from the input's bytes

struct bytes {
    const uint8_t *data;
    size_t size;
    size_t pos;
};

[[nodiscard]] static uint8_t next_byte(struct bytes *in)
{
    return in->pos < in->size ? in->data[in->pos++] : 0;
}

// The next COUNT bytes as a number, the first one highest
[[nodiscard]] static unsigned long long next_bytes(struct bytes *in, size_t count)
{
    unsigned long long n = 0;
    for (size_t i = 0; i < count; i++) {
        n = n << 8u | (unsigned long long)next_byte(in);
    }
    return n;
}

[[nodiscard]] static long long next_number(struct bytes *in)
{
    return (long long)(next_bytes(in, 8) & LLONG_MAX);   // never negative, as time, uptime and
                                                         // an inode are
}

static void set_word(char *to, size_t size, const char *word)
{
    (void)snprintf(to, size, "%s", word);
}

static void next_word(struct bytes *in, char *word, size_t size, const char *allowed)
{
    const size_t length = 1 + next_byte(in) % (size - 1);
    const size_t choices = strlen(allowed);
    for (size_t i = 0; i < length; i++) {
        word[i] = allowed[next_byte(in) % choices];
    }
    word[length] = '\0';
}

static void next_address(struct bytes *in, char address[static PCI_ADDRESS_SIZE])
{
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < PCI_ADDRESS_SIZE - 1; i++) {
        if (i == 4 || i == 7) {
            address[i] = ':';
        } else if (i == 10) {
            address[i] = '.';
        } else {
            address[i] = hex[next_byte(in) % (i == 11 ? 8u : 16u)];
        }
    }
    address[PCI_ADDRESS_SIZE - 1] = '\0';
}

static void check_written(const uint8_t *data, size_t size)
{
    static const char *const clocks[] = { "none", "low", "p0" };
    struct bytes in = { .data = data, .size = size };
    record = (struct record){};
    next_word(&in, record.version, sizeof record.version,
              "0123456789.-abcdefghijklmnopqrstuvwxyz+~ ()");
    record.time = next_number(&in);
    record.uptime = next_number(&in);
    const unsigned flags = next_byte(&in);
    record.has_gpu = (flags & 1u) != 0;
    record.has_lnkctl2 = record.has_gpu && (flags & 2u) != 0;
    record.ok = record.has_lnkctl2 && (flags & 4u) != 0;
    if (record.has_gpu) {
        next_address(&in, record.gpu);
        record.inode = next_number(&in);
        next_address(&in, record.port);
    }
    record.gen = 1 + next_byte(&in) % 4u;
    set_word(record.clocks, sizeof record.clocks, clocks[next_byte(&in) % 3]);
    if (record.ok) {
        set_word(record.code, sizeof record.code, "done");
    } else {
        next_word(&in, record.code, sizeof record.code, "abcdefghijklmnopqrstuvwxyz-");
        if (strcmp(record.code, "done") == 0) {
            set_word(record.code, sizeof record.code, "done-not");
        }
    }
    if (record.has_lnkctl2) {
        record.port_lnkctl2 = (uint32_t)next_bytes(&in, 2);
        record.gpu_lnkctl2 = (uint32_t)next_bytes(&in, 2);
    }
    // The text: the rest of the input, its NUL bytes left out
    size_t length = 0;
    while (in.pos < in.size && length < sizeof record.text - 1) {
        const uint8_t byte = next_byte(&in);
        if (byte != '\0') {
            record.text[length++] = (char)byte;
        }
    }

    FUZZ_CHECK(record_format(&record, &json));
    memset(&again, 'Z', sizeof again);
    FUZZ_CHECK(record_parse(json.text, &again));
    for (size_t i = 0; i < length; i++) {
        const unsigned char c = (unsigned char)record.text[i];
        record.text[i] = c == '\n' || (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
    }
    FUZZ_CHECK(same(&record, &again));
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    check_parse(text);
    free(text);
    check_written(data, size);
    return 0;
}
