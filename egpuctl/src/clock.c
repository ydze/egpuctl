// clock.c - clock --lock CLOCKS and clock --unlock: the GPU's clocks through nvidia-smi. See
// clock.h.

#include "clock.h"

#include <stdio.h>
#include <string.h>
#include <time.h>

#include "egpu.h"
#include "host.h"
#include "link.h"
#include "nvidia.h"
#include "output.h"
#include "pcie.h"
#include "program.h"
#include "record.h"
#include "runlock.h"
#include "signals.h"
#include "texts.h"

// nvidia-smi's first call after a while wakes the GPU's firmware, which takes a few seconds; a
// call that hangs in the driver is stopped at the limit (R1). As link --lock's.
static constexpr unsigned SMI_LIMIT = 60;

// The driver's list, as nvidia.h reads it: one "MEMORY, GRAPHICS" line per pair, in MHz
static constexpr char LIST_QUERY[] = "--query-supported-clocks=memory,graphics";
static constexpr char LIST_FORMAT[] = "--format=csv,noheader,nounits";

// A pair of clocks as nvidia-smi takes it, "405,405": two numbers of up to 9 digits
static constexpr size_t RANGE_SIZE = sizeof "999999999,999999999";

// The record's text is a message, its result line's text.
static_assert(OUTPUT_MESSAGE_SIZE <= JSON_STRING_SIZE, "a message must fit the clock record");

// What the command was asked to do, and what it found
static struct {
    bool dry_run;
    enum clocks clocks;           // low, or none for --lock none and --unlock
    struct egpu egpu;
    long long inode;              // of the GPU's sysfs folder, for the record
    struct nvidia_clocks lowest;  // for low, once the driver's list is read
} task;

// TEXT into a buffer of SIZE bytes; the record's buffers fit what goes into them.
static void copy(char *to, size_t size, const char *text)
{
    (void)snprintf(to, size, "%s", text);
}

// ---- the clock record

// The clock record of this command, which ends with CODE and TEXT, as its result line gives
// them: output_fail()'s hook once a change is asked for, and the command's last word when it
// succeeds. A record that can't be written is a warning; the command's own result stands.
static void record_clocks(enum result_code code, const char *text)
{
    static struct clock_record record;   // static: it's over 2 KB
    const bool low = task.clocks == CLOCKS_LOW;
    record = (struct clock_record){
        .inode = task.inode,
        .memory = low ? task.lowest.memory : 0,
        .graphics = low ? task.lowest.graphics : 0,
        .ok = code == RESULT_DONE,
    };
    struct timespec now = {};
    (void)clock_gettime(CLOCK_REALTIME, &now);
    record.time = now.tv_sec;
    (void)clock_gettime(CLOCK_BOOTTIME, &now);   // seconds since boot, suspend included
    record.uptime = now.tv_sec;
    copy(record.version, sizeof record.version, EGPUCTL_VERSION);
    copy(record.gpu, sizeof record.gpu, task.egpu.gpu);
    copy(record.clocks, sizeof record.clocks, args_clocks_name(task.clocks));
    copy(record.code, sizeof record.code, result_name(code));
    copy(record.text, sizeof record.text, text);
    const int error = clock_record_write(&record);
    if (error != 0) {
        output_warn(TXT_CLOCK_RECORD_WRITE_FAILED, CLOCK_RECORD_FILE, strerror(error));
    }
}

// ---- the checks

// nvidia-smi runs only where status would run it (status.c): the driver loaded, nvidia-smi
// installed, and the GPU answering on a locked link. A failure stops the command with nothing
// changed, and leaves the clock record as it was.
static void check(const struct args *args)
{
    output_step(0, 0, task.dry_run ? TXT_CLOCK_STEP_CHECKS TXT_DRY_RUN_STEP
                                   : TXT_CLOCK_STEP_CHECKS);
    if (!host_driver_loaded()) {
        output_fail(RESULT_DRIVER_NOT_LOADED, TXT_CLOCK_NO_DRIVER);
    }
    if (!program_installed(PROGRAM_NVIDIA_SMI)) {
        output_fail(RESULT_NO_NVIDIA_SMI, TXT_CLOCK_NO_SMI);
    }
    const enum egpu_result found = egpu_find(args->gpu, &task.egpu);
    if (found != EGPU_FOUND) {
        egpu_fail(found, &task.egpu);
    }
    if (!record_inode(task.egpu.gpu, &task.inode)) {
        egpu_fail(EGPU_NOT_FOUND, &task.egpu);
    }
    if (!link_alive(&task.egpu)) {
        output_fail(RESULT_GPU_NOT_ANSWERING, TXT_CLOCK_NOT_ANSWERING, task.egpu.gpu);
    }
    struct link_state link;
    link_read(&task.egpu, &link);
    if (!link_locked(&link)) {
        output_fail(RESULT_LINK_NOT_LOCKED, TXT_CLOCK_NOT_LOCKED, task.egpu.gpu);
    }
    pcie_close();   // no register is read after this
    output_info(TXT_CLOCK_GPU, task.egpu.gpu);
}

// The first line of the program's output that starts at START, as args_show() shows it, into
// SHOWN
static void show_line(char shown[static ARGS_SHOWN_SIZE], const struct program_result *result,
                      size_t start)
{
    // One character more than args_show() shows, so a longer line still gets its "..."
    char line[ARGS_SHOWN_MAX + 2];
    size_t length = 0;
    while (start + length < result->length && result->output[start + length] != '\n'
           && length < sizeof line - 1) {
        line[length] = result->output[start + length];
        length++;
    }
    line[length] = '\0';
    args_show(shown, line);
}

// For low: the lowest memory clock the driver lists, and the lowest graphics clock it lists
// with that one, into task.lowest. Reading the list changes nothing, so a list that can't be
// read stops the command as a check does.
static void read_lowest(void)
{
    static struct program_result list;   // static: it's 64 KB
    const char *const args[] = { "-i", task.egpu.gpu, LIST_QUERY, LIST_FORMAT, nullptr };
    if (!program_run(PROGRAM_NVIDIA_SMI, args, PROGRAM_STDOUT, SMI_LIMIT, &list)) {
        program_show_output(&list);   // nvidia-smi's own words first, such as its error
        output_fail(RESULT_CLOCKS_UNREADABLE, TXT_CLOCK_LIST_FAILED);
    }
    size_t bad = 0;
    char shown[ARGS_SHOWN_SIZE];
    switch (nvidia_lowest_clocks(&list, &task.lowest, &bad)) {
    case NVIDIA_LIST_OK:
        break;
    case NVIDIA_LIST_CUT:
        output_fail(RESULT_CLOCKS_UNREADABLE, TXT_CLOCK_LIST_CUT);
    case NVIDIA_LIST_EMPTY:
        output_fail(RESULT_CLOCKS_UNREADABLE, TXT_CLOCK_LIST_EMPTY);
    case NVIDIA_LIST_BAD_LINE:
        show_line(shown, &list, bad);
        output_fail(RESULT_CLOCKS_UNREADABLE, TXT_CLOCK_LIST_BAD_LINE, shown);
    }
    output_info(TXT_CLOCK_LOWEST, task.lowest.memory, task.lowest.graphics);
}

// ---- the changes

// nvidia-smi -i GPU OPTION [VALUE], or in a plan "Would run nvidia-smi -i GPU OPTION [VALUE]":
// true if it exited with 0, as a plan always does. Each line it printed, stdout and stderr in
// the order written, is a message, before egpuctl's own words: it says what it set, or why it
// couldn't, in words of its own that egpuctl doesn't judge. VALUE may be nullptr.
[[nodiscard]] static bool run_smi(const char *option, const char *value)
{
    const char *const args[] = { "-i", task.egpu.gpu, option, value, nullptr };
    if (task.dry_run) {
        program_would_run(PROGRAM_NVIDIA_SMI, args);
        return true;
    }
    static struct program_result result;   // static: it's 64 KB
    const bool exited_0 =
        program_run(PROGRAM_NVIDIA_SMI, args, PROGRAM_STDOUT_STDERR, SMI_LIMIT, &result);
    program_show_output(&result);
    return exited_0;
}

// From here on the command changes the clocks: however it ends goes into the clock record, and
// the journal is on the disk first (R4). Then Ctrl+C and the termination signals are held to the
// end (R3, since step 20), so the command changes both clocks or neither: one that came is a
// warning at the end of a command that succeeded, and is dropped where it fails (finish()).
static void begin_changes(void)
{
    output_on_fail(record_clocks);
    output_sync();
    signals_hold();
}

// The memory clock, then the graphics clock, back at the driver's defaults, each tried whatever
// came of the other: true if both got there. One that didn't is a warning.
[[nodiscard]] static bool reset_both(void)
{
    const bool memory = run_smi("-rmc", nullptr);
    if (memory) {
        output_info(TXT_CLOCK_MEMORY_RESET);
    } else {
        output_warn(TXT_CLOCK_MEMORY_RESET_FAILED);
    }
    const bool graphics = run_smi("-rgc", nullptr);
    if (graphics) {
        output_info(TXT_CLOCK_GRAPHICS_RESET);
    } else {
        output_warn(TXT_CLOCK_GRAPHICS_RESET_FAILED);
    }
    return memory && graphics;
}

// low locks both clocks or neither (settled in step 19): where the memory clock, MEMORY, or the
// graphics clock couldn't be locked, both go back to the driver's defaults, the memory clock
// too where it was the one that failed, as nvidia-smi may have set it partway. Then the
// failure, which says whether they got there.
[[noreturn]] static void undo_lock(bool memory)
{
    if (memory) {
        output_warn(TXT_CLOCK_MEMORY_FAILED, task.lowest.memory);
    } else {
        output_warn(TXT_CLOCK_GRAPHICS_FAILED, task.lowest.graphics);
    }
    if (reset_both()) {
        output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_LOCK_UNDONE, task.lowest.memory,
                    task.lowest.graphics);
    }
    output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_LOCK_NOT_UNDONE, task.lowest.memory,
                task.lowest.graphics);
}

// low: the memory clock, then the graphics clock, each locked at its lowest; both, or neither
// (undo_lock())
static void lock_low(void)
{
    read_lowest();
    char memory[RANGE_SIZE];
    char graphics[RANGE_SIZE];
    (void)snprintf(memory, sizeof memory, "%u,%u", task.lowest.memory, task.lowest.memory);
    (void)snprintf(graphics, sizeof graphics, "%u,%u", task.lowest.graphics,
                   task.lowest.graphics);
    if (task.dry_run) {
        (void)run_smi("-lmc", memory);
        (void)run_smi("-lgc", graphics);
        output_info(TXT_CLOCK_WOULD_UNDO);
        return;
    }
    begin_changes();
    if (!run_smi("-lmc", memory)) {
        undo_lock(true);
    }
    output_info(TXT_CLOCK_MEMORY_LOCKED, task.lowest.memory);
    if (!run_smi("-lgc", graphics)) {
        undo_lock(false);
    }
    output_info(TXT_CLOCK_GRAPHICS_LOCKED, task.lowest.graphics);
}

// none and --unlock: both clocks back at the driver's defaults; one that didn't get there is a
// warning, then a failure.
static void reset(void)
{
    if (task.dry_run) {
        (void)run_smi("-rmc", nullptr);
        (void)run_smi("-rgc", nullptr);
        return;
    }
    begin_changes();
    if (!reset_both()) {
        output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_RESET_FAILED);
    }
}

// ---- the end

// The last message, the clock record and the journal's sync; with --json, the result line. A
// plan says what it would record instead, and that nothing was changed.
static void finish(void)
{
    if (task.dry_run) {
        output_info(TXT_CLOCK_WOULD_RECORD, CLOCK_RECORD_FILE);
        output_closing(TXT_DRY_RUN_CLOSING);
        output_done(TXT_DRY_RUN_DONE);
        return;
    }
    // A signal held since the first change: the command has done all it set out to, so it
    // finishes and says so; the signal is dropped as egpuctl exits, still holding it.
    const char *held = signals_held();
    char done[OUTPUT_MESSAGE_SIZE];
    if (task.clocks == CLOCKS_LOW) {
        if (held != nullptr) {
            output_warn(TXT_CLOCK_HELD_LOW, held);
        }
        (void)snprintf(done, sizeof done, TXT_CLOCK_DONE_LOW, task.lowest.memory,
                       task.lowest.graphics);
    } else {
        if (held != nullptr) {
            output_warn(TXT_CLOCK_HELD_NONE, held);
        }
        copy(done, sizeof done, TXT_CLOCK_DONE_NONE);
    }
    output_info("%s", done);
    output_on_fail(nullptr);   // the command has succeeded
    record_clocks(RESULT_DONE, done);
    output_sync();
    output_done("%s", done);
}

void clock_command(const struct args *args)
{
    task.dry_run = args->plan;
    task.clocks = args->action == ACTION_LOCK ? args->clocks : CLOCKS_NONE;

    host_preflight();
    if (!task.dry_run) {
        runlock_take();
    }
    check(args);
    output_step(0, 0, task.dry_run ? TXT_CLOCK_STEP TXT_DRY_RUN_STEP : TXT_CLOCK_STEP,
                args_clocks_name(task.clocks));
    if (task.clocks == CLOCKS_LOW) {
        lock_low();
    } else {
        reset();
    }
    finish();
}
