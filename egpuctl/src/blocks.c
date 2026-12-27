/**
 * @file blocks.c
 * @brief Implementation of blocks.h: system --prepare and --restore.
 *
 * @details Implements blocks.h. Each change to the system has its function here, named after what
 * it does: a file put in place or removed, the parameters added or removed, the GRUB menu rebuilt.
 * Every step checks first, so that a second run changes nothing, except that restore always
 * rebuilds the GRUB menu; a plan takes the same path, but only says what it would do. The files are
 * read and written by files.c, the GRUB file edited by grub.c. It runs for system --prepare and
 * system --restore, and their plans.
 *
 * @see blocks.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "blocks.h"

#include <string.h>

#include "files.h"
#include "grub.h"
#include "host.h"
#include "output.h"
#include "runlock.h"
#include "texts.h"

/** @brief /etc/default/grub, as read; static, as it is 64 KB or more. */
static struct files_data grub;

/** @brief The block file or the softdep file, as read; static, as it is 64 KB or more. */
static struct files_data block;

/** @brief /etc/default/grub, as it is to be; static, as it is 64 KB or more. */
static char edited[GRUB_EDITED_SIZE];

/**
 * @brief Warns why a file couldn't be read, written or removed, in the C library's words.
 *
 * @details The warning comes right before the failure it explains. It is needed so that the user
 * sees the reason, not only that it failed. It is used before each failure here that has an errno.
 *
 * @param[in] path   The file.
 * @param[in] error  The errno of the failure.
 */
static void warn_error(const char *path, int error)
{
    output_warn(TXT_FILES_ERROR, path, strerror(error));
}

/**
 * @brief Reads /etc/default/grub whole into grub, or stops egpuctl.
 *
 * @details Reads the file whole, or stops egpuctl with the reason: the file missing, longer than
 * FILES_SIZE, or a read that failed. It is needed because both commands edit the file, and a plan
 * shows the lines it would change. It is used by prepare and restore before the parameters
 * are added or removed.
 *
 * @warning Stops egpuctl if the file is missing, too long or can't be read.
 */
static void read_grub(void)
{
    switch (files_read(GRUB_FILE, &grub)) {
    case FILES_OK:
        return;
    case FILES_MISSING:
        output_fail(RESULT_GRUB_FILE_MISSING, TXT_GRUB_FILE_MISSING, GRUB_FILE);
    case FILES_TOO_LONG:
        output_fail(RESULT_FILE_READ_FAILED, TXT_FILES_TOO_LONG, GRUB_FILE, FILES_SIZE / 1024);
    case FILES_FAILED:
        warn_error(GRUB_FILE, grub.error);
        output_fail(RESULT_FILE_READ_FAILED, TXT_FILES_READ_FAILED, GRUB_FILE);
    }
}

/**
 * @brief Writes the edited GRUB file whole, with the old one's owner, group and permissions, as
 * sed -i does.
 *
 * @details It is needed so that the edit changes only the file's text. It is used once the
 * parameters are added or removed in edited.
 *
 * @param[in] length  How many bytes of edited to write.
 *
 * @warning Stops egpuctl if the file can't be written.
 */
static void write_grub(size_t length)
{
    struct files_attributes attributes = grub.attributes;
    attributes.keep_times = false;
    const int error = files_write(GRUB_FILE, edited, length, &attributes);
    if (error != 0) {
        warn_error(GRUB_FILE, error);
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_GRUB_EDIT_FAILED, GRUB_FILE);
    }
}

// ---- prepare.

/** @brief One of the files in /etc/modprobe.d that prepare writes. */
struct modprobe_file {
    /** Its path. */
    const char *path;
    /** What it holds. */
    const char *text;
    /** The length of text, in bytes. */
    size_t length;
    /** The function of host.h that tells whether a file holds exactly text. */
    bool (*in_place)(const char *text, size_t length);
    /** Its name in what prepare says. */
    const char *name;
};

/** @brief The block file. */
static const struct modprobe_file BLOCK_FILE = {
    .path = HOST_BLOCK_FILE,
    .text = HOST_BLOCK_TEXT,
    .length = sizeof HOST_BLOCK_TEXT - 1,
    .in_place = host_block_text_in_place,
    .name = TXT_PREPARE_BLOCK,
};

/** @brief The softdep file. */
static const struct modprobe_file SOFTDEP_FILE = {
    .path = HOST_SOFTDEP_FILE,
    .text = HOST_SOFTDEP_TEXT,
    .length = sizeof HOST_SOFTDEP_TEXT - 1,
    .in_place = host_softdep_text_in_place,
    .name = TXT_PREPARE_SOFTDEP,
};

/**
 * @brief Writes a file in /etc/modprobe.d unless it already holds its text.
 *
 * @details Leaves a regular file alone where file->in_place() says it holds the text, and otherwise
 * writes the file whole, owned by root and 0644: "Created" where no regular file was there,
 * "Replaced" where one was that held anything else or couldn't be read. A plan says which it would
 * do. It is needed to put each file in place once, so that a second prepare changes nothing, and to
 * say when it overwrites a file. It is used by prepare, for the block file, then the softdep file.
 *
 * @param[in] file  The file.
 * @param[in] plan  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file can't be written.
 */
static void put_file(const struct modprobe_file *file, bool plan)
{
    const enum files_status status = files_read(file->path, &block);
    if (status == FILES_OK && file->in_place(block.data, block.length)) {
        output_info(TXT_PREPARE_IN_PLACE, file->name, file->path);
        return;
    }
    // A regular file is there, which may not be prepare's, so the user is told that it is replaced.
    const bool replaces = status != FILES_MISSING;
    if (plan) {
        output_info(replaces ? TXT_PREPARE_BLOCK_WOULD_REPLACE : TXT_PREPARE_BLOCK_WOULD_CREATE, file->path);
        return;
    }
    const int error = files_write(file->path, file->text, file->length, &FILES_NEW);
    if (error != 0) {
        warn_error(file->path, error);
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_FILES_WRITE_FAILED, file->path);
    }
    output_info(replaces ? TXT_PREPARE_BLOCK_REPLACED : TXT_PREPARE_BLOCK_CREATED, file->path);
}

/**
 * @brief For a plan, shows each line of the GRUB file that the edit would change, as it would
 * read.
 *
 * @details Both edits give one line for every line of the file, so the old file and edited are read
 * side by side; a line break that restore's edit adds at the end changes no line. Any byte that
 * isn't printable ASCII shows as '?', so no control code from the file reaches the terminal, and a
 * line too long for a message is cut, and its message says so (C2). It is needed so that a plan
 * shows exactly what the edit would do. It is used by the plans of prepare and restore.
 *
 * @param[in] length  How many bytes of edited hold the file as it would be.
 */
static void show_changed_lines(size_t length)
{
    size_t pos = 0;
    size_t old_pos = 0;
    size_t number = 0;
    const char *line = nullptr;
    size_t line_length = 0;
    while (grub_next_line(edited, length, &pos, &line, &line_length)) {
        number++;
        const char *old = nullptr;
        size_t old_length = 0;
        if (grub_next_line(grub.data, grub.length, &old_pos, &old, &old_length) && old_length == line_length && memcmp(old, line, line_length) == 0) {
            continue;
        }
        char shown[OUTPUT_MESSAGE_SIZE];
        const size_t n = line_length < sizeof shown - 1 ? line_length : sizeof shown - 1;
        for (size_t i = 0; i < n; i++) {
            const unsigned char c = (unsigned char)line[i];
            shown[i] = c >= 0x20 && c <= 0x7e ? (char)c : '?';
        }
        shown[n] = '\0';
        output_info(TXT_GRUB_LINE_WOULD_READ, number, shown);
    }
}

/**
 * @brief Adds the parameters to /etc/default/grub unless they are there, after a backup.
 *
 * @details Where the file doesn't have the parameters, it makes the backup, then writes the edited
 * file. The backup has the old file's bytes, owner, group, permissions and times, as cp -a makes
 * one. A plan says what it would add, the lines it would change and the backup it would make. It is
 * needed so that the next boot has the boot blacklist and thunderbolt.clx=0. It is used by prepare,
 * after the files in /etc/modprobe.d.
 *
 * @param[in] plan  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file has no GRUB_CMDLINE_LINUX_DEFAULT, or the backup or the
 * edit fails.
 */
static void add_params(bool plan)
{
    if (grub_has_params(grub.data, grub.length)) {
        output_info(TXT_PREPARE_PARAMS_IN_PLACE, GRUB_FILE);
        return;
    }
    if (!grub_has_cmdline(grub.data, grub.length)) {
        output_fail(RESULT_NO_GRUB_CMDLINE, TXT_GRUB_NO_CMDLINE, GRUB_FILE);
    }
    size_t length = 0;
    if (!grub_add_params(grub.data, grub.length, edited, sizeof edited, &length)) {
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_GRUB_EDIT_FAILED, GRUB_FILE);
    }
    if (plan) {
        output_info(TXT_PREPARE_PARAMS_WOULD_ADD, GRUB_PARAMS);
        show_changed_lines(length);
        output_info(TXT_PREPARE_BACKUP_WOULD, GRUB_BACKUP);
        return;
    }

    const int error = files_write(GRUB_BACKUP, grub.data, grub.length, &grub.attributes);
    if (error != 0) {
        warn_error(GRUB_BACKUP, error);
        output_fail(RESULT_BACKUP_FAILED, TXT_PREPARE_BACKUP_FAILED, GRUB_FILE);
    }
    write_grub(length);
    output_info(TXT_PREPARE_PARAMS_ADDED, GRUB_PARAMS);
    output_info(TXT_PREPARE_BACKUP_MADE, GRUB_BACKUP);
}

/**
 * @brief Rebuilds the GRUB menu unless it has the parameters already.
 *
 * @details Looks for the parameters in the menu first, and rebuilds it only where they are
 * missing, as a rebuild takes seconds and rewrites a file in /boot. It is needed so that the
 * parameters take hold at the next boot. It is used last in prepare.
 *
 * @param[in] plan  Whether only to say what it would do.
 */
static void update_menu(bool plan)
{
    if (grub_menu_has_params()) {
        output_info(TXT_GRUB_MENU_UP_TO_DATE);
        return;
    }
    grub_update_menu(plan);
}

void blocks_prepare(const struct args *args)
{
    const bool plan = args->plan;
    host_preflight();
    // H7: a plan changes nothing, so it takes no run lock.
    if (!plan) {
        runlock_take();
    }
    output_step(0, 0, plan ? TXT_PREPARE_STEP_PLAN : TXT_PREPARE_STEP);
    read_grub();
    put_file(&BLOCK_FILE, plan);
    put_file(&SOFTDEP_FILE, plan);
    add_params(plan);
    update_menu(plan);
    if (plan) {
        output_closing(TXT_PLAN_CLOSING);
        output_done(TXT_PLAN_DONE);
    } else {
        output_closing(TXT_PREPARE_CLOSING);
        output_done(TXT_PREPARE_DONE);
    }
}

// ---- restore.

/**
 * @brief Removes a file, or for a plan says it would; where it isn't there, says so.
 *
 * @details Removes the file, or a link to one at its path, and says so. Where no file is there,
 * or a folder or a device is, it says there is nothing to remove and leaves the path alone. It is
 * needed for each file restore takes away. It is used by restore, for the block file and the
 * softdep file.
 *
 * @param[in] path  The file.
 * @param[in] plan  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file can't be removed.
 */
static void remove_file(const char *path, bool plan)
{
    if (!files_is_file(path)) {
        output_info(TXT_RESTORE_BLOCK_ABSENT, path);
        return;
    }
    if (plan) {
        output_info(TXT_RESTORE_WOULD_REMOVE, path);
        return;
    }
    const int error = files_remove(path);
    if (error != 0) {
        warn_error(path, error);
        output_fail(RESULT_FILE_REMOVE_FAILED, TXT_FILES_REMOVE_FAILED, path);
    }
    output_info(TXT_RESTORE_REMOVED, path);
}

/**
 * @brief Removes the parameters from /etc/default/grub where they are.
 *
 * @details Where the file has the parameters, removes them from every line and writes the file
 * back. A plan shows the lines it would change instead. It is needed so that the next boot has
 * neither the boot blacklist nor thunderbolt.clx=0. It is used by restore, after the files in
 * /etc/modprobe.d.
 *
 * @param[in] plan  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the edit fails.
 */
static void remove_params(bool plan)
{
    if (!grub_has_params(grub.data, grub.length)) {
        output_info(TXT_RESTORE_PARAMS_ABSENT, GRUB_FILE);
        return;
    }
    size_t length = 0;
    if (!grub_remove_params(grub.data, grub.length, edited, sizeof edited, &length)) {
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_GRUB_EDIT_FAILED, GRUB_FILE);
    }
    if (plan) {
        output_info(TXT_RESTORE_PARAMS_WOULD_REMOVE, GRUB_PARAMS);
        show_changed_lines(length);
        return;
    }
    write_grub(length);
    output_info(TXT_RESTORE_PARAMS_REMOVED, GRUB_PARAMS);
}

void blocks_restore(const struct args *args)
{
    const bool plan = args->plan;
    host_preflight();
    // H7: a plan changes nothing, so it takes no run lock.
    if (!plan) {
        runlock_take();
    }

    output_step(0, 0, plan ? TXT_RESTORE_STEP_BLOCKS_PLAN : TXT_RESTORE_STEP_BLOCKS);
    remove_file(HOST_BLOCK_FILE, plan);
    // A computer that an older egpuctl set up has the block file alone: restore then says that the
    // softdep file isn't there, and goes on.
    remove_file(HOST_SOFTDEP_FILE, plan);
    read_grub();
    remove_params(plan);
    // Always, even where the GRUB file had no parameters: the menu may still hold them, or a part
    // of them, and the rebuild makes it match the file.
    grub_update_menu(plan);

    if (plan) {
        output_closing(TXT_PLAN_CLOSING);
        output_done(TXT_PLAN_DONE);
    } else {
        output_closing(TXT_RESTORE_CLOSING);
        output_done(TXT_RESTORE_DONE);
    }
}
