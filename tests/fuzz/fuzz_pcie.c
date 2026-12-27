/**
 * @file fuzz_pcie.c
 * @brief Fuzz target of pcie.c: the register reader, through libpci, on the input's bytes as a
 * fake device's configuration space, against a model of libpci's capability walk and pcie.c's
 * rules; then masked writes.
 *
 * @details For each input it writes the config file of the fake device 0000:03:00.0. Each register
 * egpuctl reads must read as a model written here says: libpci's capability lists followed as
 * pciutils 3.15 follows them (lib/caps.c), then pcie.c's rules from pcie.h. A register in a
 * capability that lies where none can be, or runs past the end of its part, or that reads as all
 * ones, can't be read (H3); one whose capability isn't there is absent while the device answers.
 * The port type, the speeds and the words pcie.c gives must be those of the model's values. Then
 * come the three registers egpuctl writes, and one it never writes, each with a value and a mask
 * from the input: afterwards the config file must hold exactly what setpci's masked write leaves
 * there, at the register's width (H2), or be as it was where the register can't be read (H3), or is
 * one egpuctl never writes. It is needed because link writes these registers as root, and a device
 * that answers in a way no test thought of must never get a write egpuctl didn't mean (H2, H3, C5).
 * It runs only on a fake system, in the test's namespace, where fake_device.py starts it, and
 * refuses to start anywhere else: nothing it writes, a config file or a register through
 * pcie_write(), may ever reach a real device.
 *
 * @see pcie.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include <fcntl.h>
#include <linux/magic.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <unistd.h>

#include "fuzz.h"
#include "pcie.h"

/** @brief The fake device whose config file the input becomes. */
static constexpr char ADDRESS[] = "0000:03:00.0";

/** @brief Its config file, in the fake /sys. */
static constexpr char CONFIG[] = "/sys/bus/pci/devices/0000:03:00.0/config";

/** @brief What fakesys.py puts in a fake /sys, and a real one never has. */
static constexpr char MARKER[] = "/sys/.egpuctl-fake";

/** @brief Where a register egpuctl uses lies. */
enum place {
    /** The configuration header. */
    HEADER,
    /** The PCI Express capability, ID 0x10. */
    EXPRESS,
    /** The L1 PM Substates extended capability, ID 0x001e. */
    L1PM,
};

/**
 * @brief The registers egpuctl uses, from the PCI Express Base Specification: where each lies, at
 * what offset into its place, and its width.
 */
static const struct {
    /** The register. */
    enum pcie_reg reg;
    /** Where it lies. */
    enum place place;
    /** Its offset into its place. */
    unsigned offset;
    /** Its width in bytes. */
    unsigned width;
} regs[] = {
    {
        .reg = PCIE_REG_VENDOR_ID,
        .place = HEADER,
        .offset = 0x00,
        .width = 2,
    },
    {
        .reg = PCIE_REG_CAPABILITIES,
        .place = EXPRESS,
        .offset = 0x02,
        .width = 2,
    },
    {
        .reg = PCIE_REG_LINK_CAPABILITIES,
        .place = EXPRESS,
        .offset = 0x0c,
        .width = 4,
    },
    {
        .reg = PCIE_REG_LINK_CONTROL,
        .place = EXPRESS,
        .offset = 0x10,
        .width = 2,
    },
    {
        .reg = PCIE_REG_LINK_STATUS,
        .place = EXPRESS,
        .offset = 0x12,
        .width = 2,
    },
    {
        .reg = PCIE_REG_LINK_CONTROL_2,
        .place = EXPRESS,
        .offset = 0x30,
        .width = 2,
    },
    {
        .reg = PCIE_REG_L1SS_CONTROL_1,
        .place = L1PM,
        .offset = 0x08,
        .width = 4,
    },
};

/** @brief How many registers regs lists: every one egpuctl reads. */
static constexpr size_t REGS = sizeof regs / sizeof regs[0];
static_assert(REGS == PCIE_REG_COUNT, "every register egpuctl reads");

int LLVMFuzzerInitialize(int *, char ***)
{
    struct statfs fs;
    struct stat st;
    if (access(MARKER, F_OK) != 0 || statfs(CONFIG, &fs) != 0 || fs.f_type == SYSFS_MAGIC || stat(CONFIG, &st) != 0 || !S_ISREG(st.st_mode)) {
        (void)fprintf(stderr, "fuzz_pcie: %s isn't a fake device's config file, so nothing is written: run it through tests/fuzz/fake_device.py\n", CONFIG);
        exit(2);
    }
    return 0;
}

// ---- the model

/** @brief The config file, as the model has it. */
static uint8_t config[4096];

/** @brief Its length. */
static size_t config_length;

/**
 * @brief Returns @p width bytes at @p pos of the config file, as libpci's sysfs method reads
 * them.
 *
 * @details Little-endian, or all ones where the file ends before them, as a short read gives. It
 * is needed for every read the model makes. It is used by find_capability() and model_read().
 *
 * @param[in] pos    Where they are.
 * @param[in] width  How many, 1, 2 or 4.
 *
 * @return Their value.
 */
[[nodiscard]] static uint32_t read_at(unsigned pos, unsigned width)
{
    if (pos + width > config_length) {
        return width == 4 ? UINT32_MAX : (1u << (8u * width)) - 1u;
    }
    uint32_t value = 0;
    for (unsigned i = width; i-- > 0;) {
        value = value << 8u | (uint32_t)config[pos + i];
    }
    return value;
}

/**
 * @brief Finds a capability as libpci 3.15 does, by following the device's lists.
 *
 * @details Follows the normal capabilities from 0x34 while the Status register says there are
 * any, and, if they hold a PCI Express capability, the extended ones from 0x100; each list stops
 * at a capability seen before, at ID 0xff among the normal ones, and at a header of 0 or all ones
 * among the extended ones. It is needed as the model of where pcie.c finds a register. It is used
 * by model_read().
 *
 * @param[in] id        The capability's ID.
 * @param[in] extended  Whether it is an extended capability.
 *
 * @return Where the first capability with @p id lies, or 0 if there is none.
 */
[[nodiscard]] static unsigned find_capability(unsigned id, bool extended)
{
    unsigned found = 0;
    bool express = false;
    // Status: Capabilities List
    if ((read_at(0x06, 2) & 0x0010u) != 0) {
        bool seen[256] = {};
        unsigned where = read_at(0x34, 1) & ~3u;
        while (where != 0) {
            const unsigned cap_id = read_at(where, 1);
            const unsigned next = read_at(where + 1, 1) & ~3u;
            if (seen[where] || cap_id == 0xff) {
                break;
            }
            seen[where] = true;
            if (found == 0 && !extended && cap_id == id) {
                found = where;
            }
            express = express || cap_id == 0x10;
            where = next;
        }
    }
    if (!extended || !express) {
        return found;
    }
    static bool seen[4096];
    memset(seen, 0, sizeof seen);
    unsigned where = 0x100;
    while (where != 0) {
        const uint32_t header = read_at(where, 4);
        if (header == 0 || header == UINT32_MAX || seen[where]) {
            break;
        }
        seen[where] = true;
        if ((header & 0xffffu) == id) {
            return where;
        }
        where = (header >> 20u) & ~3u;
    }
    return 0;
}

/**
 * @brief Tells what pcie_read() must give for regs[@p r], and where the register lies.
 *
 * @details A register outside the header needs its capability: without it, the register is
 * absent while the device answers, and unreadable when it doesn't. A capability that lies outside
 * its part of the space, a register that runs past the end of its part, and one that reads as
 * all ones are unreadable (H3). It is needed as the model pcie_read() is checked against. It is
 * used by check_reads() and check_writes().
 *
 * @param[in]  r      The register's index in regs.
 * @param[out] pos    Receives where it lies; 0 unless it can be read.
 * @param[out] value  Receives its value; 0 unless it can be read.
 *
 * @return What pcie_read() must return.
 */
[[nodiscard]] static enum pcie_status model_read(size_t r, unsigned *pos, uint32_t *value)
{
    *pos = 0;
    *value = 0;
    unsigned start = 0;
    // The header
    unsigned end = 0x40;
    if (regs[r].place != HEADER) {
        const bool extended = regs[r].place == L1PM;
        const unsigned at = find_capability(extended ? 0x001e : 0x10, extended);
        if (at == 0) {
            return read_at(0x00, 2) != UINT16_MAX ? PCIE_ABSENT : PCIE_UNREADABLE;
        }
        // A capability lies past the header, a normal one in the first 256 bytes, an extended
        // one after them.
        const unsigned begin = extended ? 0x100 : 0x40;
        end = extended ? 0x1000 : 0x100;
        if (at < begin || at >= end) {
            return PCIE_UNREADABLE;
        }
        start = at;
    }
    if (start + regs[r].offset + regs[r].width > end) {
        return PCIE_UNREADABLE;
    }
    const uint32_t read = read_at(start + regs[r].offset, regs[r].width);
    if (read == (regs[r].width == 4 ? UINT32_MAX : UINT16_MAX)) {
        return PCIE_UNREADABLE;
    }
    *pos = start + regs[r].offset;
    *value = read;
    return PCIE_OK;
}

/**
 * @brief Returns the index of @p reg in regs.
 *
 * @details It is needed to find a register's row by its name. It is used by check_reads() and
 * check_writes().
 *
 * @param[in] reg  The register, which regs lists.
 *
 * @return Its index.
 */
[[nodiscard]] static size_t index_of(enum pcie_reg reg)
{
    size_t r = 0;
    while (regs[r].reg != reg) {
        r++;
    }
    return r;
}

// ---- the config file

/**
 * @brief Writes the model's config file over the fake device's, and aborts if it can't.
 *
 * @details It is needed so that libpci reads the input as the device's configuration space. It
 * runs first for each input.
 */
static void write_config(void)
{
    const int fd = open(CONFIG, O_WRONLY | O_TRUNC | O_CLOEXEC | O_NOFOLLOW);
    size_t done = 0;
    while (fd >= 0 && done < config_length) {
        const ssize_t n = write(fd, &config[done], config_length - done);
        if (n <= 0) {
            break;
        }
        done += (size_t)n;
    }
    if (fd < 0 || done != config_length || close(fd) != 0) {
        perror("fuzz_pcie: the config file");
        abort();
    }
}

/**
 * @brief Checks that the fake device's config file holds what the model has, byte for byte.
 *
 * @details It is needed to see exactly what a write changed (H2). It is used by check_writes()
 * after each write.
 */
static void check_config(void)
{
    static uint8_t now[sizeof config + 1];
    const int fd = open(CONFIG, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    size_t length = 0;
    while (fd >= 0 && length < sizeof now) {
        const ssize_t n = read(fd, &now[length], sizeof now - length);
        if (n <= 0) {
            break;
        }
        length += (size_t)n;
    }
    if (fd < 0 || close(fd) != 0) {
        perror("fuzz_pcie: the config file");
        abort();
    }
    FUZZ_CHECK(length == config_length && memcmp(now, config, length) == 0);
}

// ---- the checks

/**
 * @brief Checks every register's read against the model, and the port type, the speeds and the
 * words pcie.c gives.
 *
 * @details pcie_read() must give the model's result and value; the port type and the speeds must be
 * the fields of the model's values; and the words link and status show must be those for the
 * model's value, whether pcie.c reads the register afresh or the caller reads it first. It is
 * needed because link judges the link from these reads, and status and link show these words.
 * It runs for each input, after write_config().
 */
static void check_reads(void)
{
    for (size_t r = 0; r < REGS; r++) {
        uint32_t got = 12345;
        uint32_t want = 0;
        unsigned pos = 0;
        FUZZ_CHECK(pcie_read(ADDRESS, regs[r].reg, &got) == model_read(r, &pos, &want) && got == want);
    }

    // What pcie.c reads and puts in words, from the model's values
    unsigned pos = 0;
    uint32_t value = 0;
    uint32_t read = 0;
    char got[PCIE_TEXT_SIZE];
    char want[PCIE_TEXT_SIZE];
    unsigned type = 99;
    enum pcie_status status = model_read(index_of(PCIE_REG_CAPABILITIES), &pos, &value);
    FUZZ_CHECK(pcie_port_type(ADDRESS, &type) == (status == PCIE_OK) && (status != PCIE_OK || type == (value & 0x00f0u) >> 4u));
    status = model_read(index_of(PCIE_REG_LINK_CAPABILITIES), &pos, &value);
    FUZZ_CHECK(pcie_max_speed(ADDRESS) == (status == PCIE_OK ? value & 0x000fu : 0));
    status = model_read(index_of(PCIE_REG_LINK_STATUS), &pos, &value);
    FUZZ_CHECK(pcie_current_speed(ADDRESS) == (status == PCIE_OK ? value & 0x000fu : 0));
    // Link Status and Link Control 2 are read first, then put in words, as link and status do;
    // each read is a statement of its own, as a call's arguments have no order
    enum pcie_status read_status = pcie_read(ADDRESS, PCIE_REG_LINK_STATUS, &read);
    pcie_link_words(got, read_status, read);
    pcie_link_words(want, status, value);
    FUZZ_CHECK(strcmp(got, want) == 0);
    status = model_read(index_of(PCIE_REG_LINK_CONTROL_2), &pos, &value);
    read_status = pcie_read(ADDRESS, PCIE_REG_LINK_CONTROL_2, &read);
    pcie_lnkctl2_words(got, read_status, read);
    pcie_lnkctl2_words(want, status, value);
    FUZZ_CHECK(strcmp(got, want) == 0);
    status = model_read(index_of(PCIE_REG_LINK_CONTROL), &pos, &value);
    pcie_aspm_line(got, ADDRESS);
    pcie_aspm_words(want, status, value);
    FUZZ_CHECK(strcmp(got, want) == 0);
    status = model_read(index_of(PCIE_REG_L1SS_CONTROL_1), &pos, &value);
    pcie_l1ss_line(got, ADDRESS);
    pcie_l1ss_words(want, status, value);
    FUZZ_CHECK(strcmp(got, want) == 0);
}

/**
 * @brief Checks a masked write of each register egpuctl writes, and of Link Status, against the
 * model.
 *
 * @details Each gets a value and a mask from the input. A register that can be read must take
 * setpci's VALUE:MASK at its width, and nothing else in the config file may change (H2); one that
 * can't be read must not be written at all (H3); and Link Status, which egpuctl never writes, as
 * a write would clear its status bits, must be refused. It is needed because link --lock and
 * link --unlock write these registers as root. It runs for each input, last.
 *
 * @param[in] data  The input, which seeds the values and the masks.
 * @param[in] size  Its size in bytes.
 */
static void check_writes(const uint8_t *data, size_t size)
{
    static const enum pcie_reg written[] = { PCIE_REG_LINK_CONTROL, PCIE_REG_LINK_CONTROL_2, PCIE_REG_L1SS_CONTROL_1, PCIE_REG_LINK_STATUS };
    struct fuzz_random random;
    fuzz_random_seed(&random, data, size);
    for (size_t w = 0; w < sizeof written / sizeof written[0]; w++) {
        const size_t r = index_of(written[w]);
        const uint32_t value = (uint32_t)fuzz_random_next(&random);
        const uint32_t mask = (uint32_t)fuzz_random_next(&random);
        unsigned pos = 0;
        uint32_t old = 0;
        enum pcie_status want = model_read(r, &pos, &old);
        uint32_t result = 0;
        if (written[w] == PCIE_REG_LINK_STATUS) {
            want = PCIE_WRITE_FAILED;
        } else if (want == PCIE_OK) {
            // setpci's VALUE:MASK, at the register's width
            result = (old & ~mask) | (value & mask);
            result &= regs[r].width == 4 ? UINT32_MAX : (uint32_t)UINT16_MAX;
            for (unsigned i = 0; i < regs[r].width; i++) {
                config[pos + i] = (uint8_t)(result >> (8u * i));
            }
        }
        uint32_t got = 12345;
        FUZZ_CHECK(pcie_write(ADDRESS, written[w], value, mask, &got) == want && got == result);
        check_config();
    }
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    config_length = size < sizeof config ? size : sizeof config;
    if (config_length > 0) {
        memcpy(config, data, config_length);
    }
    write_config();
    check_reads();
    check_writes(data, size);
    return 0;
}
