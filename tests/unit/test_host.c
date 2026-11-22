// test_host.c - unit tests for the parts of host.c that don't read the system: v4's tests on
// the text of /proc/cmdline and of the block file. check_status.py reads both on fake systems.

#include "check.h"
#include "host.h"

// v4's block file, as its prepare wrote it (fakesys.py has the same)
static const char v4_block[] =
    "# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock "
    "uninstall\".\n"
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
    "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n"
    "# loads the driver on purpose with \"modprobe --ignore-install\".\n"
    "install nvidia /bin/false\n"
    "install nvidia_modeset /bin/false\n"
    "install nvidia_drm /bin/false\n"
    "install nvidia_uvm /bin/false\n";

int main(void)
{
    // v4's cmdline_active(): grep -qF "modprobe.blacklist=nvidia" /proc/cmdline, so anywhere
    CHECK(host_cmdline_blacklists(
        "BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw "
        "modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0 quiet"));
    CHECK(host_cmdline_blacklists("modprobe.blacklist=nvidia"));
    CHECK(host_cmdline_blacklists("xmodprobe.blacklist=nvidiax"));
    CHECK(host_cmdline_blacklists("modprobe.blacklist=nvidia_drm"));   // as grep -F finds it
    CHECK(!host_cmdline_blacklists(""));
    CHECK(!host_cmdline_blacklists("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet splash"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nouveau"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nouveau,nvidia"));   // v4 misses it too
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nvidi"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist= nvidia"));
    CHECK(!host_cmdline_blacklists("MODPROBE.BLACKLIST=NVIDIA"));

    // v4's modconf_active(): grep -q '^install nvidia /bin/false', so at the start of a line
    CHECK(host_block_text_blocks(v4_block));
    CHECK(host_block_text_blocks("install nvidia /bin/false"));
    CHECK(host_block_text_blocks("install nvidia /bin/false\n"));
    CHECK(host_block_text_blocks("install nvidia /bin/false # and more"));
    CHECK(host_block_text_blocks("install nvidia /bin/falsey"));
    CHECK(host_block_text_blocks("\ninstall nvidia /bin/false"));
    CHECK(host_block_text_blocks("# mine\r\ninstall nvidia /bin/false\r\n"));
    CHECK(!host_block_text_blocks(""));
    CHECK(!host_block_text_blocks("\n\n"));
    CHECK(!host_block_text_blocks("install nvidia_drm /bin/false\ninstall nvidia_uvm /bin/false"));
    CHECK(!host_block_text_blocks(" install nvidia /bin/false"));
    CHECK(!host_block_text_blocks("#install nvidia /bin/false"));
    CHECK(!host_block_text_blocks("x install nvidia /bin/false"));
    CHECK(!host_block_text_blocks("install  nvidia /bin/false"));
    CHECK(!host_block_text_blocks("install nvidia /bin/fals"));
    CHECK(!host_block_text_blocks("Install nvidia /bin/false"));
    CHECK(!host_block_text_blocks("install nvidia\n/bin/false"));

    return check_summary();
}
