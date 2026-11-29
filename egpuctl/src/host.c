// host.c - v4's checks of the laptop around the eGPU. See host.h.

#include "host.h"

#include <string.h>
#include <unistd.h>

#include "args.h"
#include "files.h"
#include "output.h"
#include "program.h"
#include "sysfs.h"
#include "texts.h"

static constexpr char LOCKDOWN[] = "/sys/kernel/security/lockdown";
static constexpr char CMDLINE[] = "/proc/cmdline";
static constexpr char DRIVER_MODULE[] = "/sys/module/nvidia";

// What v4's grep calls looked for: the blacklist anywhere on the command line (grep -F), the
// block's first line at the start of a line (grep '^...')
static constexpr char BLACKLIST[] = "modprobe.blacklist=nvidia";
static constexpr char BLOCK_LINE[] = "install nvidia /bin/false";

// Room for any /proc/cmdline, the kernel's command line (2 KB on x86) with what a bootconfig
// adds to it (32 KB at most), and for any block file someone would write. A file that doesn't
// fit holds no block, as one that can't be read.
static constexpr size_t FILE_SIZE = 65536;
static char file_text[FILE_SIZE];

// systemctl asks systemd, which answers at once unless it hangs (R1)
static constexpr unsigned SYSTEMCTL_LIMIT = 10;

// modprobe --show-depends reads its configuration and the module indexes and prints, within
// milliseconds (R1)
static constexpr unsigned SHOW_DEPENDS_LIMIT = 10;

const char *const host_modules[HOST_MODULES] = { "nvidia", "nvidia_modeset", "nvidia_drm",
                                                 "nvidia_uvm" };

void host_preflight(void)
{
    if (geteuid() != 0) {
        output_fail(RESULT_NOT_ROOT, TXT_PREFLIGHT_NOT_ROOT);
    }
    // v4: [[ -r $ld ]] && grep -qE '\[(integrity|confidentiality)\]' "$ld". A lockdown file that
    // can't be read doesn't stop it.
    char text[256];
    if (sysfs_read(LOCKDOWN, text, sizeof text) == SYSFS_OK
        && sysfs_lockdown_blocks_writes(text)) {
        output_fail(RESULT_LOCKDOWN, TXT_PREFLIGHT_LOCKDOWN);
    }
}

bool host_cmdline_blacklists(const char *cmdline)
{
    return strstr(cmdline, BLACKLIST) != nullptr;
}

bool host_block_text_blocks(const char *text)
{
    const char *line = text;
    for (;;) {
        if (strncmp(line, BLOCK_LINE, sizeof BLOCK_LINE - 1) == 0) {
            return true;
        }
        line = strchr(line, '\n');
        if (line == nullptr) {
            return false;
        }
        line++;
    }
}

// "$(<FILE)" == WANTED, for LENGTH bytes of TEXT as the file and WANTED, which ends with one line
// break, its LENGTH including it
[[nodiscard]] static bool text_in_place(const char *text, size_t length, const char *wanted,
                                        size_t wanted_length)
{
    const size_t without_break = wanted_length - 1;
    size_t matched = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] == '\0') {
            continue;   // $(<) drops NUL bytes
        }
        if (matched < without_break) {
            if (text[i] != wanted[matched]) {
                return false;
            }
            matched++;
        } else if (text[i] != '\n') {
            return false;   // only line breaks may follow, which $(<) removes
        }
    }
    return matched == without_break;
}

bool host_block_text_in_place(const char *text, size_t length)
{
    return text_in_place(text, length, HOST_BLOCK_TEXT, sizeof HOST_BLOCK_TEXT - 1);
}

bool host_softdep_text_in_place(const char *text, size_t length)
{
    return text_in_place(text, length, HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 1);
}

bool host_boot_blacklist_active(void)
{
    return sysfs_read(CMDLINE, file_text, sizeof file_text) == SYSFS_OK
           && host_cmdline_blacklists(file_text);
}

bool host_block_file_active(void)
{
    // v4's [[ -f ]] follows a link, and modprobe does too.
    return sysfs_read_followed(HOST_BLOCK_FILE, file_text, sizeof file_text) == SYSFS_OK
           && host_block_text_blocks(file_text);
}

bool host_driver_loaded(void)
{
    return sysfs_kind(DRIVER_MODULE, true) == SYSFS_DIRECTORY;   // v4's [[ -d ]]
}

bool host_warn_conflicts(void)
{
    // v4: systemctl is-enabled supergfxd.service >/dev/null 2>&1 ||
    //     systemctl is-active supergfxd.service >/dev/null 2>&1
    // Without systemctl, both failed in v4, and quietly.
    if (!program_installed(PROGRAM_SYSTEMCTL)) {
        return false;
    }
    static struct program_result result;   // static: it's over 8 KB
    const bool found =
        program_run(PROGRAM_SYSTEMCTL, (const char *const[]){ "is-enabled", "supergfxd.service",
                                                              nullptr },
                    PROGRAM_DISCARD, SYSTEMCTL_LIMIT, &result)
        || program_run(PROGRAM_SYSTEMCTL, (const char *const[]){ "is-active", "supergfxd.service",
                                                                 nullptr },
                       PROGRAM_DISCARD, SYSTEMCTL_LIMIT, &result);
    if (found) {
        output_warn(TXT_HOST_SUPERGFXD_1);
        output_warn(TXT_HOST_SUPERGFXD_2);
        output_warn(TXT_HOST_SUPERGFXD_3);
    }
    return found;
}

// ---- whether the block works

// LINE, LENGTH bytes, starts with WORD
[[nodiscard]] static bool starts_with(const char *line, size_t length, const char *word)
{
    const size_t n = strlen(word);
    return length >= n && memcmp(line, word, n) == 0;
}

// The one of host_modules that NAME, LENGTH bytes, names, or nullptr. A module's name is its
// file's up to the first '.', with '-' for '_', as kmod reads it (path_to_modname()).
[[nodiscard]] static const char *nvidia_module(const char *name, size_t length)
{
    for (size_t i = 0; i < HOST_MODULES; i++) {
        const char *module = host_modules[i];
        size_t at = 0;
        while (at < length && module[at] != '\0'
               && (name[at] == module[at] || (name[at] == '-' && module[at] == '_'))) {
            at++;
        }
        if (module[at] == '\0' && (at == length || name[at] == '.')) {
            return module;
        }
    }
    return nullptr;
}

// What one line of modprobe --show-depends says, LENGTH bytes at LINE
[[nodiscard]] static struct host_depends_verdict judge_line(const char *line, size_t length,
                                                            bool *install)
{
    static constexpr char INSMOD[] = "insmod ";
    static constexpr char BUILTIN[] = "builtin ";
    static constexpr char INSTALL[] = "install ";
    static constexpr char BLOCKING[] = "install /bin/false";
    struct host_depends_verdict verdict = { .depends = HOST_DEPENDS_BLOCKED, .line = line,
                                            .line_length = length };
    if (starts_with(line, length, INSMOD)) {
        // "insmod PATH OPTIONS": the module's file is the last part of PATH
        const char *path = line + sizeof INSMOD - 1;
        const char *end = memchr(path, ' ', length - (sizeof INSMOD - 1));
        const size_t path_length = end != nullptr ? (size_t)(end - path)
                                                  : length - (sizeof INSMOD - 1);
        const char *file = path;
        for (size_t i = 0; i < path_length; i++) {
            if (path[i] == '/') {
                file = path + i + 1;
            }
        }
        verdict.module = nvidia_module(file, path_length - (size_t)(file - path));
        if (path_length == 0) {
            verdict.depends = HOST_DEPENDS_UNKNOWN;
        } else if (verdict.module != nullptr) {
            verdict.depends = HOST_DEPENDS_LOADS;
        }
    } else if (starts_with(line, length, BUILTIN)) {
        // "builtin NAME"
        verdict.module = nvidia_module(line + sizeof BUILTIN - 1, length - (sizeof BUILTIN - 1));
        if (length == sizeof BUILTIN - 1) {
            verdict.depends = HOST_DEPENDS_UNKNOWN;
        } else if (verdict.module != nullptr) {
            verdict.depends = HOST_DEPENDS_LOADS;
        }
    } else if (starts_with(line, length, INSTALL)) {
        // "install COMMAND OPTIONS": only /bin/false, which fails, blocks the load
        *install = true;
        if (!starts_with(line, length, BLOCKING)
            || (length > sizeof BLOCKING - 1 && line[sizeof BLOCKING - 1] != ' ')) {
            verdict.depends = HOST_DEPENDS_UNKNOWN;
        }
    } else {
        verdict.depends = HOST_DEPENDS_UNKNOWN;
    }
    return verdict;
}

struct host_depends_verdict host_parse_depends(const char *output, size_t length)
{
    struct host_depends_verdict unknown = { .depends = HOST_DEPENDS_BLOCKED };
    bool install = false;
    size_t at = 0;
    while (at < length) {
        const char *line = output + at;
        const char *end = memchr(line, '\n', length - at);
        const size_t line_length = end != nullptr ? (size_t)(end - line) : length - at;
        at += line_length + 1;
        const struct host_depends_verdict verdict = judge_line(line, line_length, &install);
        if (verdict.depends == HOST_DEPENDS_LOADS) {
            return verdict;
        }
        if (verdict.depends == HOST_DEPENDS_UNKNOWN && unknown.depends == HOST_DEPENDS_BLOCKED) {
            unknown = verdict;
        }
    }
    if (unknown.depends == HOST_DEPENDS_UNKNOWN) {
        return unknown;
    }
    if (!install) {
        return (struct host_depends_verdict){ .depends = HOST_DEPENDS_UNKNOWN };
    }
    return (struct host_depends_verdict){ .depends = HOST_DEPENDS_BLOCKED };
}

// Whether the block file and the softdep file hold what prepare writes there, as prepare tests
// them, so prepare would change neither. modprobe follows a link, as files_read() does.
[[nodiscard]] static bool prepare_files_in_place(void)
{
    static struct files_data file;   // static: it's over 64 KB
    return files_read(HOST_BLOCK_FILE, &file) == FILES_OK
           && host_block_text_in_place(file.data, file.length)
           && files_read(HOST_SOFTDEP_FILE, &file) == FILES_OK
           && host_softdep_text_in_place(file.data, file.length);
}

// The warning for a line of what modprobe printed that egpuctl can't judge
static void warn_line(const char *module, const struct host_depends_verdict *verdict)
{
    if (verdict->line == nullptr) {
        output_warn(TXT_HOST_UNCHECKED_NO_INSTALL, module);
        return;
    }
    // args_show() takes a C string; a longer line is cut where it would be shown anyway.
    char line[ARGS_SHOWN_MAX + 2];
    const size_t n = verdict->line_length < sizeof line - 1 ? verdict->line_length
                                                            : sizeof line - 1;
    memcpy(line, verdict->line, n);
    line[n] = '\0';
    char shown[ARGS_SHOWN_SIZE];
    args_show(shown, line);
    output_warn(TXT_HOST_UNCHECKED_LINE, module, shown);
}

enum host_block host_check_block(void)
{
    if (!program_installed(PROGRAM_MODPROBE)) {
        output_warn(TXT_HOST_UNCHECKED_NO_MODPROBE);
        return HOST_BLOCK_UNKNOWN;
    }
    static struct program_result result;   // static: it's over 8 KB
    for (size_t i = 0; i < HOST_MODULES; i++) {
        const char *module = host_modules[i];
        // Its stderr isn't read: kmod warns there about lines of its configuration it passes over,
        // while what it would do goes to stdout.
        (void)program_run(PROGRAM_MODPROBE,
                          (const char *const[]){ "--show-depends", module, nullptr },
                          PROGRAM_STDOUT, SHOW_DEPENDS_LIMIT, &result);
        if (result.end != PROGRAM_EXITED) {
            output_warn(TXT_HOST_UNCHECKED_ENDED, module);
            return HOST_BLOCK_UNKNOWN;
        }
        if (result.status != 0) {
            output_warn(TXT_HOST_UNCHECKED_EXIT, module, result.status);
            return HOST_BLOCK_UNKNOWN;
        }
        if (result.cut) {
            output_warn(TXT_HOST_UNCHECKED_CUT, module);
            return HOST_BLOCK_UNKNOWN;
        }
        const struct host_depends_verdict verdict = host_parse_depends(result.output,
                                                                       result.length);
        switch (verdict.depends) {
        case HOST_DEPENDS_BLOCKED:
            continue;
        case HOST_DEPENDS_LOADS:
            output_warn(TXT_HOST_BLOCK_SKIPPED, module, verdict.module);
            if (prepare_files_in_place()) {
                output_warn(TXT_HOST_BLOCK_FIX_OTHER, module);
            } else {
                output_warn(TXT_HOST_BLOCK_FIX, HOST_BLOCK_FILE, HOST_SOFTDEP_FILE);
            }
            return HOST_BLOCK_SKIPPED;
        case HOST_DEPENDS_UNKNOWN:
            warn_line(module, &verdict);
            return HOST_BLOCK_UNKNOWN;
        }
    }
    return HOST_BLOCK_WORKS;
}
