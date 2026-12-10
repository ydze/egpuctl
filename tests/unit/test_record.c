/**
 * @file test_record.c
 * @brief Unit test of record.c: the lock record and the clock record read and written, every
 * member, its type and range, and what comes together.
 *
 * @details Gives record_parse() lock records built member by member: a run that succeeded, ones
 * that failed at each point, every member left out in turn, members together that must be,
 * members it doesn't know, a member twice, every wrong type and range and the ends of each range,
 * and the text it shows; then has record_format() write records and read them back as written,
 * with any byte in the text and the longest text that fits. The unlock's record, which has
 * "action" in place of gen and clocks, and the clock record get the same, and neither record is
 * read as the other. It is needed because status and the tray decide from these records what
 * was done to the link and the clocks in this boot and whether it still holds: a record read
 * wrong, or one the writer can't read back, would tell the user a lock is in place that isn't.
 * It runs as CTest's test record; the check status reads records on fake systems and checks
 * whether their lock applies, and the checks run, unlock and clock check the records link and
 * clock write there.
 *
 * @see record.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <limits.h>
#include <stdio.h>
#include <string.h>

#include "check.h"
// For NVIDIA_CLOCK_MAX.
#include "nvidia.h"
#include "record.h"

/**
 * @name The lock record's members
 * A record of a run that succeeded, member by member, in the order egpuctl writes them: each
 * member's index, and its text in the record.
 */
/** @{ */
enum : unsigned { V, VERSION, TIME, UPTIME, GPU, INODE, PORT, GEN, CLOCKS, OK, CODE, TEXT, PORT_LNKCTL2, GPU_LNKCTL2, MEMBERS };
static const char *const members[] = {
    [V] = "\"v\":1",
    [VERSION] = "\"version\":\"1.0.0-dev\"",
    [TIME] = "\"time\":1795432251",
    [UPTIME] = "\"uptime\":754",
    [GPU] = "\"gpu\":\"0000:03:00.0\"",
    [INODE] = "\"inode\":9813",
    [PORT] = "\"port\":\"0000:02:00.0\"",
    [GEN] = "\"gen\":4",
    [CLOCKS] = "\"clocks\":\"none\"",
    [OK] = "\"ok\":true",
    [CODE] = "\"code\":\"done\"",
    [TEXT] = "\"text\":\"Setup finished: Gen4 lock, clocks=none\"",
    [PORT_LNKCTL2] = "\"port_lnkctl2\":36",
    [GPU_LNKCTL2] = "\"gpu_lnkctl2\":36",
};
/** @} */
static_assert(sizeof members / sizeof members[0] == MEMBERS);

/** @brief The bit that leaves @p member out of a record that make_from() builds. */
#define WITHOUT(member) (1u << (member))

/** @brief The members a run that stopped before it found the GPU doesn't have. */
#define NO_GPU (WITHOUT(GPU) | WITHOUT(INODE) | WITHOUT(PORT) | WITHOUT(PORT_LNKCTL2) | WITHOUT(GPU_LNKCTL2))

/** @brief The result of a run that failed, in place of the members OK and CODE. */
#define FAILED "\"ok\":false,\"code\":\"no-gpu\""

/** @brief The lock record record_parse() fills. */
static struct record record;

/** @brief The record make_from() builds. */
static char text[8192];

/**
 * @brief Builds a record of the @p count members of @p list, without those in @p skip, and with
 * @p more before its end.
 *
 * @details Writes the members in order, a comma between them, into text. It is needed to build
 * every record the test reads from the one that succeeded, a member left out or added at a time.
 * It is used by make(), make_unlock() and make_clock().
 *
 * @param[in] list   The members' texts, in order.
 * @param[in] count  How many there are.
 * @param[in] skip   The members to leave out, as WITHOUT() bits.
 * @param[in] more   Members to add at the end, or nullptr for none.
 *
 * @return text, which holds the record.
 */
static const char *make_from(const char *const list[], unsigned count, unsigned skip, const char *more)
{
    size_t used = 0;
    const char *comma = "";
    used += (size_t)snprintf(&text[used], sizeof text - used, "{");
    for (unsigned i = 0; i < count; i++) {
        if ((skip & WITHOUT(i)) == 0) {
            used += (size_t)snprintf(&text[used], sizeof text - used, "%s%s", comma, list[i]);
            comma = ",";
        }
    }
    if (more != nullptr) {
        used += (size_t)snprintf(&text[used], sizeof text - used, "%s%s", comma, more);
    }
    (void)snprintf(&text[used], sizeof text - used, "}");
    return text;
}

/**
 * @brief Builds the lock record without the members in @p skip, and with @p more.
 *
 * @details It is needed for every lock record the test reads. It is used throughout the test.
 *
 * @param[in] skip  The members to leave out, as WITHOUT() bits.
 * @param[in] more  Members to add at the end, or nullptr for none.
 *
 * @return text, which holds the record.
 */
static const char *make(unsigned skip, const char *more)
{
    return make_from(members, MEMBERS, skip, more);
}

/**
 * @brief Checks that record_parse() of @p record_text gives @p want, and after a failure leaves
 * the record empty.
 *
 * @details Fills the record with garbage first, so that a field a failure doesn't clear shows. A
 * failure prints the text and what it got. It is needed so that each record is one line of the
 * test. It is used through PARSE().
 *
 * @param[in] line         The test's line, which a failure names.
 * @param[in] record_text  The record's text.
 * @param[in] want         Whether record_parse() must take it.
 */
static void check_parse(int line, const char *record_text, bool want)
{
    memset(&record, 0xa5, sizeof record);
    const bool ok = record_parse(record_text, &record);
    bool empty = true;
    for (size_t i = 0; i < sizeof record; i++) {
        empty = empty && ((const unsigned char *)&record)[i] == 0;
    }
    if (!check_that(ok == want && (ok || empty), line, "record_parse")) {
        printf("  [%.300s]\n  got %d%s, want %d\n", record_text, ok, !ok && !empty ? " (not cleared)" : "", want);
    }
}

/** @brief Checks a lock record with check_parse(). */
#define PARSE(record_text, want) check_parse(__LINE__, record_text, want)

/**
 * @brief Tells whether two lock records hold the same: every member, and what comes together.
 *
 * @details It is needed to compare a record read back with the one written. It is used by
 * check_round_trip().
 *
 * @param[in] a  One record.
 * @param[in] b  The other.
 *
 * @retval true   They hold the same.
 * @retval false  They don't.
 */
static bool same(const struct record *a, const struct record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime && a->has_gpu == b->has_gpu && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode && strcmp(a->port, b->port) == 0 && a->unlock == b->unlock && a->gen == b->gen && strcmp(a->clocks, b->clocks) == 0 && a->ok == b->ok && strcmp(a->code, b->code) == 0 && strcmp(a->text, b->text) == 0 && a->has_lnkctl2 == b->has_lnkctl2 && a->port_lnkctl2 == b->port_lnkctl2 && a->gpu_lnkctl2 == b->gpu_lnkctl2;
}

/** @brief The line the writers write, record_format() and clock_record_format(). */
static struct json line_written;

/**
 * @brief Checks that record_format() of @p written fits, and that record_parse() gives it back as
 * @p want.
 *
 * @details A failure prints what was written. It is needed so that each round trip is one line
 * of the test. It is used through ROUND_TRIP().
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] written  The record to write.
 * @param[in] want     What reading it back must give.
 */
static void check_round_trip(int line, const struct record *written, const struct record *want)
{
    struct record back;
    const bool formatted = record_format(written, &line_written);
    const bool parsed = formatted && record_parse(line_written.text, &back);
    if (!check_that(formatted && parsed && same(&back, want), line, "record_format")) {
        printf("  formatted %d, parsed %d: [%.300s]\n", formatted, parsed, line_written.text);
    }
}

/** @brief Checks a lock record's round trip with check_round_trip(). */
#define ROUND_TRIP(written, want) check_round_trip(__LINE__, written, want)

/**
 * @brief Checks the lock record's writer.
 *
 * @details A run that succeeded writes record.h's line byte for byte; records without the GPU's
 * members or the lock's read back as written; and so does any text, but for what the reader turns
 * into '?', a control code other than the line break, or a byte outside ASCII; and the longest
 * text, all escapes, still fits. It is needed because link --lock writes its record through
 * record_format(), and status reads it through record_parse(). It runs first in the test.
 */
static void check_writer(void)
{
    static struct record written;
    static struct record want;
    written = (struct record){
        .version = "1.0.0-dev",
        .time = 1795432251,
        .uptime = 754,
        .has_gpu = true,
        .gpu = "0000:03:00.0",
        .inode = 9813,
        .port = "0000:02:00.0",
        .gen = 4,
        .clocks = "none",
        .ok = true,
        .code = "done",
        .text = "Setup finished: Gen4 lock, clocks=none",
        .has_lnkctl2 = true,
        .port_lnkctl2 = 0x24,
        .gpu_lnkctl2 = 0x24,
    };
    CHECK(record_format(&written, &line_written) && strcmp(line_written.text, make(0, nullptr)) == 0);
    ROUND_TRIP(&written, &written);

    // A run that failed after the lock, and one that failed before it
    written.ok = false;
    (void)snprintf(written.code, sizeof written.code, "lock-not-taken");
    (void)snprintf(written.text, sizeof written.text, "The link is at 32GT/s (Gen5); the lock did not take. The driver was NOT loaded.");
    written.port_lnkctl2 = 0x64;
    written.gpu_lnkctl2 = 0xffff;
    ROUND_TRIP(&written, &written);
    written.has_lnkctl2 = false;
    written.port_lnkctl2 = 0;
    written.gpu_lnkctl2 = 0;
    ROUND_TRIP(&written, &written);
    // One without the GPU's members, which a later egpuctl may write
    written.has_gpu = false;
    written.gpu[0] = '\0';
    written.port[0] = '\0';
    written.inode = 0;
    ROUND_TRIP(&written, &written);
    written.has_gpu = true;
    (void)snprintf(written.gpu, sizeof written.gpu, "0000:03:00.0");
    (void)snprintf(written.port, sizeof written.port, "0000:02:00.0");

    // Every byte in the text, 1 to 255, and what the reader makes of it
    want = written;
    for (unsigned i = 1; i < 256; i++) {
        const char c = (char)i;
        written.text[i - 1] = c;
        want.text[i - 1] = (i < 0x20 && c != '\n') || i >= 0x7f ? '?' : c;
    }
    written.text[255] = want.text[255] = '\0';
    ROUND_TRIP(&written, &want);

    // The longest text, every byte of it one that takes an escape of 6: it still fits
    memset(written.text, '\x01', sizeof written.text - 1);
    written.text[sizeof written.text - 1] = '\0';
    memset(want.text, '?', sizeof want.text - 1);
    want.text[sizeof want.text - 1] = '\0';
    ROUND_TRIP(&written, &want);
}

// ---- the unlock's record

/**
 * @name The unlock's record's members
 * A record of a link --unlock that succeeded, member by member, in the order egpuctl writes
 * them: each member's index, and its text in the record.
 */
/** @{ */
enum : unsigned { U_V, U_VERSION, U_TIME, U_UPTIME, U_GPU, U_INODE, U_PORT, U_ACTION, U_OK, U_CODE, U_TEXT, U_PORT_LNKCTL2, U_GPU_LNKCTL2, UNLOCK_MEMBERS };
static const char *const unlock_members[] = {
    [U_V] = "\"v\":1",
    [U_VERSION] = "\"version\":\"1.0.0-dev\"",
    [U_TIME] = "\"time\":1795433400",
    [U_UPTIME] = "\"uptime\":1903",
    [U_GPU] = "\"gpu\":\"0000:03:00.0\"",
    [U_INODE] = "\"inode\":9813",
    [U_PORT] = "\"port\":\"0000:02:00.0\"",
    [U_ACTION] = "\"action\":\"unlock\"",
    [U_OK] = "\"ok\":true",
    [U_CODE] = "\"code\":\"done\"",
    [U_TEXT] = "\"text\":\"Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0\"",
    [U_PORT_LNKCTL2] = "\"port_lnkctl2\":4",
    [U_GPU_LNKCTL2] = "\"gpu_lnkctl2\":5",
};
/** @} */
static_assert(sizeof unlock_members / sizeof unlock_members[0] == UNLOCK_MEMBERS);

/**
 * @brief Builds the unlock's record without the members in @p skip, and with @p more.
 *
 * @details It is needed for every unlock's record the test reads. It is used by
 * check_unlock_record().
 *
 * @param[in] skip  The members to leave out, as WITHOUT() bits.
 * @param[in] more  Members to add at the end, or nullptr for none.
 *
 * @return text, which holds the record.
 */
static const char *make_unlock(unsigned skip, const char *more)
{
    return make_from(unlock_members, UNLOCK_MEMBERS, skip, more);
}

/**
 * @brief Checks the unlock's record: written, read, and told apart from a lock's.
 *
 * @details Writes it as egpuctl does, byte for byte, and reads it back; then reads it with every
 * member left out, with GEN or CLOCKS, as one that failed, with every wrong action, and a lock's
 * record with and without "action":"lock". It is needed because link --unlock writes its record
 * over the lock's, and status must tell which it reads. It runs after check_writer().
 */
static void check_unlock_record(void)
{
    // As egpuctl writes it: record.h's line byte for byte, and read back as written
    static struct record written;
    written = (struct record){
        .version = "1.0.0-dev",
        .time = 1795433400,
        .uptime = 1903,
        .has_gpu = true,
        .gpu = "0000:03:00.0",
        .inode = 9813,
        .port = "0000:02:00.0",
        .unlock = true,
        .ok = true,
        .code = "done",
        .text = "Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0",
        .has_lnkctl2 = true,
        .port_lnkctl2 = 0x4,
        .gpu_lnkctl2 = 0x5,
    };
    CHECK(record_format(&written, &line_written) && strcmp(line_written.text, make_unlock(0, nullptr)) == 0);
    ROUND_TRIP(&written, &written);
    // ... and what it reads
    PARSE(make_unlock(0, nullptr), true);
    CHECK(record.unlock && record.ok && record.has_gpu && record.has_lnkctl2 && record.gen == 0 && record.clocks[0] == '\0' && record.port_lnkctl2 == 4 && record.gpu_lnkctl2 == 5 && strcmp(record.port, "0000:02:00.0") == 0 && strncmp(record.text, "Link unlocked: ", 15) == 0);
    // A lock's record reads as one: with action "lock", and without action, as an older egpuctl
    // wrote it
    PARSE(make(0, "\"action\":\"lock\""), true);
    CHECK(!record.unlock && record.gen == 4);
    PARSE(make(0, nullptr), true);
    CHECK(!record.unlock);

    // Every member is needed in an unlock's record
    for (unsigned i = 0; i < UNLOCK_MEMBERS; i++) {
        PARSE(make_unlock(WITHOUT(i), nullptr), false);
    }
    // ... and it has no GEN and no CLOCKS
    PARSE(make_unlock(0, "\"gen\":4"), false);
    PARSE(make_unlock(0, "\"clocks\":\"none\""), false);
    PARSE(make_unlock(0, "\"gen\":4,\"clocks\":\"none\""), false);
    // ... nor is it ever of one that failed, which leaves the record as it was
    PARSE(make_unlock(WITHOUT(U_OK) | WITHOUT(U_CODE), "\"ok\":false,\"code\":\"write-failed\""), false);
    PARSE(make_unlock(WITHOUT(U_GPU) | WITHOUT(U_INODE) | WITHOUT(U_PORT) | WITHOUT(U_PORT_LNKCTL2) | WITHOUT(U_GPU_LNKCTL2) | WITHOUT(U_OK) | WITHOUT(U_CODE), FAILED), false);
    // A lock's record needs its GEN and CLOCKS, with action "lock" too
    PARSE(make(WITHOUT(GEN), "\"action\":\"lock\""), false);
    PARSE(make(WITHOUT(CLOCKS), "\"action\":\"lock\""), false);
    PARSE(make(WITHOUT(GEN) | WITHOUT(CLOCKS), "\"action\":\"lock\""), false);
    PARSE(make(WITHOUT(GEN) | WITHOUT(CLOCKS), nullptr), false);
    // A lock's record of a run that failed, with action "lock"
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED ",\"action\":\"lock\""), true);
    CHECK(!record.unlock && !record.ok);

    // The action, its type and its words; once
    static const char *const actions[] = { "\"action\":\"Unlock\"", "\"action\":\"unlock \"", "\"action\":\"\"", "\"action\":\"relock\"", "\"action\":\"prepare\"", "\"action\":1", "\"action\":true", "\"action\":null" };
    for (size_t i = 0; i < sizeof actions / sizeof actions[0]; i++) {
        PARSE(make_unlock(WITHOUT(U_ACTION), actions[i]), false);
        PARSE(make(0, actions[i]), false);
    }
    PARSE(make_unlock(0, "\"action\":\"unlock\""), false);
    PARSE(make(0, "\"action\":\"lock\",\"action\":\"lock\""), false);
    // In another order, and with members it doesn't know, but nothing nested
    PARSE(make_unlock(WITHOUT(U_ACTION), "\"action\":\"unlock\""), true);
    CHECK(record.unlock);
    PARSE(make_unlock(WITHOUT(U_V), "\"later\":\"x\",\"v\":1"), true);
    PARSE(make_unlock(0, "\"later\":[1]"), false);

    // The writer leaves out GEN and CLOCKS for an unlock, whatever they hold
    written.gen = 4;
    (void)snprintf(written.clocks, sizeof written.clocks, "low");
    CHECK(record_format(&written, &line_written) && strcmp(line_written.text, make_unlock(0, nullptr)) == 0);
}

// ---- the clock record

/**
 * @name The clock record's members
 * A record of a clock --lock low that succeeded, member by member, in the order egpuctl writes
 * them: each member's index, and its text in the record.
 */
/** @{ */
enum : unsigned { C_V, C_VERSION, C_TIME, C_UPTIME, C_GPU, C_INODE, C_CLOCKS, C_MEMORY, C_GRAPHICS, C_OK, C_CODE, C_TEXT, CLOCK_MEMBERS };
static const char *const clock_members[] = {
    [C_V] = "\"v\":1",
    [C_VERSION] = "\"version\":\"1.0.0-dev\"",
    [C_TIME] = "\"time\":1795433115",
    [C_UPTIME] = "\"uptime\":1618",
    [C_GPU] = "\"gpu\":\"0000:03:00.0\"",
    [C_INODE] = "\"inode\":9813",
    [C_CLOCKS] = "\"clocks\":\"low\"",
    [C_MEMORY] = "\"memory\":405",
    [C_GRAPHICS] = "\"graphics\":180",
    [C_OK] = "\"ok\":true",
    [C_CODE] = "\"code\":\"done\"",
    [C_TEXT] = "\"text\":\"Clocks locked low: memory 405 MHz, graphics 180 MHz\"",
};
/** @} */
static_assert(sizeof clock_members / sizeof clock_members[0] == CLOCK_MEMBERS);

/** @brief The members a record of none hasn't: the pair. */
#define NO_PAIR (WITHOUT(C_MEMORY) | WITHOUT(C_GRAPHICS))

/** @brief The member clocks of a record of none. */
#define NONE "\"clocks\":\"none\""

/** @brief The clock record clock_record_parse() fills. */
static struct clock_record clock_record;

/**
 * @brief Builds the clock record without the members in @p skip, and with @p more.
 *
 * @details It is needed for every clock record the test reads. It is used by
 * check_clock_record().
 *
 * @param[in] skip  The members to leave out, as WITHOUT() bits.
 * @param[in] more  Members to add at the end, or nullptr for none.
 *
 * @return text, which holds the record.
 */
static const char *make_clock(unsigned skip, const char *more)
{
    return make_from(clock_members, CLOCK_MEMBERS, skip, more);
}

/**
 * @brief Checks that clock_record_parse() of @p record_text gives @p want, and after a failure
 * leaves the record empty.
 *
 * @details Fills the record with garbage first, so that a field a failure doesn't clear shows. A
 * failure prints the text and what it got. It is needed so that each record is one line of the
 * test. It is used through CLOCK_PARSE().
 *
 * @param[in] line         The test's line, which a failure names.
 * @param[in] record_text  The record's text.
 * @param[in] want         Whether clock_record_parse() must take it.
 */
static void check_clock_parse(int line, const char *record_text, bool want)
{
    memset(&clock_record, 0xa5, sizeof clock_record);
    const bool ok = clock_record_parse(record_text, &clock_record);
    bool empty = true;
    for (size_t i = 0; i < sizeof clock_record; i++) {
        empty = empty && ((const unsigned char *)&clock_record)[i] == 0;
    }
    if (!check_that(ok == want && (ok || empty), line, "clock_record_parse")) {
        printf("  [%.300s]\n  got %d%s, want %d\n", record_text, ok, !ok && !empty ? " (not cleared)" : "", want);
    }
}

/** @brief Checks a clock record with check_clock_parse(). */
#define CLOCK_PARSE(record_text, want) check_clock_parse(__LINE__, record_text, want)

/**
 * @brief Tells whether two clock records hold the same, every member.
 *
 * @details It is needed to compare a record read back with the one written. It is used by
 * check_clock_round_trip().
 *
 * @param[in] a  One record.
 * @param[in] b  The other.
 *
 * @retval true   They hold the same.
 * @retval false  They don't.
 */
static bool clock_same(const struct clock_record *a, const struct clock_record *b)
{
    return strcmp(a->version, b->version) == 0 && a->time == b->time && a->uptime == b->uptime && strcmp(a->gpu, b->gpu) == 0 && a->inode == b->inode && strcmp(a->clocks, b->clocks) == 0 && a->memory == b->memory && a->graphics == b->graphics && a->ok == b->ok && strcmp(a->code, b->code) == 0 && strcmp(a->text, b->text) == 0;
}

/**
 * @brief Checks that clock_record_format() of @p written fits, and that clock_record_parse()
 * gives it back as @p want.
 *
 * @details A failure prints what was written. It is needed so that each round trip is one line
 * of the test. It is used through CLOCK_ROUND_TRIP().
 *
 * @param[in] line     The test's line, which a failure names.
 * @param[in] written  The record to write.
 * @param[in] want     What reading it back must give.
 */
static void check_clock_round_trip(int line, const struct clock_record *written, const struct clock_record *want)
{
    static struct clock_record back;
    const bool formatted = clock_record_format(written, &line_written);
    const bool parsed = formatted && clock_record_parse(line_written.text, &back);
    if (!check_that(formatted && parsed && clock_same(&back, want), line, "clock_record_format")) {
        printf("  formatted %d, parsed %d: [%.300s]\n", formatted, parsed, line_written.text);
    }
}

/** @brief Checks a clock record's round trip with check_clock_round_trip(). */
#define CLOCK_ROUND_TRIP(written, want) check_clock_round_trip(__LINE__, written, want)

/**
 * @brief Checks the clock record's writer.
 *
 * @details clock --lock low writes record.h's line byte for byte; one that failed, the ends of
 * the clocks' range, and none, which has no pair, read back as written; and so does any text,
 * but for what the reader turns into '?'; and the longest text, all escapes, still fits. It is
 * needed because clock writes its record through clock_record_format(), and status reads it
 * through clock_record_parse(). It runs first in check_clock_record().
 */
static void check_clock_writer(void)
{
    static struct clock_record written;
    static struct clock_record want;
    written = (struct clock_record){
        .version = "1.0.0-dev",
        .time = 1795433115,
        .uptime = 1618,
        .gpu = "0000:03:00.0",
        .inode = 9813,
        .clocks = "low",
        .memory = 405,
        .graphics = 180,
        .ok = true,
        .code = "done",
        .text = "Clocks locked low: memory 405 MHz, graphics 180 MHz",
    };
    CHECK(clock_record_format(&written, &line_written) && strcmp(line_written.text, make_clock(0, nullptr)) == 0);
    CLOCK_ROUND_TRIP(&written, &written);

    // low that failed, with the clocks it was to lock; the ends of their range
    written.ok = false;
    (void)snprintf(written.code, sizeof written.code, "clocks-not-set");
    (void)snprintf(written.text, sizeof written.text, "Could not lock the clocks low (memory 405 MHz, graphics 180 MHz); both are back at the driver's defaults");
    CLOCK_ROUND_TRIP(&written, &written);
    written.memory = 1;
    written.graphics = NVIDIA_CLOCK_MAX;
    CLOCK_ROUND_TRIP(&written, &written);

    // none, which has no pair: none written, whatever the record held
    written.ok = true;
    (void)snprintf(written.code, sizeof written.code, "done");
    (void)snprintf(written.clocks, sizeof written.clocks, "none");
    (void)snprintf(written.text, sizeof written.text, "Clocks back at the driver's defaults");
    written.memory = 0;
    written.graphics = 0;
    CHECK(clock_record_format(&written, &line_written) && strcmp(line_written.text, "{\"v\":1,\"version\":\"1.0.0-dev\",\"time\":1795433115,\"uptime\":1618,\"gpu\":\"0000:03:00.0\",\"inode\":9813,\"clocks\":\"none\",\"ok\":true,\"code\":\"done\",\"text\":\"Clocks back at the driver's defaults\"}") == 0);
    CLOCK_ROUND_TRIP(&written, &written);

    // Every byte in the text, 1 to 255, and what the reader makes of it
    want = written;
    for (unsigned i = 1; i < 256; i++) {
        const char c = (char)i;
        written.text[i - 1] = c;
        want.text[i - 1] = (i < 0x20 && c != '\n') || i >= 0x7f ? '?' : c;
    }
    written.text[255] = want.text[255] = '\0';
    CLOCK_ROUND_TRIP(&written, &want);

    // The longest text, every byte of it one that takes an escape of 6: it still fits
    memset(written.text, '\x01', sizeof written.text - 1);
    written.text[sizeof written.text - 1] = '\0';
    memset(want.text, '?', sizeof want.text - 1);
    want.text[sizeof want.text - 1] = '\0';
    CLOCK_ROUND_TRIP(&written, &want);
}

/**
 * @brief Checks the clock record: written, read, and told apart from the lock record.
 *
 * @details Checks the writer, then reads the record of low with every member left out, of none
 * without the pair, the pair with low only and together, a failure for each, members in another
 * order, unknown or twice, every wrong type and range and the ends of each range, the text; and
 * neither record as the other. It is needed because status reads this record to show which
 * clocks are locked. It runs after check_unlock_record().
 */
static void check_clock_record(void)
{
    check_clock_writer();

    // clock --lock low that succeeded, as egpuctl writes it, and with its line break
    CLOCK_PARSE(make_clock(0, nullptr), true);
    CHECK(strcmp(clock_record.version, "1.0.0-dev") == 0 && clock_record.time == 1795433115 && clock_record.uptime == 1618 && strcmp(clock_record.gpu, "0000:03:00.0") == 0 && clock_record.inode == 9813 && strcmp(clock_record.clocks, "low") == 0 && clock_record.memory == 405 && clock_record.graphics == 180 && clock_record.ok && strcmp(clock_record.code, "done") == 0 && strcmp(clock_record.text, "Clocks locked low: memory 405 MHz, graphics 180 MHz") == 0);
    // Room for the longest record text holds, and the line break added to it
    char line[sizeof text + 1];
    (void)snprintf(line, sizeof line, "%s\n", make_clock(0, nullptr));
    CLOCK_PARSE(line, true);

    // Every member is needed for low
    for (unsigned i = 0; i < CLOCK_MEMBERS; i++) {
        CLOCK_PARSE(make_clock(WITHOUT(i), nullptr), false);
    }
    // none: without the pair, and every other member needed
    CLOCK_PARSE(make_clock(NO_PAIR | WITHOUT(C_CLOCKS), NONE), true);
    CHECK(strcmp(clock_record.clocks, "none") == 0 && clock_record.memory == 0 && clock_record.graphics == 0);
    for (unsigned i = 0; i < CLOCK_MEMBERS; i++) {
        if ((NO_PAIR & WITHOUT(i)) == 0 && i != C_CLOCKS) {
            CLOCK_PARSE(make_clock(NO_PAIR | WITHOUT(C_CLOCKS) | WITHOUT(i), NONE), false);
        }
    }
    // The pair comes with low only, and together
    CLOCK_PARSE(make_clock(WITHOUT(C_CLOCKS), NONE), false);
    CLOCK_PARSE(make_clock(WITHOUT(C_GRAPHICS) | WITHOUT(C_CLOCKS), NONE), false);
    CLOCK_PARSE(make_clock(WITHOUT(C_MEMORY) | WITHOUT(C_CLOCKS), NONE), false);
    // A failure, for low and for none; ok exactly when the code is done
    CLOCK_PARSE(make_clock(WITHOUT(C_OK) | WITHOUT(C_CODE), "\"ok\":false,\"code\":\"clocks-not-set\""), true);
    CHECK(!clock_record.ok && clock_record.memory == 405);
    CLOCK_PARSE(make_clock(NO_PAIR | WITHOUT(C_CLOCKS) | WITHOUT(C_OK) | WITHOUT(C_CODE), NONE ",\"ok\":false,\"code\":\"clocks-not-set\""), true);
    CLOCK_PARSE(make_clock(WITHOUT(C_CODE), "\"code\":\"clocks-not-set\""), false);
    CLOCK_PARSE(make_clock(WITHOUT(C_OK), "\"ok\":false"), false);

    // Members in another order, ones it doesn't know, and one twice
    CLOCK_PARSE(make_clock(WITHOUT(C_V) | WITHOUT(C_MEMORY), "\"memory\":405,\"v\":1"), true);
    CLOCK_PARSE(make_clock(0, "\"later\":\"x\",\"power\":63"), true);
    CLOCK_PARSE(make_clock(0, "\"later\":[1]"), false);
    CLOCK_PARSE(make_clock(0, "\"memory\":405"), false);
    CLOCK_PARSE(make_clock(0, "\"clocks\":\"low\""), false);

    // Types and ranges: p0 is run's, never clock's; 4294967476 is 180 + 2^32.
    static const struct {
        /** The member the value replaces. */
        unsigned member;
        /** The member as it is written instead. */
        const char *value;
    } wrong[] = {
        {
            .member = C_V,
            .value = "\"v\":2",
        },
        {
            .member = C_VERSION,
            .value = "\"version\":\"\"",
        },
        {
            .member = C_TIME,
            .value = "\"time\":-1",
        },
        {
            .member = C_UPTIME,
            .value = "\"uptime\":\"1618\"",
        },
        {
            .member = C_GPU,
            .value = "\"gpu\":\"03:00.0\"",
        },
        {
            .member = C_GPU,
            .value = "\"gpu\":null",
        },
        {
            .member = C_INODE,
            .value = "\"inode\":-1",
        },
        {
            .member = C_CLOCKS,
            .value = "\"clocks\":\"p0\"",
        },
        {
            .member = C_CLOCKS,
            .value = "\"clocks\":\"LOW\"",
        },
        {
            .member = C_CLOCKS,
            .value = "\"clocks\":\"\"",
        },
        {
            .member = C_CLOCKS,
            .value = "\"clocks\":1",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":\"405\"",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":0",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":-405",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":1000000000",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":null",
        },
        {
            .member = C_GRAPHICS,
            .value = "\"graphics\":0",
        },
        {
            .member = C_GRAPHICS,
            .value = "\"graphics\":4294967476",
        },
        {
            .member = C_GRAPHICS,
            .value = "\"graphics\":true",
        },
        {
            .member = C_OK,
            .value = "\"ok\":1",
        },
        {
            .member = C_CODE,
            .value = "\"code\":\"Done\"",
        },
        {
            .member = C_TEXT,
            .value = "\"text\":null",
        },
    };
    for (size_t i = 0; i < sizeof wrong / sizeof wrong[0]; i++) {
        CLOCK_PARSE(make_clock(WITHOUT(wrong[i].member), wrong[i].value), false);
    }
    static const struct {
        /** The member the value replaces. */
        unsigned member;
        /** The member as it is written instead. */
        const char *value;
    } edges[] = {
        {
            .member = C_MEMORY,
            .value = "\"memory\":1",
        },
        {
            .member = C_MEMORY,
            .value = "\"memory\":999999999",
        },
        {
            .member = C_GRAPHICS,
            .value = "\"graphics\":1",
        },
        {
            .member = C_GRAPHICS,
            .value = "\"graphics\":999999999",
        },
        {
            .member = C_INODE,
            .value = "\"inode\":0",
        },
        {
            .member = C_TEXT,
            .value = "\"text\":\"\"",
        },
    };
    for (size_t i = 0; i < sizeof edges / sizeof edges[0]; i++) {
        CLOCK_PARSE(make_clock(WITHOUT(edges[i].member), edges[i].value), true);
    }

    // The text as in the lock record
    CLOCK_PARSE(make_clock(WITHOUT(C_TEXT), "\"text\":\"a\\nb\\u001b\\ufffd\""), true);
    CHECK(strcmp(clock_record.text, "a\nb??") == 0);

    // Not a clock record: a lock record of a run that locked low, which has no pair
    CLOCK_PARSE("", false);
    CLOCK_PARSE("{}", false);
    CLOCK_PARSE(make(WITHOUT(CLOCKS), "\"clocks\":\"low\""), false);
    // ... nor is a clock record a lock record: it has no port and no GEN
    PARSE(make_clock(0, nullptr), false);
    PARSE(make_clock(NO_PAIR | WITHOUT(C_CLOCKS), NONE), false);
}

/**
 * @brief Runs the test: the writers and the unlock's and the clock record, then the lock record
 * read.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test record.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    check_writer();
    check_unlock_record();
    check_clock_record();

    // A run that succeeded, as egpuctl writes it, and with its line break
    PARSE(make(0, nullptr), true);
    CHECK(strcmp(record.version, "1.0.0-dev") == 0 && record.time == 1795432251 && record.uptime == 754 && record.has_gpu && strcmp(record.gpu, "0000:03:00.0") == 0 && record.inode == 9813 && strcmp(record.port, "0000:02:00.0") == 0 && record.gen == 4 && strcmp(record.clocks, "none") == 0 && record.ok && strcmp(record.code, "done") == 0 && strcmp(record.text, "Setup finished: Gen4 lock, clocks=none") == 0 && record.has_lnkctl2 && record.port_lnkctl2 == 0x24 && record.gpu_lnkctl2 == 0x24);
    // Room for the longest record text holds, and the two bytes the cases below add to it
    char line[sizeof text + 2];
    (void)snprintf(line, sizeof line, "%s\n", make(0, nullptr));
    PARSE(line, true);

    // Every member is needed in a record of a run that succeeded
    for (unsigned i = 0; i < MEMBERS; i++) {
        PARSE(make(WITHOUT(i), nullptr), false);
    }

    // A run that failed: before it found the GPU, before it wrote the lock, or after
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED), true);
    CHECK(!record.ok && !record.has_gpu && !record.has_lnkctl2 && record.gpu[0] == '\0' && strcmp(record.code, "no-gpu") == 0);
    PARSE(make(WITHOUT(PORT_LNKCTL2) | WITHOUT(GPU_LNKCTL2) | WITHOUT(OK) | WITHOUT(CODE), FAILED), true);
    CHECK(!record.ok && record.has_gpu && !record.has_lnkctl2);
    PARSE(make(WITHOUT(OK) | WITHOUT(CODE), "\"ok\":false,\"code\":\"lock-not-taken\""), true);
    CHECK(!record.ok && record.has_gpu && record.has_lnkctl2);
    // What every record has, a failed one too
    for (unsigned i = 0; i < MEMBERS; i++) {
        if ((NO_GPU & WITHOUT(i)) == 0 && i != OK && i != CODE) {
            PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE) | WITHOUT(i), FAILED), false);
        }
    }
    // The GPU's members come together, and Link Control 2 only with them
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED ",\"gpu\":\"0000:03:00.0\""), false);
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED ",\"inode\":1"), false);
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED ",\"port_lnkctl2\":36"), false);
    PARSE(make(WITHOUT(INODE) | WITHOUT(OK) | WITHOUT(CODE), FAILED), false);
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED ",\"port_lnkctl2\":36,\"gpu_lnkctl2\":36"), false);
    // ok exactly when the code is done
    PARSE(make(WITHOUT(CODE), "\"code\":\"busy\""), false);
    PARSE(make(WITHOUT(OK), "\"ok\":false"), false);

    // Members in another order, and ones it doesn't know, which it passes over; but nothing
    // nested
    PARSE(make(WITHOUT(V), "\"v\":1"), true);
    PARSE(make(0, "\"later\":\"x\",\"more\":{}"), false);
    PARSE(make(0, "\"later\":\"x\",\"more\":null,\"most\":[1]"), false);
    PARSE(make(0, "\"later\":\"x\",\"more\":null,\"most\":-1"), true);
    // A member twice; one it doesn't know may come twice
    PARSE(make(0, "\"gen\":4"), false);
    PARSE(make(0, "\"text\":\"again\""), false);
    PARSE(make(0, "\"later\":1,\"later\":2"), true);

    // Types, then ranges
    static const struct {
        /** The member the value replaces. */
        unsigned member;
        /** The member as it is written instead. */
        const char *value;
    } wrong[] = {
        {
            .member = V,
            .value = "\"v\":\"1\"",
        },
        {
            .member = V,
            .value = "\"v\":true",
        },
        {
            .member = VERSION,
            .value = "\"version\":1",
        },
        {
            .member = TIME,
            .value = "\"time\":\"1795432251\"",
        },
        {
            .member = TIME,
            .value = "\"time\":null",
        },
        {
            .member = UPTIME,
            .value = "\"uptime\":false",
        },
        {
            .member = GPU,
            .value = "\"gpu\":null",
        },
        {
            .member = INODE,
            .value = "\"inode\":\"9813\"",
        },
        {
            .member = PORT,
            .value = "\"port\":2",
        },
        {
            .member = GEN,
            .value = "\"gen\":\"4\"",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":0",
        },
        {
            .member = OK,
            .value = "\"ok\":1",
        },
        {
            .member = OK,
            .value = "\"ok\":\"true\"",
        },
        {
            .member = CODE,
            .value = "\"code\":null",
        },
        {
            .member = TEXT,
            .value = "\"text\":0",
        },
        {
            .member = PORT_LNKCTL2,
            .value = "\"port_lnkctl2\":\"36\"",
        },
        {
            .member = GPU_LNKCTL2,
            .value = "\"gpu_lnkctl2\":true",
        },
        {
            .member = V,
            .value = "\"v\":0",
        },
        {
            .member = V,
            .value = "\"v\":2",
        },
        {
            .member = VERSION,
            .value = "\"version\":\"\"",
        },
        {
            .member = VERSION,
            .value = "\"version\":\"1.0.0\\n\"",
        },
        {
            .member = VERSION,
            .value = "\"version\":\"0123456789012345678901234567890123\"",
        },
        {
            .member = TIME,
            .value = "\"time\":-1",
        },
        {
            .member = UPTIME,
            .value = "\"uptime\":-1",
        },
        {
            .member = INODE,
            .value = "\"inode\":-1",
        },
        {
            .member = GPU,
            .value = "\"gpu\":\"0000:03:00.8\"",
        },
        {
            .member = GPU,
            .value = "\"gpu\":\"0000:03:00.0 \"",
        },
        {
            .member = GPU,
            .value = "\"gpu\":\"\"",
        },
        {
            .member = PORT,
            .value = "\"port\":\"02:00.0\"",
        },
        {
            .member = GEN,
            .value = "\"gen\":0",
        },
        {
            .member = GEN,
            .value = "\"gen\":5",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":\"fast\"",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":\"\"",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":\"NONE\"",
        },
        {
            .member = CODE,
            .value = "\"code\":\"\"",
        },
        {
            .member = CODE,
            .value = "\"code\":\"Done\"",
        },
        {
            .member = CODE,
            .value = "\"code\":\"done \"",
        },
        {
            .member = CODE,
            .value = "\"code\":\"lock_lost\"",
        },
        {
            .member = PORT_LNKCTL2,
            .value = "\"port_lnkctl2\":65536",
        },
        {
            .member = PORT_LNKCTL2,
            .value = "\"port_lnkctl2\":-1",
        },
        {
            .member = GPU_LNKCTL2,
            .value = "\"gpu_lnkctl2\":65536",
        },
    };
    for (size_t i = 0; i < sizeof wrong / sizeof wrong[0]; i++) {
        PARSE(make(WITHOUT(wrong[i].member), wrong[i].value), false);
    }
    // ... and the ends of the ranges
    static const struct {
        /** The member the value replaces. */
        unsigned member;
        /** The member as it is written instead. */
        const char *value;
    } edges[] = {
        {
            .member = TIME,
            .value = "\"time\":0",
        },
        {
            .member = TIME,
            .value = "\"time\":9223372036854775807",
        },
        {
            .member = UPTIME,
            .value = "\"uptime\":0",
        },
        {
            .member = INODE,
            .value = "\"inode\":0",
        },
        {
            .member = INODE,
            .value = "\"inode\":9223372036854775807",
        },
        {
            .member = GEN,
            .value = "\"gen\":1",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":\"low\"",
        },
        {
            .member = CLOCKS,
            .value = "\"clocks\":\"p0\"",
        },
        {
            .member = PORT_LNKCTL2,
            .value = "\"port_lnkctl2\":0",
        },
        {
            .member = GPU_LNKCTL2,
            .value = "\"gpu_lnkctl2\":65535",
        },
        {
            .member = VERSION,
            .value = "\"version\":\"0123456789012345678901234567890\"",
        },
        {
            .member = TEXT,
            .value = "\"text\":\"\"",
        },
    };
    for (size_t i = 0; i < sizeof edges / sizeof edges[0]; i++) {
        PARSE(make(WITHOUT(edges[i].member), edges[i].value), true);
    }

    // The text: its line breaks stay, any other control code becomes '?', and so does a byte
    // outside ASCII, which json.c wrote as U+FFFD
    PARSE(make(WITHOUT(TEXT), "\"text\":\"one\\ntwo\\u001b[31m\\t\\r\\u007f\\u0001 \\ufffd \\\"q\\\" \\\\\""), true);
    CHECK(strcmp(record.text, "one\ntwo?[31m???? ? \"q\" \\") == 0);

    // Not a record at all
    PARSE("", false);
    PARSE("{}", false);
    PARSE("[]", false);
    PARSE("not a record", false);
    (void)snprintf(line, sizeof line, "%s\n\n", make(0, nullptr));
    PARSE(line, false);
    (void)snprintf(line, sizeof line, " %s", make(0, nullptr));
    PARSE(line, false);
    (void)snprintf(line, sizeof line, "%s%s", make(0, nullptr), "{}");
    PARSE(line, false);

    return check_summary();
}
