/**
 * @file fuzz_record.c
 * @brief Fuzz target of record.c: the lock record and the clock record read from the input as a
 * line, and written from the input as members.
 *
 * @details Checks record_parse() and record_format() on the lock record, link --unlock's included,
 * which has "action" in place of gen and clocks, and clock_record_parse() and clock_record_format()
 * on the clock record. First the input is read as a line of each record: one the parser refuses
 * leaves the record empty, every member of it to the last byte of each array; one it takes keeps
 * every rule of the format (record.h, docs/interface/lock-record.md and
 * docs/interface/clock-record.md), and the formatter writes it as a line that reads back the same.
 * Then the input gives the members of a record of that format, filled as link or clock fills them:
 * the formatter must write every such record, and the parser read it back as written, with each
 * control code of its text but the line break, and each byte outside ASCII, as '?'. It is needed
 * because status and the tray decide from these records what was done to the link and the clocks in
 * this boot, and a record no test thought of, cut short or tampered with, must be refused or read
 * right, never half read (C5). It runs in the test fuzz and in tools/fuzz.sh, as fuzz.h says.
 *
 * @see record.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <limits.h>

#include "fuzz.h"
// For NVIDIA_CLOCK_MAX.
#include "nvidia.h"
#include "record.h"

/** @brief The lock record read from the input; static, as it is over 2 KB. */
static struct record record;

/** @brief The lock record read back from what the formatter wrote. */
static struct record again;

/** @brief The clock record read from the input; static, as it is over 2 KB. */
static struct clock_record clock_record;

/** @brief The clock record read back from what the formatter wrote. */
static struct clock_record clock_again;

/** @brief The line the formatters write; static, as it is 16 KB. */
static struct json json;

/** @brief The printable ASCII characters, which the version may hold. */
static const char printable[] = " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~";

/**
 * @brief Tells whether @p size bytes are all 0.
 *
 * @details It is needed to check that a record the parser refused is empty to the last byte of
 * each array. It is used by is_empty() and clock_is_empty().
 *
 * @param[in] bytes  The bytes.
 * @param[in] size   How many.
 *
 * @retval true   They are all 0.
 * @retval false  One isn't.
 */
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

/**
 * @brief Tells whether a lock record is empty, every member of it.
 *
 * @details It is needed because a record the parser refused must hold nothing a caller could
 * take for a value. It is used by check_parse().
 *
 * @param[in] r  The record.
 *
 * @retval true   It is empty.
 * @retval false  Something is left in it.
 */
[[nodiscard]] static bool is_empty(const struct record *r)
{
    return all_zero(r->version, sizeof r->version) && r->time == 0 && r->uptime == 0 && !r->has_gpu && all_zero(r->gpu, sizeof r->gpu) && r->inode == 0 && all_zero(r->port, sizeof r->port) && !r->unlock && r->gen == 0 && all_zero(r->clocks, sizeof r->clocks) && !r->ok && all_zero(r->code, sizeof r->code) && all_zero(r->text, sizeof r->text) && !r->has_lnkctl2 && r->port_lnkctl2 == 0 && r->gpu_lnkctl2 == 0;
}

/**
 * @brief Tells whether two lock records hold the same, every member.
 *
 * @details It is needed to compare a record read back with the one written. It is used by
 * check_parse() and check_written().
 *
 * @param[in] a  One record.
 * @param[in] b  The other.
 *
 * @retval true   They hold the same.
 * @retval false  They don't.
 */
[[nodiscard]] static bool same(const struct record *a, const struct record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime && a->has_gpu == b->has_gpu && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode && strcmp(a->port, b->port) == 0 && a->unlock == b->unlock && a->gen == b->gen && strcmp(a->clocks, b->clocks) == 0 && a->ok == b->ok && strcmp(a->code, b->code) == 0 && strcmp(a->text, b->text) == 0 && a->has_lnkctl2 == b->has_lnkctl2 && a->port_lnkctl2 == b->port_lnkctl2 && a->gpu_lnkctl2 == b->gpu_lnkctl2;
}

/**
 * @brief Tells whether @p word is a word of the characters in @p allowed, that fits @p size bytes
 * with its NUL.
 *
 * @details It is needed to check the version and the code. It is used by check_rules() and
 * check_clock_rules().
 *
 * @param[in] word     The word.
 * @param[in] size     The size of its array.
 * @param[in] allowed  The characters it may hold.
 *
 * @retval true   It is such a word, and not empty.
 * @retval false  It isn't.
 */
[[nodiscard]] static bool is_word(const char *word, size_t size, const char *allowed)
{
    const size_t length = strnlen(word, size);
    return length > 0 && length < size && strspn(word, allowed) == length;
}

/**
 * @brief Checks a text as the records keep it: shorter than @p size, of printable ASCII and line
 * breaks alone.
 *
 * @details It is needed because status and the tray show the text as it is. It is used by
 * check_rules() and check_clock_rules().
 *
 * @param[in] text  The text.
 * @param[in] size  The size of its array.
 */
static void check_text(const char *text, size_t size)
{
    const size_t length = strnlen(text, size);
    FUZZ_CHECK(length < size);
    for (size_t i = 0; i < length; i++) {
        FUZZ_CHECK(text[i] == '\n' || (text[i] >= 0x20 && text[i] <= 0x7e));
    }
}

/**
 * @brief Checks a record the parser took against every rule of the lock record's format.
 *
 * @details The version and the code are words; the times are not negative; the GPU's members come
 * together, and Link Control 2 only with them, and always in the record of a run that succeeded; an
 * unlock's record has neither GEN nor CLOCKS and is of an unlock that succeeded; any other has a
 * GEN, and "none" as its CLOCKS; ok exactly when the code is done; and the text as check_text()
 * checks it. It is needed so that whatever the parser takes is a record of the format, whole and
 * with every value in its range. It is used by check_parse().
 *
 * @param[in] r  The record.
 */
static void check_rules(const struct record *r)
{
    FUZZ_CHECK(is_word(r->version, sizeof r->version, printable));
    FUZZ_CHECK(r->time >= 0 && r->uptime >= 0);
    if (r->has_gpu) {
        FUZZ_CHECK(fuzz_is_pci_address(r->gpu) && fuzz_is_pci_address(r->port) && r->inode >= 0);
    } else {
        FUZZ_CHECK(r->gpu[0] == '\0' && r->port[0] == '\0' && r->inode == 0);
    }
    // An unlock's record: no GEN or CLOCKS, and only of an unlock that succeeded
    if (r->unlock) {
        FUZZ_CHECK(r->gen == 0 && r->clocks[0] == '\0' && r->ok);
    } else {
        FUZZ_CHECK(r->gen >= 1 && r->gen <= 4 && strcmp(r->clocks, "none") == 0);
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

/**
 * @brief Checks record_parse() on the input as a lock record's line.
 *
 * @details Fills the record with garbage first, so that what it doesn't set shows. A record it
 * refuses must be empty; one it takes must keep the rules, and be written as a line that reads
 * back the same. It is needed because status reads the lock record this way. It runs first for each
 * input.
 *
 * @param[in] text  The input as text.
 */
static void check_parse(const char *text)
{
    // Garbage, so what it doesn't set shows
    memset(&record, 'Z', sizeof record);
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

/**
 * @brief Tells whether a clock record is empty, every member of it.
 *
 * @details It is needed because a record the parser refused must hold nothing a caller could
 * take for a value. It is used by check_clock_parse().
 *
 * @param[in] r  The record.
 *
 * @retval true   It is empty.
 * @retval false  Something is left in it.
 */
[[nodiscard]] static bool clock_is_empty(const struct clock_record *r)
{
    return all_zero(r->version, sizeof r->version) && r->time == 0 && r->uptime == 0 && all_zero(r->gpu, sizeof r->gpu) && r->inode == 0 && all_zero(r->clocks, sizeof r->clocks) && r->memory == 0 && r->graphics == 0 && !r->ok && all_zero(r->code, sizeof r->code) && all_zero(r->text, sizeof r->text);
}

/**
 * @brief Tells whether two clock records hold the same, every member.
 *
 * @details It is needed to compare a record read back with the one written. It is used by
 * check_clock_parse() and check_clock_written().
 *
 * @param[in] a  One record.
 * @param[in] b  The other.
 *
 * @retval true   They hold the same.
 * @retval false  They don't.
 */
[[nodiscard]] static bool clock_same(const struct clock_record *a, const struct clock_record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode && strcmp(a->clocks, b->clocks) == 0 && a->memory == b->memory && a->graphics == b->graphics && a->ok == b->ok && strcmp(a->code, b->code) == 0 && strcmp(a->text, b->text) == 0;
}

/**
 * @brief Checks a record the parser took against every rule of the clock record's format.
 *
 * @details The version and the code are words; the times and the inode are not negative; the GPU
 * is an address; the clocks are "low", with a memory and a graphics clock in range, or "none",
 * without them; ok exactly when the code is done; and the text as check_text() checks it. It is
 * needed so that whatever the parser takes is a record of the format, whole and with every value in
 * its range. It is used by check_clock_parse().
 *
 * @param[in] r  The record.
 */
static void check_clock_rules(const struct clock_record *r)
{
    FUZZ_CHECK(is_word(r->version, sizeof r->version, printable));
    FUZZ_CHECK(r->time >= 0 && r->uptime >= 0 && r->inode >= 0);
    FUZZ_CHECK(fuzz_is_pci_address(r->gpu));
    const bool low = strcmp(r->clocks, "low") == 0;
    FUZZ_CHECK(low || strcmp(r->clocks, "none") == 0);
    if (low) {
        FUZZ_CHECK(r->memory >= 1 && r->memory <= NVIDIA_CLOCK_MAX && r->graphics >= 1 && r->graphics <= NVIDIA_CLOCK_MAX);
    } else {
        FUZZ_CHECK(r->memory == 0 && r->graphics == 0);
    }
    FUZZ_CHECK(is_word(r->code, sizeof r->code, "abcdefghijklmnopqrstuvwxyz-"));
    FUZZ_CHECK(r->ok == (strcmp(r->code, "done") == 0));
    check_text(r->text, sizeof r->text);
}

/**
 * @brief Checks clock_record_parse() on the input as a clock record's line.
 *
 * @details As check_parse() does for the lock record. It is needed because status reads the clock
 * record this way. It runs for each input, after check_parse().
 *
 * @param[in] text  The input as text.
 */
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
    FUZZ_CHECK(clock_record_parse(json.text, &clock_again) && clock_same(&clock_record, &clock_again));
}

// ---- a record as link writes one, from the input's bytes

/** @brief The input, read byte by byte into a record's members. */
struct bytes {
    /** The input. */
    const uint8_t *data;
    /** Its size in bytes. */
    size_t size;
    /** How many have been read. */
    size_t pos;
};

/**
 * @brief Returns the next byte of the input, or 0 past its end.
 *
 * @details It is needed for every member made from the input. It is used by every next_
 * function.
 *
 * @param[in,out] in  The input.
 *
 * @return The byte.
 */
[[nodiscard]] static uint8_t next_byte(struct bytes *in)
{
    return in->pos < in->size ? in->data[in->pos++] : 0;
}

/**
 * @brief Returns the next @p count bytes of the input as a number, the first one highest.
 *
 * @details It is needed for the numbers of a record. It is used by next_number(), and for Link
 * Control 2 and the clocks.
 *
 * @param[in,out] in     The input.
 * @param[in]     count  How many bytes, at most 8.
 *
 * @return The number.
 */
[[nodiscard]] static unsigned long long next_bytes(struct bytes *in, size_t count)
{
    unsigned long long n = 0;
    for (size_t i = 0; i < count; i++) {
        n = n << 8u | (unsigned long long)next_byte(in);
    }
    return n;
}

/**
 * @brief Returns the next 8 bytes of the input as a number that is never negative.
 *
 * @details It is needed for time, uptime and an inode, which are never negative. It is used by
 * check_written() and check_clock_written().
 *
 * @param[in,out] in  The input.
 *
 * @return The number.
 */
[[nodiscard]] static long long next_number(struct bytes *in)
{
    return (long long)(next_bytes(in, 8) & LLONG_MAX);
}

/**
 * @brief Sets a member to @p word.
 *
 * @details It is needed for the members whose word link or clock chooses. It is used by
 * check_written() and check_clock_written().
 *
 * @param[out] to    The member.
 * @param[in]  size  Its size.
 * @param[in]  word  The word.
 */
static void set_word(char *to, size_t size, const char *word)
{
    (void)snprintf(to, size, "%s", word);
}

/**
 * @brief Makes a word of the characters in @p allowed from the input, of 1 to @p size - 1 of them.
 *
 * @details The first byte gives its length, each next one a character. It is needed for the
 * version and a failure's code. It is used by check_written() and check_clock_written().
 *
 * @param[in,out] in       The input.
 * @param[out]    word     Receives the word.
 * @param[in]     size     The size of @p word, at least 2.
 * @param[in]     allowed  The characters it may hold.
 */
static void next_word(struct bytes *in, char *word, size_t size, const char *allowed)
{
    const size_t length = 1 + next_byte(in) % (size - 1);
    const size_t choices = strlen(allowed);
    for (size_t i = 0; i < length; i++) {
        word[i] = allowed[next_byte(in) % choices];
    }
    word[length] = '\0';
}

/**
 * @brief Makes a PCI address from the input.
 *
 * @details Each hex digit comes from a byte of the input; the function is 0 to 7. It is needed for
 * the GPU and the port. It is used by check_written() and check_clock_written().
 *
 * @param[in,out] in       The input.
 * @param[out]    address  Receives the address.
 */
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

/**
 * @brief Makes the text from the rest of the input, its NUL bytes left out.
 *
 * @details It is needed because a record's text holds whatever egpuctl showed, which can hold any
 * byte. It is used by check_written() and check_clock_written().
 *
 * @param[in,out] in    The input.
 * @param[out]    text  Receives the text.
 */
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

/**
 * @brief Turns @p text into what the parser gives back: each control code but the line break, and
 * each byte outside ASCII, as '?'.
 *
 * @details It is needed to compare a record read back with the one written. It is used by
 * check_written() and check_clock_written().
 *
 * @param[in,out] text  The text.
 */
static void clean(char *text)
{
    for (size_t i = 0; text[i] != '\0'; i++) {
        const unsigned char c = (unsigned char)text[i];
        text[i] = c == '\n' || (c >= 0x20 && c <= 0x7e) ? (char)c : '?';
    }
}

/**
 * @brief Checks a lock record made from the input as link fills one: it is written, and read
 * back as written.
 *
 * @details The flags byte decides what comes together: the GPU's members, which link always writes
 * but the format allows a record without, then Link Control 2 with them, then success with that,
 * then whether it is an unlock's record, which only an unlock that succeeded writes. A failure's
 * code is never done. It is needed because link writes every record through record_format(), and a
 * record it wrote must always read back. It runs for each input, after check_clock_parse().
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void check_written(const uint8_t *data, size_t size)
{
    struct bytes in = {
        .data = data,
        .size = size,
    };
    record = (struct record){};
    next_word(&in, record.version, sizeof record.version, "0123456789.-abcdefghijklmnopqrstuvwxyz+~ ()");
    record.time = next_number(&in);
    record.uptime = next_number(&in);
    const unsigned flags = next_byte(&in);
    record.has_gpu = (flags & 1u) != 0;
    record.has_lnkctl2 = record.has_gpu && (flags & 2u) != 0;
    record.ok = record.has_lnkctl2 && (flags & 4u) != 0;
    // Only an unlock that succeeded writes a record
    record.unlock = record.ok && (flags & 8u) != 0;
    if (record.has_gpu) {
        next_address(&in, record.gpu);
        record.inode = next_number(&in);
        next_address(&in, record.port);
    }
    if (!record.unlock) {
        record.gen = 1 + next_byte(&in) % 4u;
        set_word(record.clocks, sizeof record.clocks, "none");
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

/**
 * @brief Checks a clock record made from the input as clock fills one: it is written, and read
 * back as written.
 *
 * @details The flags byte decides low or none, and success; low has a memory and a graphics clock
 * in range. A failure's code is never done. It is needed because clock writes every record through
 * clock_record_format(), and a record it wrote must always read back. It runs for each input,
 * last.
 *
 * @param[in] data  The input.
 * @param[in] size  Its size in bytes.
 */
static void check_clock_written(const uint8_t *data, size_t size)
{
    struct bytes in = {
        .data = data,
        .size = size,
    };
    clock_record = (struct clock_record){};
    next_word(&in, clock_record.version, sizeof clock_record.version, "0123456789.-abcdefghijklmnopqrstuvwxyz+~ ()");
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
        next_word(&in, clock_record.code, sizeof clock_record.code, "abcdefghijklmnopqrstuvwxyz-");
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
