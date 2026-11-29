// test_host.c - unit tests for the parts of host.c that don't read the system: v4's tests on
// the text of /proc/cmdline and of the block file, prepare's test of the softdep file, and since
// step 17 what modprobe --show-depends printed. check_status.py reads them on fake systems, and
// check_blocks.py compares the block file's text with v4's own.

#include <string.h>

#include "check.h"
#include "host.h"

// prepare's test of the block file, on TEXT's bytes
#define IN_PLACE(text) host_block_text_in_place((text), sizeof (text) - 1)
#define SOFTDEP_IN_PLACE(text) host_softdep_text_in_place((text), sizeof (text) - 1)

// What modprobe --show-depends printed on the laptop on Nov 28, 2026 (check_fakesys.py has the
// same), as program.c keeps it: the line breaks at the end removed
#define LIB "insmod /lib/modules/7.4.0-rc2-3-MANJARO"
#define CRYPTO \
    "builtin ecdh_generic\nbuiltin ecdsa_generic\nbuiltin hmac\nbuiltin x509_key_parser\n" \
    "builtin drbg\nbuiltin jitterentropy_rng\n" \
    LIB "/kernel/lib/crypto/gf128mul.ko.zst \n" \
    LIB "/kernel/arch/x86/crypto/aesni-intel.ko.zst \n" \
    LIB "/kernel/drivers/crypto/padlock-aes.ko.zst \n" \
    LIB "/kernel/crypto/gcm.ko.zst \n" \
    "builtin ctr\n"
#define NVIDIA_LOADED LIB "/extramodules/nvidia.ko.zst NVreg_TemporaryFilePath=/var/tmp "
#define NVIDIA_BLOCKED "install /bin/false NVreg_TemporaryFilePath=/var/tmp "
#define DRM_HELPERS \
    LIB "/kernel/drivers/platform/wmi/wmi.ko.zst \n" \
    LIB "/kernel/drivers/acpi/video.ko.zst \n" \
    LIB "/kernel/drivers/media/cec/core/cec.ko.zst \n" \
    LIB "/kernel/drivers/gpu/drm/display/drm_display_helper.ko.zst \n" \
    LIB "/kernel/drivers/gpu/drm/ttm/ttm.ko.zst \n" \
    LIB "/kernel/drivers/gpu/drm/drm_ttm_helper.ko.zst \n"

// The verdict on OUTPUT is DEPENDS, for MODULE (or nullptr), decided by LINE (or nullptr), which
// must be the one in OUTPUT
[[nodiscard]] static bool verdict_is(const char *output, size_t length, enum host_depends depends,
                                     const char *module, const char *line)
{
    const struct host_depends_verdict verdict = host_parse_depends(output, length);
    if (verdict.depends != depends) {
        return false;
    }
    if ((module == nullptr) != (verdict.module == nullptr)
        || (module != nullptr && strcmp(module, verdict.module) != 0)) {
        return false;
    }
    if (depends == HOST_DEPENDS_BLOCKED) {
        return true;
    }
    if (line == nullptr) {
        return verdict.line == nullptr;
    }
    const char *at = strstr(output, line);
    return verdict.line == at && verdict.line_length == strlen(line);
}
#define VERDICT(output, depends, module, line) \
    verdict_is((output), sizeof (output) - 1, (depends), (module), (line))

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

    // The softdep file, the same way; the block file's text isn't it, nor the other way round
    CHECK(SOFTDEP_IN_PLACE(HOST_SOFTDEP_TEXT));
    CHECK(host_softdep_text_in_place(HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 2));
    char padded[sizeof HOST_SOFTDEP_TEXT + 2];   // a NUL byte, the text, two more line breaks
    padded[0] = '\0';
    memcpy(padded + 1, HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 1);
    padded[sizeof HOST_SOFTDEP_TEXT] = '\n';
    padded[sizeof HOST_SOFTDEP_TEXT + 1] = '\n';
    CHECK(host_softdep_text_in_place(padded, sizeof padded));
    CHECK(!host_softdep_text_in_place(HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 3));
    CHECK(!SOFTDEP_IN_PLACE(""));
    CHECK(!SOFTDEP_IN_PLACE(v4_block));
    CHECK(!IN_PLACE(HOST_SOFTDEP_TEXT));
    CHECK(!SOFTDEP_IN_PLACE("softdep nvidia pre:\nsoftdep nvidia_modeset pre:\n"
                            "softdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n"));
    // What it holds: an empty softdep for each of the four modules, in v4's order, at its end
    static const char softdeps[] = "\nsoftdep nvidia pre:\nsoftdep nvidia_modeset pre:\n"
                                   "softdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n";
    CHECK(strcmp(HOST_SOFTDEP_TEXT + sizeof HOST_SOFTDEP_TEXT - sizeof softdeps, softdeps) == 0);
    // Its name sorts before modules.softdep and nvidia-utils.conf, as kmod sorts names (strcmp)
    const char *name = strrchr(HOST_SOFTDEP_FILE, '/') + 1;
    CHECK(strcmp(name, "modules.softdep") < 0 && strcmp(name, "nvidia-utils.conf") < 0);
    CHECK(strcmp(HOST_SOFTDEP_FILE, "/etc/modprobe.d/egpuctl-softdep.conf") == 0);

    // ---- what modprobe --show-depends printed
    // The laptop before the softdep file: nvidia.ko's softdep, then nvidia itself, loaded
    CHECK(VERDICT(CRYPTO NVIDIA_LOADED, HOST_DEPENDS_LOADS, "nvidia", NVIDIA_LOADED));
    // nvidia_drm loads nvidia as its dependency, before its own install line
    CHECK(VERDICT(DRM_HELPERS CRYPTO NVIDIA_LOADED "\ninstall /bin/false \ninstall /bin/false ",
                  HOST_DEPENDS_LOADS, "nvidia", NVIDIA_LOADED));
    // After it: every one blocked
    CHECK(VERDICT(NVIDIA_BLOCKED, HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT(DRM_HELPERS NVIDIA_BLOCKED "\ninstall /bin/false \ninstall /bin/false ",
                  HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT(NVIDIA_BLOCKED "\ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    // A post softdep after nvidia: the install lines that follow don't matter
    CHECK(VERDICT(NVIDIA_LOADED "\n" NVIDIA_BLOCKED "\ninstall /bin/false ", HOST_DEPENDS_LOADS,
                  "nvidia", NVIDIA_LOADED));

    // Each module by its file's name, up to the first '.', '-' read as '_', as kmod reads it
    CHECK(VERDICT("insmod /x/nvidia-modeset.ko.xz", HOST_DEPENDS_LOADS, "nvidia_modeset",
                  "insmod /x/nvidia-modeset.ko.xz"));
    CHECK(VERDICT("insmod /x/nvidia_drm.ko a=1 b=2", HOST_DEPENDS_LOADS, "nvidia_drm",
                  "insmod /x/nvidia_drm.ko a=1 b=2"));
    CHECK(VERDICT("insmod nvidia-uvm.ko ", HOST_DEPENDS_LOADS, "nvidia_uvm",
                  "insmod nvidia-uvm.ko "));
    CHECK(VERDICT("insmod /x/nvidia", HOST_DEPENDS_LOADS, "nvidia", "insmod /x/nvidia"));
    CHECK(VERDICT("builtin nvidia", HOST_DEPENDS_LOADS, "nvidia", "builtin nvidia"));
    CHECK(VERDICT("builtin nvidia-uvm", HOST_DEPENDS_LOADS, "nvidia_uvm", "builtin nvidia-uvm"));
    // Others aren't the four
    CHECK(VERDICT("insmod /x/nvidia-peermem.ko.zst \ninstall /bin/false ", HOST_DEPENDS_BLOCKED,
                  nullptr, nullptr));
    CHECK(VERDICT("insmod /x/nvidiafb.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr,
                  nullptr));
    CHECK(VERDICT("insmod /x/NVIDIA.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr,
                  nullptr));
    CHECK(VERDICT("insmod /nvidia/x.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr,
                  nullptr));
    CHECK(VERDICT("builtin nvidia_uvmx\ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr,
                  nullptr));

    // An install line blocks only with /bin/false, alone or before its options
    CHECK(VERDICT("install /bin/false", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("install /bin/false; modprobe -i nvidia", HOST_DEPENDS_UNKNOWN, nullptr,
                  "install /bin/false; modprobe -i nvidia"));
    CHECK(VERDICT("install /sbin/modprobe --ignore-install nvidia ", HOST_DEPENDS_UNKNOWN, nullptr,
                  "install /sbin/modprobe --ignore-install nvidia "));
    CHECK(VERDICT("install /bin/falsey ", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/falsey "));
    CHECK(VERDICT("install /bin/false\r ", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/false\r "));
    CHECK(VERDICT("install  /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "install  /bin/false "));
    CHECK(VERDICT("install /bin/fals", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/fals"));

    // Lines kmod doesn't print, the first counts; a loaded module wins over them
    CHECK(VERDICT("", HOST_DEPENDS_UNKNOWN, nullptr, nullptr));
    CHECK(VERDICT(DRM_HELPERS "builtin ctr", HOST_DEPENDS_UNKNOWN, nullptr, nullptr));
    CHECK(VERDICT("modprobe: WARNING: x\ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr,
                  "modprobe: WARNING: x"));
    static const char empty_line[] = "install /bin/false \n\ninstall /bin/false ";
    const struct host_depends_verdict empty = host_parse_depends(empty_line, sizeof empty_line - 1);
    CHECK(empty.depends == HOST_DEPENDS_UNKNOWN && empty.line == empty_line + 20
          && empty.line_length == 0);
    CHECK(VERDICT("insmod \ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "insmod "));
    CHECK(VERDICT("builtin \ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "builtin "));
    CHECK(VERDICT("Install /bin/false", HOST_DEPENDS_UNKNOWN, nullptr, "Install /bin/false"));
    CHECK(VERDICT("insmod", HOST_DEPENDS_UNKNOWN, nullptr, "insmod"));
    CHECK(VERDICT("a\nb\ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "a"));
    CHECK(VERDICT("a\ninsmod /x/nvidia.ko ", HOST_DEPENDS_LOADS, "nvidia", "insmod /x/nvidia.ko "));
    CHECK(VERDICT("install /bin/true\nbuiltin nvidia", HOST_DEPENDS_LOADS, "nvidia",
                  "builtin nvidia"));
    // The first module loaded counts
    CHECK(VERDICT("insmod /x/nvidia.ko \ninsmod /x/nvidia-drm.ko ", HOST_DEPENDS_LOADS, "nvidia",
                  "insmod /x/nvidia.ko "));
    // Only LENGTH bytes count: the line ends there
    CHECK(host_parse_depends("install /bin/false x", 18).depends == HOST_DEPENDS_BLOCKED);
    CHECK(host_parse_depends("insmod /x/nvidia.ko", 10).depends == HOST_DEPENDS_UNKNOWN);
    // A line break at the end makes no empty line
    CHECK(VERDICT("install /bin/false \n", HOST_DEPENDS_BLOCKED, nullptr, nullptr));

    return check_summary();
}
