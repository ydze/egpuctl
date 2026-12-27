/**
 * @file clock.c
 * @brief Implementation of clock.h: the checks, the driver's list, the changes through nvidia-smi,
 * and the clock record.
 *
 * @details Implements clock.h, in the order the command runs: the checks, which stop it with
 * nothing changed; for low, the driver's list of clocks read for its lowest pair; then the
 * changes, each one nvidia-smi call, and the end. Once the first change is asked for, output.c's
 * hook writes the clock record whenever the command fails, and the end writes it when it
 * succeeds. A plan takes the same path, but each nvidia-smi call that would change a clock is
 * only shown. It runs for clock --lock, clock --unlock and their plans.
 *
 * @see clock.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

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

/**
 * @brief Time limit of each nvidia-smi call in seconds (R1), as link --lock's.
 *
 * @details nvidia-smi's first call after a while wakes the GPU's firmware, which takes a few
 * seconds; a call that hangs in the driver is stopped at the limit.
 */
static constexpr unsigned SMI_LIMIT = 60;

/**
 * @name The query of the driver's list
 * The arguments that ask nvidia-smi for the list as nvidia.h reads it: one "MEMORY, GRAPHICS"
 * line per pair, in MHz, without a header or units.
 */
/** @{ */
static constexpr char LIST_QUERY[] = "--query-supported-clocks=memory,graphics";
static constexpr char LIST_FORMAT[] = "--format=csv,noheader,nounits";
/** @} */

/** @brief Size of a pair of clocks as nvidia-smi takes it, "405,405": two of up to 9 digits. */
static constexpr size_t RANGE_SIZE = sizeof "999999999,999999999";

// The record's text is a message, its result line's text.
static_assert(OUTPUT_MESSAGE_SIZE <= JSON_STRING_SIZE, "a message must fit the clock record");

/** @brief What the command was asked to do, and what it found. */
static struct {
    /** Whether it is a plan. */
    bool plan;
    /** Its CLOCKS: low, or none for --lock none and --unlock. */
    enum clocks clocks;
    /** The eGPU. */
    struct egpu egpu;
    /** The inode number of the GPU's sysfs folder, for the record. */
    long long inode;
    /** For low, the lowest pair, once the driver's list is read. */
    struct nvidia_clocks lowest;
} task;

/**
 * @brief Copies @p text into a buffer of @p size bytes.
 *
 * @details The record's buffers fit what goes into them. It is used to fill the record and the
 * last message.
 *
 * @param[out] to    Receives the text.
 * @param[in]  size  The size of @p to.
 * @param[in]  text  The text, NUL-terminated.
 */
static void copy(char *to, size_t size, const char *text)
{
    (void)snprintf(to, size, "%s", text);
}

// ---- The clock record.

/**
 * @brief Writes the clock record of this command, which ends with @p code and @p text.
 *
 * @details @p code and @p text are as the command's result line gives them. A record that can't be
 * written is a warning; the command's own result stands. It is needed so that status and the tray
 * see what the command set. It is output_fail()'s hook once a change is asked for, and is called at
 * the end of a command that succeeds.
 *
 * @param[in] code  The command's result.
 * @param[in] text  Its result line's text.
 */
static void record_clocks(enum result_code code, const char *text)
{
    // Static, as it is over 2 KB.
    static struct clock_record record;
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
    // Seconds since boot, suspend included.
    (void)clock_gettime(CLOCK_BOOTTIME, &now);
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

// ---- The checks.

/**
 * @brief Checks that nvidia-smi may run: only where status would run it (status.c).
 *
 * @details The driver must be loaded, nvidia-smi installed, the eGPU found, and the GPU answering
 * on a locked link. No register is read after this, so pcie.c is closed. It is needed because
 * waking a GPU on a link that isn't locked can change the link's speed, which resets the computer.
 * It is used first in the command, after the run lock.
 *
 * @param[in] args  The command line: the GPU given with --gpu, if any.
 *
 * @warning Stops the command where a check fails, with nothing changed and the clock record left
 * as it was.
 */
static void check(const struct args *args)
{
    output_step(0, 0, task.plan ? TXT_CLOCK_STEP_CHECKS TXT_PLAN_STEP : TXT_CLOCK_STEP_CHECKS);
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
    pcie_close();
    output_info(TXT_CLOCK_GPU, task.egpu.gpu);
}

/**
 * @brief Gives the line of the program's output that starts at @p start, as args_show() shows it.
 *
 * @details Takes one character more than args_show() shows, so a longer line still gets its
 * "...". It is needed so that a line of the list egpuctl can't read is shown safely. It is used
 * when the driver's list has a bad line.
 *
 * @param[out] shown   Receives the line as shown.
 * @param[in]  result  The program's output.
 * @param[in]  start   Where the line starts in it.
 */
static void show_line(char shown[static ARGS_SHOWN_SIZE], const struct program_result *result, size_t start)
{
    char line[ARGS_SHOWN_MAX + 2];
    size_t length = 0;
    while (start + length < result->length && result->output[start + length] != '\n' && length < sizeof line - 1) {
        line[length] = result->output[start + length];
        length++;
    }
    line[length] = '\0';
    args_show(shown, line);
}

/**
 * @brief For low, reads the driver's list for its lowest pair, into task.lowest.
 *
 * @details Finds the lowest memory clock the driver lists, and the lowest graphics clock it lists
 * with that one. Where nvidia-smi fails, what it printed on stdout, such as its error, is shown
 * first. It is needed so that low locks only clocks the driver says it supports. It is used by
 * lock_low(), before the changes.
 *
 * @warning Stops the command where the list can't be read; reading it changes nothing, so this
 * stops the command as a check does.
 */
static void read_lowest(void)
{
    // Static, as it is 64 KB.
    static struct program_result list;
    const char *const args[] = { "-i", task.egpu.gpu, LIST_QUERY, LIST_FORMAT, nullptr };
    if (!program_run(PROGRAM_NVIDIA_SMI, args, PROGRAM_STDOUT, SMI_LIMIT, &list)) {
        program_show_output(&list);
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

// ---- The changes.

/**
 * @brief Runs nvidia-smi -i GPU OPTION [VALUE], or in a plan says it would.
 *
 * @details Each line nvidia-smi printed, stdout and stderr in the order written, is a message,
 * before egpuctl's own words: it says what it set, or why it couldn't, in words of its own that
 * egpuctl doesn't judge. It is needed for every change to the clocks. It is used for each -lmc,
 * -lgc, -rmc and -rgc.
 *
 * @param[in] option  The option, such as "-lmc".
 * @param[in] value   Its value, such as "405,405", or nullptr.
 *
 * @retval true   nvidia-smi exited with 0, or it is a plan.
 * @retval false  It didn't.
 */
[[nodiscard]] static bool run_smi(const char *option, const char *value)
{
    const char *const args[] = { "-i", task.egpu.gpu, option, value, nullptr };
    if (task.plan) {
        program_would_run(PROGRAM_NVIDIA_SMI, args);
        return true;
    }
    // Static, as it is 64 KB.
    static struct program_result result;
    const bool exited_0 = program_run(PROGRAM_NVIDIA_SMI, args, PROGRAM_STDOUT_STDERR, SMI_LIMIT, &result);
    program_show_output(&result);
    return exited_0;
}

/**
 * @brief Marks the start of the changes.
 *
 * @details From here on, however the command ends goes into the clock record, and the journal is
 * on the disk first (R4). Then Ctrl+C and the termination signals are held to the end (R3), so the
 * command changes both clocks or neither: one that came is a warning at the end of a command that
 * succeeds (finish()), and is dropped where it fails. It is used right before the first change.
 */
static void begin_changes(void)
{
    output_on_fail(record_clocks);
    output_sync();
    signals_hold();
}

/**
 * @brief Puts the memory clock, then the graphics clock, back at the driver's defaults.
 *
 * @details Each is tried whatever came of the other; one that didn't get there is a warning. It
 * is needed for none, --unlock, and the undoing of a low that failed. It is used by reset() and
 * undo_lock().
 *
 * @retval true   Both got there.
 * @retval false  One didn't.
 */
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

/**
 * @brief Undoes a low that failed: both clocks go back to the driver's defaults, then the command
 * fails.
 *
 * @details low locks both clocks or neither: where the memory clock or the graphics clock couldn't
 * be locked, both go back, the memory clock too where it was the one that failed, as nvidia-smi may
 * have changed it before it failed. The failure then says whether they got there. It is used by
 * lock_low() where -lmc or -lgc fails.
 *
 * @param[in] memory  Whether the memory clock failed; the graphics clock if false.
 */
[[noreturn]] static void undo_lock(bool memory)
{
    if (memory) {
        output_warn(TXT_CLOCK_MEMORY_FAILED, task.lowest.memory);
    } else {
        output_warn(TXT_CLOCK_GRAPHICS_FAILED, task.lowest.graphics);
    }
    if (reset_both()) {
        output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_LOCK_UNDONE, task.lowest.memory, task.lowest.graphics);
    }
    output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_LOCK_NOT_UNDONE, task.lowest.memory, task.lowest.graphics);
}

/**
 * @brief clock --lock low: the memory clock, then the graphics clock, each locked at its lowest.
 *
 * @details Both, or neither (undo_lock()). A plan shows the two calls, and says it would undo
 * them if either failed. It is needed for clock --lock low. It is used by clock_command() for low.
 */
static void lock_low(void)
{
    read_lowest();
    char memory[RANGE_SIZE];
    char graphics[RANGE_SIZE];
    (void)snprintf(memory, sizeof memory, "%u,%u", task.lowest.memory, task.lowest.memory);
    (void)snprintf(graphics, sizeof graphics, "%u,%u", task.lowest.graphics, task.lowest.graphics);
    if (task.plan) {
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

/**
 * @brief clock --lock none and clock --unlock: both clocks back at the driver's defaults.
 *
 * @details One that didn't get there is a warning, then a failure. A plan shows the two calls. It
 * is needed for none and --unlock. It is used by clock_command() for them.
 *
 * @warning Stops the command if a clock didn't get back to the driver's default.
 */
static void reset(void)
{
    if (task.plan) {
        (void)run_smi("-rmc", nullptr);
        (void)run_smi("-rgc", nullptr);
        return;
    }
    begin_changes();
    if (!reset_both()) {
        output_fail(RESULT_CLOCKS_NOT_SET, TXT_CLOCK_RESET_FAILED);
    }
}

// ---- The end.

/**
 * @brief Ends the command: the last message, the clock record and the journal's sync; with
 * --json, the result line.
 *
 * @details A signal held since the first change is a warning: the command has done all it set
 * out to, so it finishes and says so, and the signal is dropped as egpuctl exits, still holding
 * it. A plan says what it would record instead, and that nothing was changed. It is used last in
 * clock_command(), once the changes succeeded.
 */
static void finish(void)
{
    if (task.plan) {
        output_info(TXT_CLOCK_WOULD_RECORD, CLOCK_RECORD_FILE);
        output_closing(TXT_PLAN_CLOSING);
        output_done(TXT_PLAN_DONE);
        return;
    }
    const char *held = signals_held();
    char done[OUTPUT_MESSAGE_SIZE];
    if (task.clocks == CLOCKS_LOW) {
        if (held != nullptr) {
            output_warn(TXT_CLOCK_HELD_LOW, held);
        }
        (void)snprintf(done, sizeof done, TXT_CLOCK_DONE_LOW, task.lowest.memory, task.lowest.graphics);
    } else {
        if (held != nullptr) {
            output_warn(TXT_CLOCK_HELD_NONE, held);
        }
        copy(done, sizeof done, TXT_CLOCK_DONE_NONE);
    }
    output_info("%s", done);
    // The command has succeeded.
    output_on_fail(nullptr);
    record_clocks(RESULT_DONE, done);
    output_sync();
    output_done("%s", done);
}

void clock_command(const struct args *args)
{
    task.plan = args->plan;
    task.clocks = args->action == ACTION_LOCK ? args->clocks : CLOCKS_NONE;

    host_preflight();
    if (!task.plan) {
        runlock_take();
    }
    check(args);
    output_step(0, 0, task.plan ? TXT_CLOCK_STEP TXT_PLAN_STEP : TXT_CLOCK_STEP, args_clocks_name(task.clocks));
    if (task.clocks == CLOCKS_LOW) {
        lock_low();
    } else {
        reset();
    }
    finish();
}
