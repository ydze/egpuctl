/**
 * @file host.h
 * @brief The checks of the computer around the eGPU: root and kernel lockdown, the driver blocks,
 * whether the driver is loaded, and software that fights over the eGPU.
 *
 * @details The file also holds what system --prepare writes into the block file and the softdep
 * file. The checks are needed because the link can only be locked safely while the driver has not
 * loaded, and only these blocks keep it from loading before link --lock loads it on purpose
 * (docs/hardware/driver-block.md). They are used at the start of every command that looks at the
 * system, by link and clock before they change anything, by status, and by system --prepare to tell
 * whether its files are already as it writes them.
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
 * @brief The block file, which system --prepare writes: the block for apps, which load the driver
 * through nvidia-modprobe.
 *
 * @details Its name starts with egpuctl's, as the softdep file's does, so that a look at
 * /etc/modprobe.d tells which program wrote it, and both sort together.
 */
constexpr char HOST_BLOCK_FILE[] = "/etc/modprobe.d/egpuctl-block.conf";

/**
 * @brief What system --prepare writes into the block file, and compares it with byte for byte
 * (docs/commands/prepare.md).
 */
constexpr char HOST_BLOCK_TEXT[] =
    "# Written by \"egpuctl system --prepare\"; removed by \"egpuctl system --restore\".\n"
    "# Keeps the NVIDIA driver from loading on its own, as the eGPU's link must be\n"
    "# locked first: a change of link speed resets the computer. These lines make\n"
    "# every automatic load fail (udev's, and an app's through nvidia-modprobe);\n"
    "# \"egpuctl link --lock\" locks the link, then loads the driver with\n"
    "# \"modprobe --ignore-install\", which skips them.\n"
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n";

/**
 * @brief The softdep file, which system --prepare writes too: without it, modprobe skips the
 * install line of a module with a softdep.
 *
 * @details Its name must sort before those of the files that give nvidia a softdep
 * (docs/hardware/driver-block.md).
 */
constexpr char HOST_SOFTDEP_FILE[] = "/etc/modprobe.d/egpuctl-softdep.conf";

/**
 * @brief What system --prepare writes into the softdep file, and compares it with byte for byte
 * (docs/commands/prepare.md).
 */
constexpr char HOST_SOFTDEP_TEXT[] =
    "# Written by \"egpuctl system --prepare\"; removed by \"egpuctl system --restore\".\n"
    "# modprobe skips a module's install line (egpuctl-block.conf) when the module\n"
    "# has a softdep, and of a module's softdep lines it takes only the first,\n"
    "# reading its files sorted by name. nvidia.ko brings a softdep of its own\n"
    "# (modules.softdep), and nvidia-utils.conf adds another. This file's name sorts\n"
    "# before both, so these empty softdeps come first, and the install lines apply.\n"
    "# \"egpuctl link --lock\" loads the modules with \"modprobe --ignore-install\",\n"
    "# which skips their softdeps either way.\n"
    "softdep nvidia pre:\n"
    "softdep nvidia_modeset pre:\n"
    "softdep nvidia_drm pre:\n"
    "softdep nvidia_uvm pre:\n";

/**
 * @brief Stops egpuctl unless it runs as root and kernel lockdown allows PCI register writes: the
 * preflight check.
 *
 * @details A lockdown file that can't be read doesn't stop it (docs/commands/preflight.md). It is
 * needed so that a command stops at its start, with a message that says why, before it has read or
 * changed anything. It is used at the start of link, clock, status and system.
 */
void host_preflight(void);

/**
 * @brief Tells whether the boot blacklist is active in this boot.
 *
 * @details It is needed because the blacklist keeps the driver from loading at boot, before link
 * --lock can lock the link. It is used by status to show the blocks, and by link --lock to explain
 * a driver that is already loaded.
 *
 * @retval true   The kernel command line holds the blacklist.
 * @retval false  It doesn't, or it can't be read.
 */
[[nodiscard]] bool host_boot_blacklist_active(void);

/**
 * @brief Tells whether the block for apps is in place.
 *
 * @details It is needed because the block keeps apps from loading the driver through
 * nvidia-modprobe, which ignores the boot blacklist. It is used by status to show the blocks, and
 * by link --lock in its checks and to explain a driver that is already loaded.
 *
 * @retval true   The block file holds the block's line.
 * @retval false  It doesn't, or it can't be read.
 */
[[nodiscard]] bool host_block_file_in_place(void);

/**
 * @brief Tells whether the NVIDIA driver is loaded.
 *
 * @details It is needed because the link can only be locked or unlocked safely while the driver
 * isn't loaded, and the clocks only set while it is. It is used in the checks of link and clock,
 * and by status.
 *
 * @retval true   The driver is loaded.
 * @retval false  It isn't.
 */
[[nodiscard]] bool host_driver_loaded(void);

/**
 * @brief Warns when supergfxd is enabled or running, with three warnings.
 *
 * @details It is needed because supergfxd treats the eGPU as a built-in GPU: it tries to load the
 * driver and changes its power management. It is used by status.
 *
 * @retval true   supergfxd is enabled or running, and the warnings were shown.
 * @retval false  It is neither, or systemctl isn't installed.
 */
[[nodiscard]] bool host_warn_conflicts(void);

/**
 * @brief Tells whether a kernel command line holds the boot blacklist.
 *
 * @details "modprobe.blacklist=nvidia" counts anywhere in it. It is needed to tell whether the
 * driver was kept from loading at boot. It is used by host_boot_blacklist_active(), and is apart
 * from it so that the tests can give it any text.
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
 * @details A line that starts "install nvidia /bin/false" is the block. It is needed to tell a
 * block file from any other text at its path. It is used by host_block_file_in_place(), and is
 * apart from it so that the tests can give it any text.
 *
 * @param[in] text  The file's text, NUL-terminated.
 *
 * @retval true   A line starts with the block's line.
 * @retval false  None does.
 */
[[nodiscard]] bool host_block_text_blocks(const char *text);

/**
 * @brief Tells whether the block file holds what system --prepare writes.
 *
 * @details It is needed so that prepare leaves alone a block file that is as it writes it, and
 * replaces one that holds anything else. It is used by system --prepare, and when the block doesn't
 * work, to say what would fix it.
 *
 * @param[in] text    The file's bytes; not NUL-terminated.
 * @param[in] length  How many there are.
 *
 * @retval true   The file holds HOST_BLOCK_TEXT, and nothing else.
 * @retval false  It holds anything else.
 */
[[nodiscard]] bool host_block_text_as_written(const char *text, size_t length);

/**
 * @brief Tells whether the softdep file holds what system --prepare writes.
 *
 * @details It is needed so that prepare leaves alone a softdep file that is as it writes it, and
 * replaces one that holds anything else. It is used by system --prepare, and when the block doesn't
 * work, to say what would fix it.
 *
 * @param[in] text    The file's bytes; not NUL-terminated.
 * @param[in] length  How many there are.
 *
 * @retval true   The file holds HOST_SOFTDEP_TEXT, and nothing else.
 * @retval false  It holds anything else.
 */
[[nodiscard]] bool host_softdep_text_as_written(const char *text, size_t length);

// ---- Whether the block for apps works, as modprobe itself tells it.

/** @brief How many modules the block file blocks. */
constexpr size_t HOST_MODULES = 4;

/** @brief The modules the block file blocks, in their load order: each after those it needs. */
extern const char *const host_modules[HOST_MODULES];

/** @brief What "modprobe --show-depends MODULE" says of a load (docs/commands/block-check.md). */
enum host_depends {
    /** There are install lines, all of which run /bin/false, and no line loads one of the four. */
    HOST_DEPENDS_BLOCKED,
    /** A line loads one of the four: an insmod of its file, or builtin. */
    HOST_DEPENDS_LOADS,
    /**
     * A line in none of those three forms, an install line that runs anything but /bin/false, or no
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
    /**
     * The line that decided it, in the output; nullptr for HOST_DEPENDS_BLOCKED, and where there is
     * no install line.
     */
    const char *line;
    /** The length of line. */
    size_t line_length;
};

/**
 * @brief Judges what "modprobe --show-depends" printed for one module.
 *
 * @details A line that loads one of the four wins over one egpuctl can't judge, and the first of
 * each counts (docs/commands/block-check.md). It is needed to tell from modprobe itself whether a
 * load would get past the block, which a look at the block file can't tell. It is used by
 * host_check_block(), and is apart from it so that the tests can give it any output.
 *
 * @param[in] output  What modprobe printed, its line breaks at the end removed; not
 *                    NUL-terminated.
 * @param[in] length  Its length in bytes.
 *
 * @return The verdict, and the line that decided it, if one did.
 */
[[nodiscard]] struct host_depends_verdict host_parse_depends(const char *output, size_t length);

/** @brief Whether the block for apps works, for all four modules. */
enum host_block {
    /** modprobe would load none of them. */
    HOST_BLOCK_WORKS,
    /** It would load one: it gets past the block. */
    HOST_BLOCK_GOT_PAST,
    /** modprobe couldn't tell, or said what egpuctl can't judge. */
    HOST_BLOCK_UNKNOWN,
};

/**
 * @brief Asks "modprobe --show-depends" for each of the four modules whether a load would get
 * past the block for apps.
 *
 * @details The modules after the first that isn't blocked aren't asked
 * (docs/commands/block-check.md). It is needed because modprobe can skip the install line of a
 * module with a softdep, which the block file alone doesn't show. It is used by status, by link
 * --lock in its checks, and when link --lock finds the driver already loaded with both blocks in
 * place.
 *
 * @retval HOST_BLOCK_WORKS     modprobe would load none of the four.
 * @retval HOST_BLOCK_GOT_PAST  It would load one; warnings said which, and what would fix it.
 * @retval HOST_BLOCK_UNKNOWN   It couldn't be told; a warning said why.
 */
[[nodiscard]] enum host_block host_check_block(void);

#endif
