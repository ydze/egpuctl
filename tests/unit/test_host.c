/**
 * @file test_host.c
 * @brief Unit test of the parts of host.c that don't read the system: its tests on the kernel
 * command line and the block file, prepare's on the softdep file, and the block's check on what
 * modprobe printed.
 *
 * @details Gives host.c's tests the texts they read: /proc/cmdline, searched as grep -F searches
 * it; the block file, searched as grep -q '^install nvidia /bin/false' searches it, and compared
 * as prepare compares it, as bash's $(<) reads a file, which drops NUL bytes and every line break
 * at the end; the softdep file the same way, with its name, which must sort before the files of
 * the driver's own softdeps; and what modprobe --show-depends printed on the laptop on Nov 28,
 * 2026, with every kind of line it could print and some it doesn't, for the block's check. It is
 * needed because status, the lock and prepare decide from these tests whether the driver is kept
 * from loading on its own: a test that says the block holds when it doesn't would let the driver
 * load before the lock, which resets the laptop. It runs as CTest's test host; the check status
 * reads these files on fake systems, and the check blocks compares the block file prepare writes
 * with fakesys.py's copy.
 *
 * @see host.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <string.h>

#include "check.h"
#include "host.h"

/** @brief prepare's test of the block file, on the string literal @p text. */
#define IN_PLACE(text) host_block_text_in_place((text), sizeof (text) - 1)

/** @brief prepare's test of the softdep file, on the string literal @p text. */
#define SOFTDEP_IN_PLACE(text) host_softdep_text_in_place((text), sizeof (text) - 1)

/**
 * @name What modprobe --show-depends printed
 * What it printed on the laptop on Nov 28, 2026 for the four modules, in parts, as program.c
 * keeps it: the line breaks at the end removed. The check fakesys has the same lines.
 */
/** @{ */
#define LIB "insmod /lib/modules/7.4.0-rc2-3-MANJARO"
#define CRYPTO \
    "builtin ecdh_generic\n" \
    "builtin ecdsa_generic\n" \
    "builtin hmac\n" \
    "builtin x509_key_parser\n" \
    "builtin drbg\n" \
    "builtin jitterentropy_rng\n" \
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
/** @} */

/**
 * @brief Tells whether host_parse_depends() gives @p depends for @p output, with the module
 * @p module and the line @p line.
 *
 * @details Compares the verdict, the module, which nullptr stands for when there must be none,
 * and, unless the verdict is HOST_DEPENDS_BLOCKED, the line that decided it, which must be the
 * very line of @p output that @p line is, not a copy. It is needed so that each output is one
 * line of the test. It is used through VERDICT().
 *
 * @param[in] output   What modprobe printed.
 * @param[in] length   Its length in bytes.
 * @param[in] depends  The verdict host_parse_depends() must give.
 * @param[in] module   The module it must name, or nullptr.
 * @param[in] line     The line that must decide it, as found first in @p output, or nullptr.
 *
 * @retval true   The verdict is as given.
 * @retval false  It isn't.
 */
[[nodiscard]] static bool verdict_is(const char *output, size_t length, enum host_depends depends, const char *module, const char *line)
{
    const struct host_depends_verdict verdict = host_parse_depends(output, length);
    if (verdict.depends != depends) {
        return false;
    }
    if ((module == nullptr) != (verdict.module == nullptr) || (module != nullptr && strcmp(module, verdict.module) != 0)) {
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

/** @brief Tells whether host_parse_depends() gives that verdict for the literal @p output. */
#define VERDICT(output, depends, module, line) verdict_is((output), sizeof (output) - 1, (depends), (module), (line))

/**
 * @brief The rest of the block file, after its first words, "# Written".
 *
 * @details HOST_BLOCK_TEXT without its first words and its line break, written out here, so that
 * a test can put bytes among them. fakesys.py has the same text.
 */
#define BLOCK_REST \
    " by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock uninstall\".\n" \
    "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n" \
    "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n" \
    "# loads the driver on purpose with \"modprobe --ignore-install\".\n" \
    "install nvidia /bin/false\n" \
    "install nvidia_modeset /bin/false\n" \
    "install nvidia_drm /bin/false\n" \
    "install nvidia_uvm /bin/false"

/** @brief The block file's text, whole, without its line break. */
#define BLOCK_BODY "# Written" BLOCK_REST

/** @brief The block file, as the laptop has it: its text and a line break. */
static const char block_file[] = BLOCK_BODY "\n";

/**
 * @brief Runs the test: the kernel command line, the block file, the softdep file, and what
 * modprobe printed.
 *
 * @details Makes every check in turn and ends with check_summary(). It is needed as the test's
 * program. It runs as CTest's test host.
 *
 * @retval EXIT_SUCCESS  Every check passed.
 * @retval EXIT_FAILURE  At least one failed.
 */
int main(void)
{
    // The boot blacklist: "modprobe.blacklist=nvidia" anywhere, as grep -qF finds it, so in
    // nvidia_drm too; a later nvidia in the list doesn't count, as the parameters have it first.
    CHECK(host_cmdline_blacklists("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm thunderbolt.clx=0 quiet"));
    CHECK(host_cmdline_blacklists("modprobe.blacklist=nvidia"));
    CHECK(host_cmdline_blacklists("xmodprobe.blacklist=nvidiax"));
    CHECK(host_cmdline_blacklists("modprobe.blacklist=nvidia_drm"));
    CHECK(!host_cmdline_blacklists(""));
    CHECK(!host_cmdline_blacklists("BOOT_IMAGE=/boot/vmlinuz-7.2-x86_64 rw quiet splash"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nouveau"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nouveau,nvidia"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist=nvidi"));
    CHECK(!host_cmdline_blacklists("modprobe.blacklist= nvidia"));
    CHECK(!host_cmdline_blacklists("MODPROBE.BLACKLIST=NVIDIA"));

    // The block file: grep -q '^install nvidia /bin/false', so at the start of a line
    CHECK(host_block_text_blocks(block_file));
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

    // What prepare writes is the block file as the laptop has it, byte for byte.
    CHECK(strcmp(HOST_BLOCK_TEXT, block_file) == 0);

    // Prepare's comparison, as bash's [[ "$(<FILE)" == "$TEXT" ]] makes it: $(<) drops NUL bytes
    // and removes every line break at the end, then the text must be the block's exactly: without
    // its line break, it is; with its last character gone, it isn't.
    static const char missing_one[] =
        "# Written by egpu-linklock (\"install\" or \"prepare\"); removed by \"egpu-linklock uninstall\".\n"
        "# Makes every automatic attempt to load the NVIDIA driver fail (udev, and apps that load\n"
        "# it through nvidia-modprobe), so the eGPU stays untouched until \"egpu-linklock run\"\n"
        "# loads the driver on purpose with \"modprobe --ignore-install\".\n"
        "install nvidia /bin/false\n"
        "install nvidia_modeset /bin/false\n"
        "install nvidia_drm /bin/false\n";
    CHECK(IN_PLACE(block_file));
    CHECK(host_block_text_in_place(block_file, sizeof block_file - 2));
    CHECK(IN_PLACE(BLOCK_BODY "\n\n\n"));
    CHECK(IN_PLACE("\0# Written" BLOCK_REST "\n"));
    CHECK(IN_PLACE("# Writ\0\0ten" BLOCK_REST "\n\0\n"));
    CHECK(!IN_PLACE(""));
    CHECK(!IN_PLACE("\n"));
    CHECK(!IN_PLACE(missing_one));
    CHECK(!host_block_text_in_place(block_file, sizeof block_file - 3));
    CHECK(!IN_PLACE(BLOCK_BODY " \n"));
    CHECK(!IN_PLACE(BLOCK_BODY "\nx"));
    CHECK(!IN_PLACE(BLOCK_BODY "\r\n"));
    CHECK(!IN_PLACE("\n" BLOCK_BODY "\n"));
    CHECK(!IN_PLACE("# written" BLOCK_REST "\n"));

    // The softdep file, the same way; the block file's text isn't it, nor the other way round
    CHECK(SOFTDEP_IN_PLACE(HOST_SOFTDEP_TEXT));
    CHECK(host_softdep_text_in_place(HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 2));
    // A NUL byte, the text, and two more line breaks.
    char padded[sizeof HOST_SOFTDEP_TEXT + 2];
    padded[0] = '\0';
    memcpy(padded + 1, HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 1);
    padded[sizeof HOST_SOFTDEP_TEXT] = '\n';
    padded[sizeof HOST_SOFTDEP_TEXT + 1] = '\n';
    CHECK(host_softdep_text_in_place(padded, sizeof padded));
    CHECK(!host_softdep_text_in_place(HOST_SOFTDEP_TEXT, sizeof HOST_SOFTDEP_TEXT - 3));
    CHECK(!SOFTDEP_IN_PLACE(""));
    CHECK(!SOFTDEP_IN_PLACE(block_file));
    CHECK(!IN_PLACE(HOST_SOFTDEP_TEXT));
    CHECK(!SOFTDEP_IN_PLACE("softdep nvidia pre:\nsoftdep nvidia_modeset pre:\nsoftdep nvidia_drm pre:\nsoftdep nvidia_uvm pre:\n"));
    // What it ends with: an empty softdep for each of the four modules, in the block file's order
    static const char softdeps[] =
        "\n"
        "softdep nvidia pre:\n"
        "softdep nvidia_modeset pre:\n"
        "softdep nvidia_drm pre:\n"
        "softdep nvidia_uvm pre:\n";
    CHECK(strcmp(HOST_SOFTDEP_TEXT + sizeof HOST_SOFTDEP_TEXT - sizeof softdeps, softdeps) == 0);
    // Its name sorts before modules.softdep and nvidia-utils.conf, as kmod sorts names (strcmp)
    const char *name = strrchr(HOST_SOFTDEP_FILE, '/') + 1;
    CHECK(strcmp(name, "modules.softdep") < 0 && strcmp(name, "nvidia-utils.conf") < 0);
    CHECK(strcmp(HOST_SOFTDEP_FILE, "/etc/modprobe.d/egpuctl-softdep.conf") == 0);

    // ---- what modprobe --show-depends printed
    // The laptop before the softdep file: nvidia.ko's softdep, then nvidia itself, loaded
    CHECK(VERDICT(CRYPTO NVIDIA_LOADED, HOST_DEPENDS_LOADS, "nvidia", NVIDIA_LOADED));
    // nvidia_drm loads nvidia as its dependency, before its own install line
    CHECK(VERDICT(DRM_HELPERS CRYPTO NVIDIA_LOADED "\ninstall /bin/false \ninstall /bin/false ", HOST_DEPENDS_LOADS, "nvidia", NVIDIA_LOADED));
    // After it: every one blocked
    CHECK(VERDICT(NVIDIA_BLOCKED, HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT(DRM_HELPERS NVIDIA_BLOCKED "\ninstall /bin/false \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT(NVIDIA_BLOCKED "\ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    // A post softdep after nvidia: the install lines that follow don't matter
    CHECK(VERDICT(NVIDIA_LOADED "\n" NVIDIA_BLOCKED "\ninstall /bin/false ", HOST_DEPENDS_LOADS, "nvidia", NVIDIA_LOADED));

    // Each module by its file's name, up to the first '.', '-' read as '_', as kmod reads it
    CHECK(VERDICT("insmod /x/nvidia-modeset.ko.xz", HOST_DEPENDS_LOADS, "nvidia_modeset", "insmod /x/nvidia-modeset.ko.xz"));
    CHECK(VERDICT("insmod /x/nvidia_drm.ko a=1 b=2", HOST_DEPENDS_LOADS, "nvidia_drm", "insmod /x/nvidia_drm.ko a=1 b=2"));
    CHECK(VERDICT("insmod nvidia-uvm.ko ", HOST_DEPENDS_LOADS, "nvidia_uvm", "insmod nvidia-uvm.ko "));
    CHECK(VERDICT("insmod /x/nvidia", HOST_DEPENDS_LOADS, "nvidia", "insmod /x/nvidia"));
    CHECK(VERDICT("builtin nvidia", HOST_DEPENDS_LOADS, "nvidia", "builtin nvidia"));
    CHECK(VERDICT("builtin nvidia-uvm", HOST_DEPENDS_LOADS, "nvidia_uvm", "builtin nvidia-uvm"));
    // Others aren't the four
    CHECK(VERDICT("insmod /x/nvidia-peermem.ko.zst \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("insmod /x/nvidiafb.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("insmod /x/NVIDIA.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("insmod /nvidia/x.ko \ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("builtin nvidia_uvmx\ninstall /bin/false ", HOST_DEPENDS_BLOCKED, nullptr, nullptr));

    // An install line blocks only with /bin/false, alone or before its options
    CHECK(VERDICT("install /bin/false", HOST_DEPENDS_BLOCKED, nullptr, nullptr));
    CHECK(VERDICT("install /bin/false; modprobe -i nvidia", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/false; modprobe -i nvidia"));
    CHECK(VERDICT("install /sbin/modprobe --ignore-install nvidia ", HOST_DEPENDS_UNKNOWN, nullptr, "install /sbin/modprobe --ignore-install nvidia "));
    CHECK(VERDICT("install /bin/falsey ", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/falsey "));
    CHECK(VERDICT("install /bin/false\r ", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/false\r "));
    CHECK(VERDICT("install  /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "install  /bin/false "));
    CHECK(VERDICT("install /bin/fals", HOST_DEPENDS_UNKNOWN, nullptr, "install /bin/fals"));

    // Lines kmod doesn't print, the first counts; a loaded module wins over them
    CHECK(VERDICT("", HOST_DEPENDS_UNKNOWN, nullptr, nullptr));
    CHECK(VERDICT(DRM_HELPERS "builtin ctr", HOST_DEPENDS_UNKNOWN, nullptr, nullptr));
    CHECK(VERDICT("modprobe: WARNING: x\ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "modprobe: WARNING: x"));
    static const char empty_line[] = "install /bin/false \n\ninstall /bin/false ";
    const struct host_depends_verdict empty = host_parse_depends(empty_line, sizeof empty_line - 1);
    CHECK(empty.depends == HOST_DEPENDS_UNKNOWN && empty.line == empty_line + 20 && empty.line_length == 0);
    CHECK(VERDICT("insmod \ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "insmod "));
    CHECK(VERDICT("builtin \ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "builtin "));
    CHECK(VERDICT("Install /bin/false", HOST_DEPENDS_UNKNOWN, nullptr, "Install /bin/false"));
    CHECK(VERDICT("insmod", HOST_DEPENDS_UNKNOWN, nullptr, "insmod"));
    CHECK(VERDICT("a\nb\ninstall /bin/false ", HOST_DEPENDS_UNKNOWN, nullptr, "a"));
    CHECK(VERDICT("a\ninsmod /x/nvidia.ko ", HOST_DEPENDS_LOADS, "nvidia", "insmod /x/nvidia.ko "));
    CHECK(VERDICT("install /bin/true\nbuiltin nvidia", HOST_DEPENDS_LOADS, "nvidia", "builtin nvidia"));
    // The first module loaded counts
    CHECK(VERDICT("insmod /x/nvidia.ko \ninsmod /x/nvidia-drm.ko ", HOST_DEPENDS_LOADS, "nvidia", "insmod /x/nvidia.ko "));
    // Only LENGTH bytes count: the line ends there
    CHECK(host_parse_depends("install /bin/false x", 18).depends == HOST_DEPENDS_BLOCKED);
    CHECK(host_parse_depends("insmod /x/nvidia.ko", 10).depends == HOST_DEPENDS_UNKNOWN);
    // A line break at the end makes no empty line
    CHECK(VERDICT("install /bin/false \n", HOST_DEPENDS_BLOCKED, nullptr, nullptr));

    return check_summary();
}
