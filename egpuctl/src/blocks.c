// blocks.c - the driver autoload blocks: system --prepare and --restore, in v4's order. See
// blocks.h.

#include "blocks.h"

#include <string.h>

#include "files.h"
#include "grub.h"
#include "host.h"
#include "output.h"
#include "program.h"
#include "runlock.h"
#include "texts.h"

// What egpu-linklock v3 and v4 installed besides the blocks: their boot service, which restore
// removes, in v4's order, and their copy of themselves, which restore leaves (settled in step 10)
static constexpr char V4_RULE[] = "/etc/udev/rules.d/99-egpu-linklock.rules";
static constexpr char V4_UNIT[] = "/etc/systemd/system/egpu-linklock.service";
static constexpr char V4_COPY[] = "/usr/local/sbin/egpu-linklock";

// Time limits (R1): daemon-reload runs systemd's generators again, which takes a moment;
// udevadm only asks udev to read its rules again.
static constexpr unsigned DAEMON_RELOAD_LIMIT = 60;
static constexpr unsigned UDEV_RELOAD_LIMIT = 10;

// Static: each is 64 KB or more
static struct files_data grub;          // /etc/default/grub, as read
static struct files_data block;         // the block file or the softdep file, as read
static char edited[GRUB_EDITED_SIZE];   // /etc/default/grub, as it is to be

// Why a file couldn't be read, written or removed, in the C library's words: a warning before
// the failure, as v4's tools printed theirs before its message
static void warn_error(const char *path, int error)
{
    output_warn(TXT_FILES_ERROR, path, strerror(error));
}

// v4's [[ -f $GRUB_FILE ]] || die "$GRUB_FILE not found", with the file read whole here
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

// Writes LENGTH bytes of the edited GRUB file whole, with the old one's owner, group and
// permissions, as sed -i does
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

// ---- prepare

// One of the files in /etc/modprobe.d that prepare writes: its path, what it holds, its test,
// and its name in what prepare says
struct modprobe_file {
    const char *path;
    const char *text;
    size_t length;
    bool (*in_place)(const char *text, size_t length);
    const char *name;
};

static const struct modprobe_file BLOCK_FILE = {
    HOST_BLOCK_FILE, HOST_BLOCK_TEXT, sizeof HOST_BLOCK_TEXT - 1, host_block_text_in_place,
    TXT_PREPARE_BLOCK,
};
static const struct modprobe_file SOFTDEP_FILE = {
    HOST_SOFTDEP_FILE, HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 1,
    host_softdep_text_in_place, TXT_PREPARE_SOFTDEP,
};

// v4: [[ -f $MODCONF && "$(<"$MODCONF")" == "$MODCONF_TEXT" ]], or else the file written; the
// same for the softdep file (since step 17)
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

// For a dry run: each line of the GRUB file that the edit, LENGTH bytes in edited, would change,
// as it would read. v4's sed and awk each give one line for every line of the file, so the two
// are read side by side; a line break that awk adds at the end changes no line. Any byte that
// isn't printable ASCII shows as '?', so no control code from the file reaches the terminal.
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
        if (grub_next_line(grub.data, grub.length, &old_pos, &old, &old_length)
            && old_length == line_length && memcmp(old, line, line_length) == 0) {
            continue;
        }
        // A longer line is cut where its message is, which marks the cut (C2).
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

// v4: grep -qF -- "$PARAMS" "$GRUB_FILE", or else the backup and sed -i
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

    // cp -a: the old file's bytes, owner, group, permissions and times
    const int error = files_write(GRUB_BACKUP, grub.data, grub.length, &grub.attributes);
    if (error != 0) {
        warn_error(GRUB_BACKUP, error);
        output_fail(RESULT_BACKUP_FAILED, TXT_PREPARE_BACKUP_FAILED, GRUB_FILE);
    }
    write_grub(length);
    output_info(TXT_PREPARE_PARAMS_ADDED, GRUB_PARAMS);
    output_info(TXT_PREPARE_BACKUP_MADE, GRUB_BACKUP);
}

// v4: [[ -r $GRUB_CFG ]] && grep -qF -- "$PARAMS" "$GRUB_CFG", or else update_grub_cfg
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
    if (!dry_run) {
        runlock_take();   // H7: a dry run changes nothing, so it takes none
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

// ---- restore

// v4: rm -f "$f" || die "Could not remove $f"; log "Removed $f". A dry run says it would.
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

// v4's systemctl daemon-reload 2>/dev/null || true, and the same for udevadm: what it prints on
// stdout shows, how it ends doesn't matter, and without the program nothing happens. A dry run
// says it would run it.
static void reload(enum program program, const char *const args[], unsigned limit, bool dry_run)
{
    if (!program_installed(program)) {
        return;
    }
    if (dry_run) {
        program_would_run(program, args);
        return;
    }
    static struct program_result result;   // static: it's over 8 KB
    (void)program_run(program, args, PROGRAM_STDOUT, limit, &result);
    program_show_output(&result);
}

// v4: grep -qF -- "$PARAMS" "$GRUB_FILE", then its awk, and the file written back. A dry run
// shows the lines it would change instead.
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
    if (!dry_run) {
        runlock_take();   // H7: a dry run changes nothing, so it takes none
    }

    output_step(0, 0, dry_run ? TXT_RESTORE_STEP_SETUP_DRY : TXT_RESTORE_STEP_SETUP);
    if (files_is_file(V4_RULE)) {
        remove_file(V4_RULE, dry_run);
    }
    if (files_is_file(V4_UNIT)) {
        remove_file(V4_UNIT, dry_run);
    }
    reload(PROGRAM_SYSTEMCTL, (const char *const[]){ "daemon-reload", nullptr },
           DAEMON_RELOAD_LIMIT, dry_run);
    reload(PROGRAM_UDEVADM, (const char *const[]){ "control", "--reload", nullptr },
           UDEV_RELOAD_LIMIT, dry_run);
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
    // prepare's own file since step 17, which v4 never wrote: removed where it is, and nothing
    // said where it isn't, as for v4's boot service
    if (files_is_file(HOST_SOFTDEP_FILE)) {
        remove_file(HOST_SOFTDEP_FILE, dry_run);
    }
    read_grub();
    remove_params(dry_run);
    grub_update_menu(dry_run);   // always, as in v4

    if (dry_run) {
        output_closing(TXT_DRY_RUN_CLOSING);
        output_done(TXT_DRY_RUN_DONE);
    } else {
        output_closing(TXT_RESTORE_CLOSING);
        output_done(TXT_RESTORE_DONE);
    }
}
