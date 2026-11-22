// test_record.c - unit tests for record_parse(): every member of the lock record, its type and
// range, which members come together, members it doesn't know, and the text it shows.
// check_status.py reads records on fake systems and checks whether their lock applies.

#include <limits.h>
#include <stdio.h>
#include <string.h>

#include "check.h"
#include "record.h"

// A record of a run that succeeded, member by member, in the order egpuctl writes them
enum : unsigned { V, VERSION, TIME, UPTIME, GPU, INODE, PORT, GEN, CLOCKS, OK, CODE, TEXT,
                  PORT_LNKCTL2, GPU_LNKCTL2, MEMBERS };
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
static_assert(sizeof members / sizeof members[0] == MEMBERS);

#define WITHOUT(member) (1u << (member))
// What a run that stopped before it found the GPU doesn't have
#define NO_GPU \
    (WITHOUT(GPU) | WITHOUT(INODE) | WITHOUT(PORT) | WITHOUT(PORT_LNKCTL2) \
     | WITHOUT(GPU_LNKCTL2))
#define FAILED "\"ok\":false,\"code\":\"no-gpu\""

static struct record record;
static char text[8192];

// The record without the members in SKIP, then MORE (nullptr: nothing) before its end
static const char *make(unsigned skip, const char *more)
{
    size_t used = 0;
    const char *comma = "";
    used += (size_t)snprintf(&text[used], sizeof text - used, "{");
    for (unsigned i = 0; i < MEMBERS; i++) {
        if ((skip & WITHOUT(i)) == 0) {
            used += (size_t)snprintf(&text[used], sizeof text - used, "%s%s", comma, members[i]);
            comma = ",";
        }
    }
    if (more != nullptr) {
        used += (size_t)snprintf(&text[used], sizeof text - used, "%s%s", comma, more);
    }
    (void)snprintf(&text[used], sizeof text - used, "}");
    return text;
}

// record_parse() must give WANT, and after a failure leave RECORD empty
static void check_parse(int line, const char *record_text, bool want)
{
    memset(&record, 0xa5, sizeof record);   // garbage, so what it doesn't clear shows up
    const bool ok = record_parse(record_text, &record);
    bool empty = true;
    for (size_t i = 0; i < sizeof record; i++) {
        empty = empty && ((const unsigned char *)&record)[i] == 0;
    }
    if (!check_that(ok == want && (ok || empty), line, "record_parse")) {
        printf("  [%.300s]\n  got %d%s, want %d\n", record_text, ok,
               !ok && !empty ? " (not cleared)" : "", want);
    }
}

#define PARSE(record_text, want) check_parse(__LINE__, record_text, want)

int main(void)
{
    // A run that succeeded, as egpuctl writes it
    PARSE(make(0, nullptr), true);
    CHECK(strcmp(record.version, "1.0.0-dev") == 0 && record.time == 1795432251
          && record.uptime == 754 && record.has_gpu && strcmp(record.gpu, "0000:03:00.0") == 0
          && record.inode == 9813 && strcmp(record.port, "0000:02:00.0") == 0 && record.gen == 4
          && strcmp(record.clocks, "none") == 0 && record.ok && strcmp(record.code, "done") == 0
          && strcmp(record.text, "Setup finished: Gen4 lock, clocks=none") == 0
          && record.has_lnkctl2 && record.port_lnkctl2 == 0x24 && record.gpu_lnkctl2 == 0x24);
    char line[sizeof text];
    (void)snprintf(line, sizeof line, "%s\n", make(0, nullptr));
    PARSE(line, true);   // with its line break

    // Every member is needed in a record of a run that succeeded
    for (unsigned i = 0; i < MEMBERS; i++) {
        PARSE(make(WITHOUT(i), nullptr), false);
    }

    // A run that failed: before it found the GPU, before it wrote the lock, or after
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE), FAILED), true);
    CHECK(!record.ok && !record.has_gpu && !record.has_lnkctl2 && record.gpu[0] == '\0'
          && strcmp(record.code, "no-gpu") == 0);
    PARSE(make(WITHOUT(PORT_LNKCTL2) | WITHOUT(GPU_LNKCTL2) | WITHOUT(OK) | WITHOUT(CODE),
               FAILED), true);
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
    PARSE(make(NO_GPU | WITHOUT(OK) | WITHOUT(CODE),
               FAILED ",\"port_lnkctl2\":36,\"gpu_lnkctl2\":36"), false);
    // ok exactly when the code is done
    PARSE(make(WITHOUT(CODE), "\"code\":\"busy\""), false);
    PARSE(make(WITHOUT(OK), "\"ok\":false"), false);

    // Members in another order, and ones it doesn't know, which it passes over
    PARSE(make(WITHOUT(V), "\"v\":1"), true);
    PARSE(make(0, "\"later\":\"x\",\"more\":{}"), false);   // but nothing nested
    PARSE(make(0, "\"later\":\"x\",\"more\":null,\"most\":[1]"), false);
    PARSE(make(0, "\"later\":\"x\",\"more\":null,\"most\":-1"), true);
    // A member twice
    PARSE(make(0, "\"gen\":4"), false);
    PARSE(make(0, "\"text\":\"again\""), false);
    PARSE(make(0, "\"later\":1,\"later\":2"), true);   // one it doesn't know may come twice

    // Types
    static const struct {
        unsigned member;
        const char *value;
    } wrong[] = {
        { V, "\"v\":\"1\"" },
        { V, "\"v\":true" },
        { VERSION, "\"version\":1" },
        { TIME, "\"time\":\"1795432251\"" },
        { TIME, "\"time\":null" },
        { UPTIME, "\"uptime\":false" },
        { GPU, "\"gpu\":null" },
        { INODE, "\"inode\":\"9813\"" },
        { PORT, "\"port\":2" },
        { GEN, "\"gen\":\"4\"" },
        { CLOCKS, "\"clocks\":0" },
        { OK, "\"ok\":1" },
        { OK, "\"ok\":\"true\"" },
        { CODE, "\"code\":null" },
        { TEXT, "\"text\":0" },
        { PORT_LNKCTL2, "\"port_lnkctl2\":\"36\"" },
        { GPU_LNKCTL2, "\"gpu_lnkctl2\":true" },
        // Ranges
        { V, "\"v\":0" },
        { V, "\"v\":2" },
        { VERSION, "\"version\":\"\"" },
        { VERSION, "\"version\":\"1.0.0\\n\"" },
        { VERSION, "\"version\":\"0123456789012345678901234567890123\"" },
        { TIME, "\"time\":-1" },
        { UPTIME, "\"uptime\":-1" },
        { INODE, "\"inode\":-1" },
        { GPU, "\"gpu\":\"0000:03:00.8\"" },
        { GPU, "\"gpu\":\"0000:03:00.0 \"" },
        { GPU, "\"gpu\":\"\"" },
        { PORT, "\"port\":\"02:00.0\"" },
        { GEN, "\"gen\":0" },
        { GEN, "\"gen\":5" },
        { CLOCKS, "\"clocks\":\"fast\"" },
        { CLOCKS, "\"clocks\":\"\"" },
        { CLOCKS, "\"clocks\":\"NONE\"" },
        { CODE, "\"code\":\"\"" },
        { CODE, "\"code\":\"Done\"" },
        { CODE, "\"code\":\"done \"" },
        { CODE, "\"code\":\"lock_lost\"" },
        { PORT_LNKCTL2, "\"port_lnkctl2\":65536" },
        { PORT_LNKCTL2, "\"port_lnkctl2\":-1" },
        { GPU_LNKCTL2, "\"gpu_lnkctl2\":65536" },
    };
    for (size_t i = 0; i < sizeof wrong / sizeof wrong[0]; i++) {
        PARSE(make(WITHOUT(wrong[i].member), wrong[i].value), false);
    }
    // ... and the ends of the ranges
    static const struct {
        unsigned member;
        const char *value;
    } edges[] = {
        { TIME, "\"time\":0" },
        { TIME, "\"time\":9223372036854775807" },
        { UPTIME, "\"uptime\":0" },
        { INODE, "\"inode\":0" },
        { INODE, "\"inode\":9223372036854775807" },
        { GEN, "\"gen\":1" },
        { CLOCKS, "\"clocks\":\"low\"" },
        { CLOCKS, "\"clocks\":\"p0\"" },
        { PORT_LNKCTL2, "\"port_lnkctl2\":0" },
        { GPU_LNKCTL2, "\"gpu_lnkctl2\":65535" },
        { VERSION, "\"version\":\"0123456789012345678901234567890\"" },
        { TEXT, "\"text\":\"\"" },
    };
    for (size_t i = 0; i < sizeof edges / sizeof edges[0]; i++) {
        PARSE(make(WITHOUT(edges[i].member), edges[i].value), true);
    }

    // The text: its line breaks stay, any other control code becomes '?', and so does a byte
    // outside ASCII, which json.c wrote as U+FFFD
    PARSE(make(WITHOUT(TEXT),
               "\"text\":\"one\\ntwo\\u001b[31m\\t\\r\\u007f\\u0001 \\ufffd \\\"q\\\" \\\\\""),
          true);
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
