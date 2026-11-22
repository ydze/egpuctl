// host.c - v4's checks of the laptop around the eGPU. See host.h.

#include "host.h"

#include <string.h>
#include <unistd.h>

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

bool host_block_text_in_place(const char *text, size_t length)
{
    static constexpr size_t WANTED = sizeof HOST_BLOCK_TEXT - 2;   // without its line break
    size_t matched = 0;
    for (size_t i = 0; i < length; i++) {
        if (text[i] == '\0') {
            continue;   // $(<) drops NUL bytes
        }
        if (matched < WANTED) {
            if (text[i] != HOST_BLOCK_TEXT[matched]) {
                return false;
            }
            matched++;
        } else if (text[i] != '\n') {
            return false;   // only line breaks may follow, which $(<) removes
        }
    }
    return matched == WANTED;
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
