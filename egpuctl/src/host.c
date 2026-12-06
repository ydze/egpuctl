/**
 * @file host.c
 * @brief Implementation of host.h: v4's checks of the laptop, made from sysfs, /proc and what
 * systemctl and modprobe say.
 *
 * @details Implements host.h. The checks read their files with sysfs.c's safe reads into one
 * buffer, large enough for any kernel command line or block file; systemctl and modprobe run
 * through program.c, with short time limits. Judging what "modprobe --show-depends" printed is
 * kept apart from running it, so that the unit tests and the fuzzer can give it any output. Keeping
 * v4's checks of the laptop in one file is needed so that a review can compare them with v4's
 * functions one by one. It runs whenever a command checks the laptop around the eGPU.
 *
 * @see host.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "host.h"

#include <string.h>
#include <unistd.h>

#include "args.h"
#include "files.h"
#include "output.h"
#include "program.h"
#include "sysfs.h"
#include "texts.h"

/**
 * @name Paths
 * The files the checks read: the lockdown mode, the kernel command line, and the driver's module
 * folder, which is there while the driver is loaded.
 */
/** @{ */
static constexpr char LOCKDOWN[] = "/sys/kernel/security/lockdown";
static constexpr char CMDLINE[] = "/proc/cmdline";
static constexpr char DRIVER_MODULE[] = "/sys/module/nvidia";
/** @} */

/**
 * @name What v4's grep calls looked for
 * The blacklist anywhere on the command line (grep -F), and the block's first line at the start
 * of a line (grep '^...').
 */
/** @{ */
static constexpr char BLACKLIST[] = "modprobe.blacklist=nvidia";
static constexpr char BLOCK_LINE[] = "install nvidia /bin/false";
/** @} */

/**
 * @brief Room for any /proc/cmdline, and for any block file someone would write.
 *
 * @details The kernel's command line is 2 KB at most on x86, and a bootconfig adds 32 KB at most
 * to it. A file that doesn't fit holds no block, as one that can't be read.
 */
static constexpr size_t FILE_SIZE = 65536;

/** @brief The buffer the checks read /proc/cmdline and the block file into. */
static char file_text[FILE_SIZE];

/** @brief Time limit of systemctl in seconds: systemd answers at once unless it hangs (R1). */
static constexpr unsigned SYSTEMCTL_LIMIT = 10;

/**
 * @brief Time limit of "modprobe --show-depends", in seconds (R1).
 *
 * @details It reads its configuration and the module indexes and prints, within milliseconds.
 */
static constexpr unsigned SHOW_DEPENDS_LIMIT = 10;

const char *const host_modules[HOST_MODULES] = { "nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm" };

void host_preflight(void)
{
    if (geteuid() != 0) {
        output_fail(RESULT_NOT_ROOT, TXT_PREFLIGHT_NOT_ROOT);
    }
    // v4: [[ -r $ld ]] && grep -qE '\[(integrity|confidentiality)\]' "$ld". A lockdown file that
    // can't be read doesn't stop it.
    char text[256];
    if (sysfs_read(LOCKDOWN, text, sizeof text) == SYSFS_OK && sysfs_lockdown_blocks_writes(text)) {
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

/**
 * @brief Tells whether a file holds @p wanted as bash's "$(<FILE)" == WANTED compares them.
 *
 * @details Compares the file's bytes with @p wanted without its last line break, after dropping
 * the NUL bytes and allowing any line breaks at the end, as bash's $(<) drops and removes them. It
 * is needed so that system --prepare judges a file it would write exactly as v4 judged it. It is
 * used for the block file and the softdep file.
 *
 * @param[in] text           The file's bytes; not NUL-terminated.
 * @param[in] length         How many there are.
 * @param[in] wanted         What the file should hold, ending with one line break.
 * @param[in] wanted_length  Its length, the line break included.
 *
 * @retval true   The file holds @p wanted, as bash compares it.
 * @retval false  It holds anything else.
 *
 * @pre @p wanted_length is at least 1.
 */
[[nodiscard]] static bool text_in_place(const char *text, size_t length, const char *wanted, size_t wanted_length)
{
    const size_t without_break = wanted_length - 1;
    size_t matched = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] == '\0') {
            // $(<) drops NUL bytes.
            continue;
        }
        if (matched < without_break) {
            if (text[i] != wanted[matched]) {
                return false;
            }
            matched++;
        } else if (text[i] != '\n') {
            // Only line breaks may follow, which $(<) removes.
            return false;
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
    return sysfs_read(CMDLINE, file_text, sizeof file_text) == SYSFS_OK && host_cmdline_blacklists(file_text);
}

bool host_block_file_active(void)
{
    // v4's [[ -f ]] follows a link, and modprobe does too.
    return sysfs_read_followed(HOST_BLOCK_FILE, file_text, sizeof file_text) == SYSFS_OK && host_block_text_blocks(file_text);
}

bool host_driver_loaded(void)
{
    // v4's [[ -d ]].
    return sysfs_kind(DRIVER_MODULE, true) == SYSFS_DIRECTORY;
}

bool host_warn_conflicts(void)
{
    // v4: systemctl is-enabled supergfxd.service >/dev/null 2>&1 ||
    //     systemctl is-active supergfxd.service >/dev/null 2>&1
    // Without systemctl, both failed in v4, and quietly.
    if (!program_installed(PROGRAM_SYSTEMCTL)) {
        return false;
    }
    // Static: it's 64 KB.
    static struct program_result result;
    const bool found = program_run(PROGRAM_SYSTEMCTL, (const char *const[]){ "is-enabled", "supergfxd.service", nullptr }, PROGRAM_DISCARD, SYSTEMCTL_LIMIT, &result) || program_run(PROGRAM_SYSTEMCTL, (const char *const[]){ "is-active", "supergfxd.service", nullptr }, PROGRAM_DISCARD, SYSTEMCTL_LIMIT, &result);
    if (found) {
        output_warn(TXT_HOST_SUPERGFXD_1);
        output_warn(TXT_HOST_SUPERGFXD_2);
        output_warn(TXT_HOST_SUPERGFXD_3);
    }
    return found;
}

// ---- Whether the block works.

/**
 * @brief Tells whether @p line starts with @p word.
 *
 * @details Compares the first bytes of the line, which isn't NUL-terminated, with the word. It is
 * needed to tell the kinds of lines kmod prints apart. It is used for each line of what
 * "modprobe --show-depends" printed.
 *
 * @param[in] line    The line; not NUL-terminated.
 * @param[in] length  Its length in bytes.
 * @param[in] word    The word, NUL-terminated.
 *
 * @retval true   The line starts with @p word.
 * @retval false  It doesn't.
 */
[[nodiscard]] static bool starts_with(const char *line, size_t length, const char *word)
{
    const size_t n = strlen(word);
    return length >= n && memcmp(line, word, n) == 0;
}

/**
 * @brief Gives the one of host_modules that a module's file or name names, or nullptr.
 *
 * @details A module's name is its file's up to the first '.', with '-' read as '_', as kmod reads
 * it (path_to_modname()). It is needed to tell whether a line of modprobe's loads one of the four
 * modules the block blocks. It is used for each insmod and builtin line.
 *
 * @param[in] name    The file's name, or the module's; not NUL-terminated.
 * @param[in] length  Its length in bytes.
 *
 * @return The module, as host_modules holds it; nullptr if @p name names none of the four.
 */
[[nodiscard]] static const char *nvidia_module(const char *name, size_t length)
{
    for (size_t i = 0; i < HOST_MODULES; i++) {
        const char *module = host_modules[i];
        size_t at = 0;
        while (at < length && module[at] != '\0' && (name[at] == module[at] || (name[at] == '-' && module[at] == '_'))) {
            at++;
        }
        if (module[at] == '\0' && (at == length || name[at] == '.')) {
            return module;
        }
    }
    return nullptr;
}

/**
 * @brief Judges one line of what "modprobe --show-depends" printed.
 *
 * @details An insmod or builtin line of one of the four modules loads it; an install line blocks
 * the load only if it runs /bin/false, which fails; any other line is one egpuctl can't judge. It
 * is needed so that each kind of line kmod prints is judged by its own rule. It is used for each
 * line by host_parse_depends().
 *
 * @param[in]  line     The line; not NUL-terminated.
 * @param[in]  length   Its length in bytes.
 * @param[out] install  Set to true if the line is an install line; left as it is otherwise.
 *
 * @return The verdict for this line, with the line in it.
 */
[[nodiscard]] static struct host_depends_verdict judge_line(const char *line, size_t length, bool *install)
{
    static constexpr char INSMOD[] = "insmod ";
    static constexpr char BUILTIN[] = "builtin ";
    static constexpr char INSTALL[] = "install ";
    static constexpr char BLOCKING[] = "install /bin/false";
    struct host_depends_verdict verdict = {
        .depends = HOST_DEPENDS_BLOCKED,
        .line = line,
        .line_length = length,
    };
    if (starts_with(line, length, INSMOD)) {
        // "insmod PATH OPTIONS": the module's file is the last part of PATH.
        const char *path = line + sizeof INSMOD - 1;
        const char *end = memchr(path, ' ', length - (sizeof INSMOD - 1));
        const size_t path_length = end != nullptr ? (size_t)(end - path) : length - (sizeof INSMOD - 1);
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
        // "builtin NAME".
        verdict.module = nvidia_module(line + sizeof BUILTIN - 1, length - (sizeof BUILTIN - 1));
        if (length == sizeof BUILTIN - 1) {
            verdict.depends = HOST_DEPENDS_UNKNOWN;
        } else if (verdict.module != nullptr) {
            verdict.depends = HOST_DEPENDS_LOADS;
        }
    } else if (starts_with(line, length, INSTALL)) {
        // "install COMMAND OPTIONS": only /bin/false, which fails, blocks the load.
        *install = true;
        if (!starts_with(line, length, BLOCKING) || (length > sizeof BLOCKING - 1 && line[sizeof BLOCKING - 1] != ' ')) {
            verdict.depends = HOST_DEPENDS_UNKNOWN;
        }
    } else {
        verdict.depends = HOST_DEPENDS_UNKNOWN;
    }
    return verdict;
}

struct host_depends_verdict host_parse_depends(const char *output, size_t length)
{
    struct host_depends_verdict unknown = {
        .depends = HOST_DEPENDS_BLOCKED,
    };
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
        return (struct host_depends_verdict){
            .depends = HOST_DEPENDS_UNKNOWN,
        };
    }
    return (struct host_depends_verdict){
        .depends = HOST_DEPENDS_BLOCKED,
    };
}

/**
 * @brief Tells whether the block file and the softdep file hold what system --prepare writes.
 *
 * @details Reads both files, following a link as modprobe does, and tests them as prepare does,
 * so that prepare would change neither. It is needed to say what would fix a block modprobe gets
 * past: prepare, or a look at what else gets past it. It is used when modprobe would load one of
 * the four modules.
 *
 * @retval true   Both hold what prepare writes.
 * @retval false  Either holds anything else, or can't be read.
 */
[[nodiscard]] static bool prepare_files_in_place(void)
{
    // Static: it's over 64 KB.
    static struct files_data file;
    return files_read(HOST_BLOCK_FILE, &file) == FILES_OK && host_block_text_in_place(file.data, file.length) && files_read(HOST_SOFTDEP_FILE, &file) == FILES_OK && host_softdep_text_in_place(file.data, file.length);
}

/**
 * @brief Warns about a line of what modprobe printed that egpuctl can't judge, or about no install
 * line at all.
 *
 * @details Shows the line as args_show() shows an argument, so that whatever it holds can't
 * disturb the terminal or the journal; a longer line is cut where it would be shown anyway. It is
 * needed so that the user sees what modprobe said. It is used when host_parse_depends() found
 * such a line.
 *
 * @param[in] module   The module asked for.
 * @param[in] verdict  The verdict, with the line that decided it.
 */
static void warn_line(const char *module, const struct host_depends_verdict *verdict)
{
    if (verdict->line == nullptr) {
        output_warn(TXT_HOST_UNCHECKED_NO_INSTALL, module);
        return;
    }
    // args_show() takes a C string; a longer line is cut where it would be shown anyway.
    char line[ARGS_SHOWN_MAX + 2];
    const size_t n = verdict->line_length < sizeof line - 1 ? verdict->line_length : sizeof line - 1;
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
    // Static: it's 64 KB.
    static struct program_result result;
    for (size_t i = 0; i < HOST_MODULES; i++) {
        const char *module = host_modules[i];
        // Its stderr isn't read: kmod warns there about lines of its configuration it passes over,
        // while what it would do goes to stdout.
        (void)program_run(PROGRAM_MODPROBE, (const char *const[]){ "--show-depends", module, nullptr }, PROGRAM_STDOUT, SHOW_DEPENDS_LIMIT, &result);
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
        const struct host_depends_verdict verdict = host_parse_depends(result.output, result.length);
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
