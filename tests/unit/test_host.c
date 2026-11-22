// test_host.c - unit tests for the parts of host.c that don't read the system: v4's tests on
// the text of /proc/cmdline and of the block file. check_status.py reads both on fake systems,
// and check_blocks.py compares the block file's text with v4's own.

#include <string.h>

#include "check.h"
#include "host.h"

// prepare's test of the block file, on TEXT's bytes
#define IN_PLACE(text) host_block_text_in_place((text), sizeof (text) - 1)

// v4's block file, as its prepare wrote it (fakesys.py has the same): its MODCONF_TEXT, which is
// "# Written" and the rest, and the line break printf added
#define V4_BLOCK_REST \
    " by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock uninstall\".\n" \
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n" \
    "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n" \
    "# loads the driver on purpose with \"modprobe --ignore-install\".\n" \
    "install nvidia /bin/false\n" \
    "install nvidia_modeset /bin/false\n" \
    "install nvidia_drm /bin/false\n" \
    "install nvidia_uvm /bin/false"
#define V4_BLOCK_BODY "# Written" V4_BLOCK_REST
static const char v4_block[] = V4_BLOCK_BODY "\n";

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

    // What prepare writes is v4's text, byte for byte.
    CHECK(strcmp(HOST_BLOCK_TEXT, v4_block) == 0);

    // v4's [[ "$(<"$MODCONF")" == "$MODCONF_TEXT" ]]: $(<) drops NUL bytes and removes every line
    // break at the end, then the text must be v4's exactly.
    static const char missing_one[] =
        "# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock "
        "uninstall\".\n"
        "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
        "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n"
        "# loads the driver on purpose with \"modprobe --ignore-install\".\n"
        "install nvidia /bin/false\n"
        "install nvidia_modeset /bin/false\n"
        "install nvidia_drm /bin/false\n";
    CHECK(IN_PLACE(v4_block));
    CHECK(host_block_text_in_place(v4_block, sizeof v4_block - 2));   // without its line break
    CHECK(IN_PLACE(V4_BLOCK_BODY "\n\n\n"));
    CHECK(IN_PLACE("\0# Written" V4_BLOCK_REST "\n"));
    CHECK(IN_PLACE("# Writ\0\0ten" V4_BLOCK_REST "\n\0\n"));
    CHECK(!IN_PLACE(""));
    CHECK(!IN_PLACE("\n"));
    CHECK(!IN_PLACE(missing_one));
    CHECK(!host_block_text_in_place(v4_block, sizeof v4_block - 3));   // its last character gone
    CHECK(!IN_PLACE(V4_BLOCK_BODY " \n"));
    CHECK(!IN_PLACE(V4_BLOCK_BODY "\nx"));
    CHECK(!IN_PLACE(V4_BLOCK_BODY "\r\n"));
    CHECK(!IN_PLACE("\n" V4_BLOCK_BODY "\n"));
    CHECK(!IN_PLACE("# written" V4_BLOCK_REST "\n"));

    return check_summary();
}
