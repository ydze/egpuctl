// host.h - v4's checks of the laptop around the eGPU: root and kernel lockdown (its
// preflight()), the driver autoload blocks, whether the driver is loaded, and software that
// fights over the eGPU.

#ifndef EGPUCTL_HOST_H
#define EGPUCTL_HOST_H

#include <stddef.h>

// The block for apps and nvidia-modprobe, which prepare writes (v4's MODCONF). It keeps v4's
// name, so v4 and egpuctl see the same block.
constexpr char HOST_BLOCK_FILE[] = "/etc/modprobe.d/egpu-linklock.conf";

// What prepare writes there: v4's MODCONF_TEXT byte for byte, with the line break that v4's
// printf '%s\n' adds. With v4's own text, v4 and egpuctl each find the other's block in place,
// so switching between them changes nothing. It isn't in texts.h: it is what the file holds,
// which v4 compares byte for byte, not a message.
constexpr char HOST_BLOCK_TEXT[] =
    "# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock "
    "uninstall\".\n"
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
    "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n"
    "# loads the driver on purpose with \"modprobe --ignore-install\".\n"
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n";

// What makes the install lines of the block file apply when a module has a softdep, which prepare
// writes too (since step 17). modprobe skips a module's install line when the module has a
// softdep, any at all, and of the softdep lines for a module it takes only the first. It reads its
// files sorted by name across its folders, with modules.softdep, which depmod writes from the
// modules' own softdeps, among them (kmod 34's libkmod-config.c and libkmod-module.c). nvidia.ko
// 620 has a softdep of its own, and nvidia-utils.conf adds another. This file's name sorts before
// both, so its empty softdeps come first, and modprobe runs the install lines again.
constexpr char HOST_SOFTDEP_FILE[] = "/etc/modprobe.d/egpuctl-softdep.conf";

// What prepare writes there: byte for byte the file the user put there by hand on Nov 28, 2026,
// so prepare finds it in place. Not in texts.h, as HOST_BLOCK_TEXT.
constexpr char HOST_SOFTDEP_TEXT[] =
    "# Written by \"egpuctl prepare\"; removed by \"egpuctl undo\".\n"
    "# modprobe skips a module's \"install\" line (egpu-linklock.conf) when the module has a "
    "softdep,\n"
    "# and it uses only the first softdep line it finds for a module, reading its files sorted "
    "by\n"
    "# name. nvidia.ko 620 brings its own softdep (modules.softdep), and\n"
    "# nvidia-utils.conf adds another. These empty ones come first, as this file's name sorts\n"
    "# before both, so the install lines apply again. \"egpuctl run\" loads the modules with\n"
    "# \"modprobe --ignore-install\", which skips their softdeps either way.\n"
    "softdep nvidia pre:\n"
    "softdep nvidia_modeset pre:\n"
    "softdep nvidia_drm pre:\n"
    "softdep nvidia_uvm pre:\n";

// v4's preflight(): stops egpuctl with v4's message unless it runs as root and kernel
// lockdown allows PCI register writes. v4 also checked that setpci was installed; egpuctl has
// libpci built in.
void host_preflight(void);

// v4's cmdline_active(): the boot blacklist is active in this boot, as /proc/cmdline holds
// "modprobe.blacklist=nvidia"
[[nodiscard]] bool host_boot_blacklist_active(void);

// v4's modconf_active(): the block for apps and nvidia-modprobe is in place, as
// HOST_BLOCK_FILE is a file with a line that starts "install nvidia /bin/false"
[[nodiscard]] bool host_block_file_active(void);

// v4's driver_loaded(): the NVIDIA driver is loaded, as /sys/module/nvidia is there
[[nodiscard]] bool host_driver_loaded(void);

// v4's warn_conflicts(): if systemctl says supergfxd is enabled or running, v4's three
// warnings. True if it is.
[[nodiscard]] bool host_warn_conflicts(void);

// The tests behind host_boot_blacklist_active() and host_block_file_active(), on the text of
// /proc/cmdline and of the block file
[[nodiscard]] bool host_cmdline_blacklists(const char *cmdline);
[[nodiscard]] bool host_block_text_blocks(const char *text);

// prepare's test of the block file, LENGTH bytes of TEXT: v4's
// "$(<"$MODCONF")" == "$MODCONF_TEXT", so HOST_BLOCK_TEXT once bash's $(<) has dropped the NUL
// bytes and removed the line breaks at the end
[[nodiscard]] bool host_block_text_in_place(const char *text, size_t length);

// The same test for the softdep file: HOST_SOFTDEP_TEXT, compared as bash's $(<) would
[[nodiscard]] bool host_softdep_text_in_place(const char *text, size_t length);

// ---- whether the block works (since step 17), as modprobe itself tells it

// The four modules the block file blocks, in v4's order (its NV_MODULES)
constexpr size_t HOST_MODULES = 4;
extern const char *const host_modules[HOST_MODULES];

// What one module's "modprobe --show-depends MODULE" says, its dry run, which lists what a load of
// MODULE would do, one line each, as kmod prints them: "insmod PATH OPTIONS" for a module it
// would load from its file, "install COMMAND OPTIONS" for one whose install line it would run
// instead, "builtin NAME" for one built into the kernel
enum host_depends {
    HOST_DEPENDS_BLOCKED,   // an install line, each of them /bin/false, and no line loads one of
                            // the four modules
    HOST_DEPENDS_LOADS,     // a line loads one of the four: an insmod of its file, or builtin
    HOST_DEPENDS_UNKNOWN,   // a line kmod doesn't print, an install line that runs anything but
                            // /bin/false, or no install line at all
};

struct host_depends_verdict {
    enum host_depends depends;
    const char *module;   // for HOST_DEPENDS_LOADS: the one of host_modules it would load
    const char *line;     // the line that decided it, in the output; nullptr for no install line
    size_t line_length;
};

// Judges LENGTH bytes of OUTPUT, what "modprobe --show-depends" printed, its line breaks at the
// end removed. A loaded module wins over a line egpuctl can't judge, and the first of each counts.
[[nodiscard]] struct host_depends_verdict host_parse_depends(const char *output, size_t length);

// Whether the block works, for all four modules
enum host_block {
    HOST_BLOCK_WORKS,     // modprobe would load none of them
    HOST_BLOCK_SKIPPED,   // it would load one: it skips the block
    HOST_BLOCK_UNKNOWN,   // modprobe couldn't tell, or said what egpuctl can't judge
};

// Asks "modprobe --show-depends" for each of the four modules, in v4's order, whether a load would
// get past the block. For the first that does, or can't be told, a warning says so and what to
// do, and the rest aren't asked.
[[nodiscard]] enum host_block host_check_block(void);

#endif
