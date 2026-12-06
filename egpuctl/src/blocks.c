/**
 * @file blocks.c
 * @brief Implementation of blocks.h: system --prepare and --restore, in v4's order.
 *
 * @details Implements blocks.h. Each of v4's steps has its function here, named after what it
 * does to the system, with v4's own test written above it: a file put in place or removed, the
 * parameters added or removed, the GRUB menu rebuilt, systemd and udev told to read their files
 * again. Every step checks first, so that a second run changes nothing, and a dry run takes the
 * same path but says what it would do. The files are read and written by files.c, the GRUB file
 * edited by grub.c. It runs for system --prepare and system --restore, and their dry runs.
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
#include "program.h"
#include "runlock.h"
#include "texts.h"

/**
 * @name What egpu-linklock v3 and v4 installed besides the blocks
 * Their boot service, a udev rule and a systemd unit, which restore removes, in v4's order, and
 * their copy of themselves, which restore leaves.
 */
/** @{ */
static constexpr char V4_RULE[] = "/etc/udev/rules.d/99-egpu-linklock.rules";
static constexpr char V4_UNIT[] = "/etc/systemd/system/egpu-linklock.service";
static constexpr char V4_COPY[] = "/usr/local/sbin/egpu-linklock";
/** @} */

/** @brief Time limit of daemon-reload in seconds (R1): systemd runs its generators again. */
static constexpr unsigned DAEMON_RELOAD_LIMIT = 60;

/** @brief Time limit of udevadm in seconds (R1): it only asks udev to read its rules again. */
static constexpr unsigned UDEV_RELOAD_LIMIT = 10;

/** @brief /etc/default/grub, as read; static, as it is 64 KB or more. */
static struct files_data grub;

/** @brief The block file or the softdep file, as read; static, as it is 64 KB or more. */
static struct files_data block;

/** @brief /etc/default/grub, as it is to be; static, as it is 64 KB or more. */
static char edited[GRUB_EDITED_SIZE];

/**
 * @brief Warns why a file couldn't be read, written or removed, in the C library's words.
 *
 * @details The warning comes before the failure, as v4's tools printed theirs before its message.
 * It is needed so that the user sees the reason, not only that it failed. It is used before each
 * failure of a file in this file.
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
 * @details v4's `[[ -f $GRUB_FILE ]] || die "$GRUB_FILE not found"`, with the file read whole
 * here. It is needed because both commands edit the file, and a dry run shows the lines it would
 * change. It is used by prepare and restore before the parameters are added or removed.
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
    /** Whether a file's text is this one, as host.h tells it. */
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
 * @details v4's `[[ -f $MODCONF && "$(<"$MODCONF")" == "$MODCONF_TEXT" ]]`, or else the file
 * written; the same for the softdep file. A dry run says it would write it. It is needed to put
 * each file in place once. It is used by prepare, for the block file, then the softdep file.
 *
 * @param[in] file     The file.
 * @param[in] dry_run  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file can't be written.
 */
static void put_file(const struct modprobe_file *file, bool dry_run)
{
    if (files_read(file->path, &block) == FILES_OK && file->in_place(block.data, block.length)) {
        output_info(TXT_PREPARE_IN_PLACE, file->name, file->path);
        return;
    }
    if (dry_run) {
        output_info(TXT_PREPARE_BLOCK_WOULD_CREATE, file->path);
        return;
    }
    const int error = files_write(file->path, file->text, file->length, &FILES_NEW);
    if (error != 0) {
        warn_error(file->path, error);
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_FILES_WRITE_FAILED, file->path);
    }
    output_info(TXT_PREPARE_BLOCK_CREATED, file->path);
}

/**
 * @brief For a dry run, shows each line of the GRUB file that the edit would change, as it would
 * read.
 *
 * @details v4's sed and awk each give one line for every line of the file, so the old file and
 * edited are read side by side; a line break that awk adds at the end changes no line. Any byte
 * that isn't printable ASCII shows as '?', so no control code from the file reaches the terminal,
 * and a line too long for a message is cut where its message is, which marks the cut (C2). It is
 * needed so that a dry run shows exactly what the edit would do. It is used by the dry runs of
 * prepare and restore.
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
 * @details v4's `grep -qF -- "$PARAMS" "$GRUB_FILE"`, or else the backup and sed -i. The backup,
 * as cp -a made it, has the old file's bytes, owner, group, permissions and times. A dry run says
 * what it would add, the lines it would change and the backup it would make. It is needed so that
 * the next boot has the boot blacklist and thunderbolt.clx=0. It is used by prepare, after the
 * files in /etc/modprobe.d.
 *
 * @param[in] dry_run  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file has no GRUB_CMDLINE_LINUX_DEFAULT, or the backup or the
 * edit fails.
 */
static void add_params(bool dry_run)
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
    if (dry_run) {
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
 * @details v4's `[[ -r $GRUB_CFG ]] && grep -qF -- "$PARAMS" "$GRUB_CFG"`, or else
 * update_grub_cfg. It is needed so that the parameters take hold at the next boot. It is used
 * last in prepare.
 *
 * @param[in] dry_run  Whether only to say what it would do.
 */
static void update_menu(bool dry_run)
{
    if (grub_menu_has_params()) {
        output_info(TXT_GRUB_MENU_UP_TO_DATE);
        return;
    }
    grub_update_menu(dry_run);
}

void blocks_prepare(const struct args *args)
{
    const bool dry_run = args->plan;
    host_preflight();
    // H7: a dry run changes nothing, so it takes no run lock.
    if (!dry_run) {
        runlock_take();
    }
    output_step(0, 0, dry_run ? TXT_PREPARE_STEP_DRY : TXT_PREPARE_STEP);
    read_grub();
    put_file(&BLOCK_FILE, dry_run);
    put_file(&SOFTDEP_FILE, dry_run);
    add_params(dry_run);
    update_menu(dry_run);
    if (dry_run) {
        output_closing(TXT_DRY_RUN_CLOSING);
        output_done(TXT_DRY_RUN_DONE);
    } else {
        output_closing(TXT_PREPARE_CLOSING);
        output_done(TXT_PREPARE_DONE);
    }
}

// ---- restore.

/**
 * @brief Removes a file, or for a dry run says it would.
 *
 * @details v4's `rm -f "$f" || die "Could not remove $f"; log "Removed $f"`. It is needed for
 * each file restore takes away. It is used by restore, for v4's boot service and the files in
 * /etc/modprobe.d.
 *
 * @param[in] path     The file.
 * @param[in] dry_run  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the file can't be removed.
 */
static void remove_file(const char *path, bool dry_run)
{
    if (dry_run) {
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
 * @brief Has systemd or udev read its files again, as v4 did.
 *
 * @details v4's `systemctl daemon-reload 2>/dev/null || true`, and the same for udevadm: what the
 * program prints on stdout shows, how it ends doesn't matter, and without the program nothing
 * happens. A dry run says it would run it. It is needed so that the boot service
 * removed is gone at once. It is used by restore, for systemctl, then udevadm.
 *
 * @param[in] program  systemctl or udevadm.
 * @param[in] args     Its arguments, ending with nullptr.
 * @param[in] limit    Its time limit, in seconds.
 * @param[in] dry_run  Whether only to say what it would do.
 */
static void reload(enum program program, const char *const args[], unsigned limit, bool dry_run)
{
    if (!program_installed(program)) {
        return;
    }
    if (dry_run) {
        program_would_run(program, args);
        return;
    }
    // Static, as it is 64 KB.
    static struct program_result result;
    (void)program_run(program, args, PROGRAM_STDOUT, limit, &result);
    program_show_output(&result);
}

/**
 * @brief Removes the parameters from /etc/default/grub where they are.
 *
 * @details v4's `grep -qF -- "$PARAMS" "$GRUB_FILE"`, then its awk, and the file written back. A
 * dry run shows the lines it would change instead. It is needed so that the next boot has neither
 * the boot blacklist nor thunderbolt.clx=0. It is used by restore, after the files in
 * /etc/modprobe.d.
 *
 * @param[in] dry_run  Whether only to say what it would do.
 *
 * @warning Stops egpuctl if the edit fails.
 */
static void remove_params(bool dry_run)
{
    if (!grub_has_params(grub.data, grub.length)) {
        output_info(TXT_RESTORE_PARAMS_ABSENT, GRUB_FILE);
        return;
    }
    size_t length = 0;
    if (!grub_remove_params(grub.data, grub.length, edited, sizeof edited, &length)) {
        output_fail(RESULT_FILE_WRITE_FAILED, TXT_GRUB_EDIT_FAILED, GRUB_FILE);
    }
    if (dry_run) {
        output_info(TXT_RESTORE_PARAMS_WOULD_REMOVE, GRUB_PARAMS);
        show_changed_lines(length);
        return;
    }
    write_grub(length);
    output_info(TXT_RESTORE_PARAMS_REMOVED, GRUB_PARAMS);
}

void blocks_restore(const struct args *args)
{
    const bool dry_run = args->plan;
    host_preflight();
    // H7: a dry run changes nothing, so it takes no run lock.
    if (!dry_run) {
        runlock_take();
    }

    output_step(0, 0, dry_run ? TXT_RESTORE_STEP_SETUP_DRY : TXT_RESTORE_STEP_SETUP);
    if (files_is_file(V4_RULE)) {
        remove_file(V4_RULE, dry_run);
    }
    if (files_is_file(V4_UNIT)) {
        remove_file(V4_UNIT, dry_run);
    }
    reload(PROGRAM_SYSTEMCTL, (const char *const[]){ "daemon-reload", nullptr }, DAEMON_RELOAD_LIMIT, dry_run);
    reload(PROGRAM_UDEVADM, (const char *const[]){ "control", "--reload", nullptr }, UDEV_RELOAD_LIMIT, dry_run);
    // v4 removed its copy as its last step. egpuctl leaves it, and says so here, with the rest
    // of what v3 and v4 installed.
    if (files_is_file(V4_COPY)) {
        if (dry_run) {
            output_info(TXT_RESTORE_COPY_WOULD_KEEP, V4_COPY);
        } else {
            output_info(TXT_RESTORE_COPY_KEPT, V4_COPY);
        }
    }

    output_step(0, 0, dry_run ? TXT_RESTORE_STEP_BLOCKS_DRY : TXT_RESTORE_STEP_BLOCKS);
    if (files_is_file(HOST_BLOCK_FILE)) {
        remove_file(HOST_BLOCK_FILE, dry_run);
    } else {
        output_info(TXT_RESTORE_BLOCK_ABSENT, HOST_BLOCK_FILE);
    }
    // The softdep file is prepare's own, which v4 never wrote: removed where it is, and nothing
    // said where it isn't, as for v4's boot service.
    if (files_is_file(HOST_SOFTDEP_FILE)) {
        remove_file(HOST_SOFTDEP_FILE, dry_run);
    }
    read_grub();
    remove_params(dry_run);
    // Always, as in v4.
    grub_update_menu(dry_run);

    if (dry_run) {
        output_closing(TXT_DRY_RUN_CLOSING);
        output_done(TXT_DRY_RUN_DONE);
    } else {
        output_closing(TXT_RESTORE_CLOSING);
        output_done(TXT_RESTORE_DONE);
    }
}
