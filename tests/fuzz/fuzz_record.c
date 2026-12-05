// fuzz_record.c - fuzzes the lock record and the clock record (record.c): record_parse() and
// record_format(), and since step 19 clock_record_parse() and clock_record_format(); since step
// 20 with link --unlock's record, which has "action" in place of gen and clocks.
//
// For each, first the input as a record's line. One the parser refuses leaves the record empty,
// every member of it to the last byte of each array; one it takes keeps every rule of the format
// (record.h, State file in docs/interface.md), and the formatter writes it as a line that reads
// back the same. Then the input as the members of a record that link, or clock, could write, as
// it fills them: the formatter must write every such record, and the parser read it back as
// written, with each control code of its text but the line break, and each byte outside ASCII,
// as '?'.

#include <limits.h>

#include "fuzz.h"
#include "nvidia.h"   // NVIDIA_CLOCK_MAX
#include "record.h"

static struct record record;   // static: each is over 2 KB
static struct record again;
static struct clock_record clock_record;
static struct clock_record clock_again;
static struct json json;

static const char printable[] =
    " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`"
    "abcdefghijklmnopqrstuvwxyz{|}~";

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
           && all_zero(r->port, sizeof r->port) && !r->unlock && r->gen == 0
           && all_zero(r->clocks, sizeof r->clocks) && !r->ok
           && all_zero(r->code, sizeof r->code) && all_zero(r->text, sizeof r->text)
           && !r->has_lnkctl2 && r->port_lnkctl2 == 0 && r->gpu_lnkctl2 == 0;
}

[[nodiscard]] static bool same(const struct record *a, const struct record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime
           && a->has_gpu == b->has_gpu && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode
           && strcmp(a->port, b->port) == 0 && a->unlock == b->unlock && a->gen == b->gen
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

// A text as the records keep it: shorter than SIZE, with no control code but the line break
static void check_text(const char *text, size_t size)
{
    const size_t length = strnlen(text, size);
    FUZZ_CHECK(length < size);
    for (size_t i = 0; i < length; i++) {
        FUZZ_CHECK(text[i] == '\n' || (text[i] >= 0x20 && text[i] <= 0x7e));
    }
}

// The rules of the format, each checked here again
static void check_rules(const struct record *r)
{
    FUZZ_CHECK(is_word(r->version, sizeof r->version, printable));
    FUZZ_CHECK(r->time >= 0 && r->uptime >= 0);
    if (r->has_gpu) {
        FUZZ_CHECK(fuzz_is_pci_address(r->gpu) && fuzz_is_pci_address(r->port) && r->inode >= 0);
    } else {
        FUZZ_CHECK(r->gpu[0] == '\0' && r->port[0] == '\0' && r->inode == 0);
    }
    if (r->unlock) {   // an unlock's: no GEN or CLOCKS, and only one that succeeded
        FUZZ_CHECK(r->gen == 0 && r->clocks[0] == '\0' && r->ok);
    } else {
        FUZZ_CHECK(r->gen >= 1 && r->gen <= 4);
        FUZZ_CHECK(strcmp(r->clocks, "low") == 0 || strcmp(r->clocks, "p0") == 0
                   || strcmp(r->clocks, "none") == 0);
    }
    FUZZ_CHECK(is_word(r->code, sizeof r->code, "abcdefghijklmnopqrstuvwxyz-"));
    FUZZ_CHECK(r->ok == (strcmp(r->code, "done") == 0));
    check_text(r->text, sizeof r->text);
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

// ---- the clock record's line

[[nodiscard]] static bool clock_is_empty(const struct clock_record *r)
{
    return all_zero(r->version, sizeof r->version) && r->time == 0 && r->uptime == 0
           && all_zero(r->gpu, sizeof r->gpu) && r->inode == 0
           && all_zero(r->clocks, sizeof r->clocks) && r->memory == 0 && r->graphics == 0
           && !r->ok && all_zero(r->code, sizeof r->code) && all_zero(r->text, sizeof r->text);
}

[[nodiscard]] static bool clock_same(const struct clock_record *a, const struct clock_record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime
           && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode
           && strcmp(a->clocks, b->clocks) == 0 && a->memory == b->memory
           && a->graphics == b->graphics && a->ok == b->ok && strcmp(a->code, b->code) == 0
           && strcmp(a->text, b->text) == 0;
}

static void check_clock_rules(const struct clock_record *r)
{
    FUZZ_CHECK(is_word(r->version, sizeof r->version, printable));
    FUZZ_CHECK(r->time >= 0 && r->uptime >= 0 && r->inode >= 0);
    FUZZ_CHECK(fuzz_is_pci_address(r->gpu));
    const bool low = strcmp(r->clocks, "low") == 0;
    FUZZ_CHECK(low || strcmp(r->clocks, "none") == 0);
    if (low) {
        FUZZ_CHECK(r->memory >= 1 && r->memory <= NVIDIA_CLOCK_MAX && r->graphics >= 1
                   && r->graphics <= NVIDIA_CLOCK_MAX);
    } else {
        FUZZ_CHECK(r->memory == 0 && r->graphics == 0);
    }
    FUZZ_CHECK(is_word(r->code, sizeof r->code, "abcdefghijklmnopqrstuvwxyz-"));
    FUZZ_CHECK(r->ok == (strcmp(r->code, "done") == 0));
    check_text(r->text, sizeof r->text);
}

static void check_clock_parse(const char *text)
{
    memset(&clock_record, 'Z', sizeof clock_record);
    if (!clock_record_parse(text, &clock_record)) {
        FUZZ_CHECK(clock_is_empty(&clock_record));
        return;
    }
    check_clock_rules(&clock_record);
    FUZZ_CHECK(clock_record_format(&clock_record, &json));
    memset(&clock_again, 'Z', sizeof clock_again);
    FUZZ_CHECK(clock_record_parse(json.text, &clock_again)
               && clock_same(&clock_record, &clock_again));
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

// The text: the rest of the input, its NUL bytes left out
static void next_text(struct bytes *in, char text[static JSON_STRING_SIZE])
{
    size_t length = 0;
    while (in->pos < in->size && length < JSON_STRING_SIZE - 1) {
        const uint8_t byte = next_byte(in);
        if (byte != '\0') {
            text[length++] = (char)byte;
        }
    }
    text[length] = '\0';
}

// TEXT as the parser gives it back: each control code but the line break, and each byte outside
// ASCII, as '?'
static void clean(char *text)
{
    for (size_t i = 0; text[i] != '\0'; i++) {
        const unsigned char c = (unsigned char)text[i];
        text[i] = c == '\n' || (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
    }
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
    record.unlock = record.ok && (flags & 8u) != 0;   // only one that succeeded writes it
    if (record.has_gpu) {
        next_address(&in, record.gpu);
        record.inode = next_number(&in);
        next_address(&in, record.port);
    }
    if (!record.unlock) {
        record.gen = 1 + next_byte(&in) % 4u;
        set_word(record.clocks, sizeof record.clocks, clocks[next_byte(&in) % 3]);
    }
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
    next_text(&in, record.text);

    FUZZ_CHECK(record_format(&record, &json));
    memset(&again, 'Z', sizeof again);
    FUZZ_CHECK(record_parse(json.text, &again));
    clean(record.text);
    FUZZ_CHECK(same(&record, &again));
}

// ---- a record as clock writes one, from the input's bytes

static void check_clock_written(const uint8_t *data, size_t size)
{
    struct bytes in = { .data = data, .size = size };
    clock_record = (struct clock_record){};
    next_word(&in, clock_record.version, sizeof clock_record.version,
              "0123456789.-abcdefghijklmnopqrstuvwxyz+~ ()");
    clock_record.time = next_number(&in);
    clock_record.uptime = next_number(&in);
    next_address(&in, clock_record.gpu);
    clock_record.inode = next_number(&in);
    const unsigned flags = next_byte(&in);
    const bool low = (flags & 1u) != 0;
    clock_record.ok = (flags & 2u) != 0;
    set_word(clock_record.clocks, sizeof clock_record.clocks, low ? "low" : "none");
    if (low) {
        clock_record.memory = 1 + (unsigned)(next_bytes(&in, 4) % NVIDIA_CLOCK_MAX);
        clock_record.graphics = 1 + (unsigned)(next_bytes(&in, 4) % NVIDIA_CLOCK_MAX);
    }
    if (clock_record.ok) {
        set_word(clock_record.code, sizeof clock_record.code, "done");
    } else {
        next_word(&in, clock_record.code, sizeof clock_record.code,
                  "abcdefghijklmnopqrstuvwxyz-");
        if (strcmp(clock_record.code, "done") == 0) {
            set_word(clock_record.code, sizeof clock_record.code, "done-not");
        }
    }
    next_text(&in, clock_record.text);

    FUZZ_CHECK(clock_record_format(&clock_record, &json));
    memset(&clock_again, 'Z', sizeof clock_again);
    FUZZ_CHECK(clock_record_parse(json.text, &clock_again));
    clean(clock_record.text);
    FUZZ_CHECK(clock_same(&clock_record, &clock_again));
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    size_t length = 0;
    char *text = fuzz_text(data, size, &length);
    check_parse(text);
    check_clock_parse(text);
    free(text);
    check_written(data, size);
    check_clock_written(data, size);
    return 0;
}
