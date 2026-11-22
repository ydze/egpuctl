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

#endif
