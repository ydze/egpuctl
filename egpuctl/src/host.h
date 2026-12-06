/**
 * @file host.h
 * @brief v4's checks of the laptop around the eGPU: root and kernel lockdown, the driver autoload
 * blocks, whether the driver is loaded, and software that fights over the eGPU.
 *
 * @details Checks that egpuctl runs as root and that kernel lockdown allows PCI register writes
 * (v4's preflight()); whether the boot blacklist and the block file are in place, and whether
 * modprobe would get past the block; whether the NVIDIA driver is loaded; and whether supergfxd
 * is enabled or running. It also holds what system --prepare writes into the block file and the
 * softdep file. These checks are needed because the link can only be locked safely while the
 * driver has not loaded, and only these blocks keep it from loading before link --lock loads it on
 * purpose. They are used at the start of every command that looks at the system, by link and
 * clock before they change anything, by status to show the blocks, and by system --prepare to
 * judge the files it writes.
 *
 * @see host.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_HOST_H
#define EGPUCTL_HOST_H

#include <stddef.h>

/**
 * @brief The block for apps and nvidia-modprobe, which system --prepare writes (v4's MODCONF).
 *
 * @details It keeps v4's name, so v4 and egpuctl see the same block.
 */
constexpr char HOST_BLOCK_FILE[] = "/etc/modprobe.d/egpu-linklock.conf";

/**
 * @brief What system --prepare writes into the block file: v4's MODCONF_TEXT byte for byte.
 *
 * @details It ends with the line break that v4's printf '%s\n' adds. With v4's own text, v4 and
 * egpuctl each find the other's block in place, so switching between them changes nothing. It
 * isn't in texts.h: it is what the file holds, which v4 compares byte for byte, not a message.
 */
constexpr char HOST_BLOCK_TEXT[] =
    "# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock uninstall\".\n"
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
    "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n"
    "# loads the driver on purpose with \"modprobe --ignore-install\".\n"
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n";

/**
 * @brief What makes the install lines of the block file apply to a module with a softdep; system
 * --prepare writes it too.
 *
 * @details modprobe skips a module's install line when the module has a softdep, any at all, and
 * of the softdep lines for a module it takes only the first. It reads its files sorted by name
 * across its folders, with modules.softdep, which depmod writes from the modules' own softdeps,
 * among them (kmod 34's libkmod-config.c and libkmod-module.c). nvidia.ko 620 has a softdep of its
 * own, and nvidia-utils.conf adds another. This file's name sorts before both, so its empty
 * softdeps come first, and modprobe runs the install lines again.
 */
constexpr char HOST_SOFTDEP_FILE[] = "/etc/modprobe.d/egpuctl-softdep.conf";

/**
 * @brief What system --prepare writes into the softdep file.
 *
 * @details It is byte for byte the file the user put there by hand on Nov 28, 2026, so that
 * prepare finds it in place. It isn't in texts.h, as HOST_BLOCK_TEXT isn't.
 */
constexpr char HOST_SOFTDEP_TEXT[] =
    "# Written by \"egpuctl prepare\"; removed by \"egpuctl undo\".\n"
    "# modprobe skips a module's \"install\" line (egpu-linklock.conf) when the module has a softdep,\n"
    "# and it uses only the first softdep line it finds for a module, reading its files sorted by\n"
    "# name. nvidia.ko 620 brings its own softdep (modules.softdep), and\n"
    "# nvidia-utils.conf adds another. These empty ones come first, as this file's name sorts\n"
    "# before both, so the install lines apply again. \"egpuctl run\" loads the modules with\n"
    "# \"modprobe --ignore-install\", which skips their softdeps either way.\n"
    "softdep nvidia pre:\n"
    "softdep nvidia_modeset pre:\n"
    "softdep nvidia_drm pre:\n"
    "softdep nvidia_uvm pre:\n";

/**
 * @brief Stops egpuctl unless it runs as root and kernel lockdown allows PCI register writes, as
 * v4's preflight().
 *
 * @details Checks the effective user, then the lockdown mode in /sys/kernel/security/lockdown; a
 * lockdown file that can't be read doesn't stop it. v4 also checked that setpci was installed;
 * egpuctl has libpci built in. It is needed so that a command stops at its start, with v4's
 * message, before it has read or changed anything. It is used at the start of link, clock, status
 * and system.
 */
void host_preflight(void);

/**
 * @brief Tells whether the boot blacklist is active in this boot, as v4's cmdline_active().
 *
 * @details Reads /proc/cmdline and looks for "modprobe.blacklist=nvidia" in it. It is needed
 * because the blacklist keeps the driver from loading at boot, before link --lock can lock the
 * link. It is used by status to show the blocks, and by link --lock to explain a driver that is
 * already loaded.
 *
 * @retval true   The kernel command line holds the blacklist.
 * @retval false  It doesn't, or it can't be read.
 */
[[nodiscard]] bool host_boot_blacklist_active(void);

/**
 * @brief Tells whether the block for apps and nvidia-modprobe is in place, as v4's
 * modconf_active().
 *
 * @details Reads HOST_BLOCK_FILE, following a link as v4's test and modprobe do, and looks for a
 * line that starts "install nvidia /bin/false". It is needed because the block keeps apps from
 * loading the driver through nvidia-modprobe, which ignores the boot blacklist. It is used by
 * status to show the blocks, and by link --lock in its checks and to explain a driver that is
 * already loaded.
 *
 * @retval true   The block file holds the block's line.
 * @retval false  It doesn't, or it can't be read.
 */
[[nodiscard]] bool host_block_file_active(void);

/**
 * @brief Tells whether the NVIDIA driver is loaded, as v4's driver_loaded().
 *
 * @details Looks whether /sys/module/nvidia is a directory. It is needed because the link can
 * only be locked or unlocked safely while the driver isn't loaded, and the clocks only set while
 * it is. It is used by link --lock and link --unlock in their checks, by clock, and by status.
 *
 * @retval true   The driver is loaded.
 * @retval false  It isn't.
 */
[[nodiscard]] bool host_driver_loaded(void);

/**
 * @brief Warns when supergfxd is enabled or running, with v4's three warnings, as v4's
 * warn_conflicts().
 *
 * @details Asks systemctl whether supergfxd.service is enabled, then whether it is active; without
 * systemctl, it finds nothing, quietly, as v4 did. It is needed because supergfxd treats the eGPU
 * as a built-in GPU: it tries to load the driver and changes its power management. It is used by
 * status.
 *
 * @retval true   supergfxd is enabled or running, and the warnings were shown.
 * @retval false  It is neither, or systemctl isn't installed.
 */
[[nodiscard]] bool host_warn_conflicts(void);

/**
 * @brief Tells whether a kernel command line holds the boot blacklist.
 *
 * @details Looks for "modprobe.blacklist=nvidia" anywhere in @p cmdline, as v4's grep -F did. It
 * is needed apart from host_boot_blacklist_active() so that the unit tests can give it any text.
 * It is used by host_boot_blacklist_active().
 *
 * @param[in] cmdline  The text of /proc/cmdline, NUL-terminated.
 *
 * @retval true   It holds the blacklist.
 * @retval false  It doesn't.
 */
[[nodiscard]] bool host_cmdline_blacklists(const char *cmdline);

/**
 * @brief Tells whether a block file's text holds the block.
 *
 * @details Looks for a line that starts "install nvidia /bin/false", as v4's grep '^...' did. It
 * is needed apart from host_block_file_active() so that the unit tests can give it any text. It is
 * used by host_block_file_active().
 *
 * @param[in] text  The file's text, NUL-terminated.
 *
 * @retval true   A line starts with the block's line.
 * @retval false  None does.
 */
[[nodiscard]] bool host_block_text_blocks(const char *text);

/**
 * @brief Tells whether the block file holds what system --prepare writes, as prepare tests it.
 *
 * @details Compares @p text with HOST_BLOCK_TEXT as v4's "$(<"$MODCONF")" == "$MODCONF_TEXT"
 * did: once bash's $(<) has dropped the NUL bytes and removed the line breaks at the end. It is
 * needed so that prepare leaves alone a block that is already in place, v4's or its own. It is
 * used by system --prepare, and when the block doesn't work, to say what would fix it.
 *
 * @param[in] text    The file's bytes; not NUL-terminated.
 * @param[in] length  How many there are.
 *
 * @retval true   The file holds HOST_BLOCK_TEXT, as bash compares it.
 * @retval false  It holds anything else.
 */
[[nodiscard]] bool host_block_text_in_place(const char *text, size_t length);

/**
 * @brief Tells whether the softdep file holds what system --prepare writes, as prepare tests it.
 *
 * @details Compares @p text with HOST_SOFTDEP_TEXT as host_block_text_in_place() compares the
 * block file. It is needed so that prepare leaves alone a softdep file that is already in place.
 * It is used by system --prepare, and when the block doesn't work, to say what would fix it.
 *
 * @param[in] text    The file's bytes; not NUL-terminated.
 * @param[in] length  How many there are.
 *
 * @retval true   The file holds HOST_SOFTDEP_TEXT, as bash would compare it.
 * @retval false  It holds anything else.
 */
[[nodiscard]] bool host_softdep_text_in_place(const char *text, size_t length);

// ---- Whether the block works, as modprobe itself tells it.

/** @brief How many modules the block file blocks. */
constexpr size_t HOST_MODULES = 4;

/** @brief The modules the block file blocks, in v4's order (its NV_MODULES). */
extern const char *const host_modules[HOST_MODULES];

/**
 * @brief What one module's "modprobe --show-depends MODULE" says.
 *
 * @details That is modprobe's dry run: it lists what a load of the module would do, one line each,
 * as kmod prints them: "insmod PATH OPTIONS" for a module it would load from its file, "install
 * COMMAND OPTIONS" for one whose install line it would run instead, "builtin NAME" for one built
 * into the kernel.
 */
enum host_depends {
    /** An install line, each of them /bin/false, and no line loads one of the four modules. */
    HOST_DEPENDS_BLOCKED,
    /** A line loads one of the four: an insmod of its file, or builtin. */
    HOST_DEPENDS_LOADS,
    /**
     * A line kmod doesn't print, an install line that runs anything but /bin/false, or no
     * install line at all.
     */
    HOST_DEPENDS_UNKNOWN,
};

/** @brief What host_parse_depends() found, and the line that decided it. */
struct host_depends_verdict {
    /** What modprobe would do. */
    enum host_depends depends;
    /** For HOST_DEPENDS_LOADS: the one of host_modules it would load. */
    const char *module;
    /** The line that decided it, in the output; nullptr for no install line. */
    const char *line;
    /** The length of line. */
    size_t line_length;
};

/**
 * @brief Judges what "modprobe --show-depends" printed for one module.
 *
 * @details Judges each line as enum host_depends says. A loaded module wins over a line egpuctl
 * can't judge, and the first of each counts. It is needed to tell from modprobe itself whether a
 * load would get past the block, which a look at the block file can't tell. It is used by
 * host_check_block(), and by the unit tests and the fuzzer, which give it any output.
 *
 * @param[in] output  What modprobe printed, its line breaks at the end removed; not
 *                    NUL-terminated.
 * @param[in] length  Its length in bytes.
 *
 * @return The verdict, and the line that decided it.
 */
[[nodiscard]] struct host_depends_verdict host_parse_depends(const char *output, size_t length);

/** @brief Whether the block works, for all four modules. */
enum host_block {
    /** modprobe would load none of them. */
    HOST_BLOCK_WORKS,
    /** It would load one: it skips the block. */
    HOST_BLOCK_SKIPPED,
    /** modprobe couldn't tell, or said what egpuctl can't judge. */
    HOST_BLOCK_UNKNOWN,
};

/**
 * @brief Asks "modprobe --show-depends" for each of the four modules whether a load would get
 * past the block.
 *
 * @details Asks for the modules in v4's order. For the first that would get past, or can't be
 * told, a warning says so and what to do, and the rest aren't asked. v4 only looked whether the
 * block file has its line. It is needed because modprobe skips the block for a module with a
 * softdep, which the block file alone doesn't show. It is used by status, by link --lock in its
 * checks, and when link --lock finds the driver already loaded with both blocks in place.
 *
 * @retval HOST_BLOCK_WORKS    modprobe would load none of the four.
 * @retval HOST_BLOCK_SKIPPED  It would load one; a warning said which, and what would fix it.
 * @retval HOST_BLOCK_UNKNOWN  It couldn't be told; a warning said why.
 */
[[nodiscard]] enum host_block host_check_block(void);

#endif
