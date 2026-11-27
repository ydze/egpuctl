// fuzz_pcie.c - fuzzes the register reader (pcie.c, through libpci) on the input's bytes as a
// device's configuration space: the config file of the fake device 0000:03:00.0, which this
// target writes for each input. So it runs only on a fake system, in the test's namespace, where
// fake_device.py starts it, and refuses to start anywhere else: nothing it writes, a config file
// or through pcie_write() a register, may ever reach a real device.
//
// Each register egpuctl reads must read as a model written here says: libpci's capability lists
// followed as pciutils 3.15 follows them (lib/caps.c; v4tools.py fakes setpci the same way), then
// pcie.c's rules from pcie.h. A register in a capability that lies where none can be, or runs
// past the end of its part, or that reads as all ones, can't be read (H3); one whose capability
// isn't there is absent while the device answers. v4's words for each must be those for the
// model's value. Then the three registers egpuctl writes, and one it never writes, each with a
// value and a mask from the input: afterwards the config file must hold exactly what setpci's
// masked write leaves there, at the register's width (H2), or be as it was where the register
// can't be read (H3), or is one egpuctl never writes.

#include <fcntl.h>
#include <linux/magic.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <unistd.h>

#include "fuzz.h"
#include "pcie.h"

static constexpr char ADDRESS[] = "0000:03:00.0";
static constexpr char CONFIG[] = "/sys/bus/pci/devices/0000:03:00.0/config";
static constexpr char MARKER[] = "/sys/.egpuctl-fake";   // what fakesys.py puts in a fake /sys

// The registers egpuctl uses, from the PCI Express Base Specification: where each lies, at what
// offset into its place, and its width
enum place {
    HEADER,
    EXPRESS,   // the PCI Express capability, ID 0x10
    L1PM,      // the L1 PM Substates extended capability, ID 0x001e
};
static const struct {
    enum pcie_reg reg;
    enum place place;
    unsigned offset;
    unsigned width;
} regs[] = {
    { PCIE_REG_VENDOR_ID, HEADER, 0x00, 2 },
    { PCIE_REG_CAPABILITIES, EXPRESS, 0x02, 2 },
    { PCIE_REG_LINK_CAPABILITIES, EXPRESS, 0x0c, 4 },
    { PCIE_REG_LINK_CONTROL, EXPRESS, 0x10, 2 },
    { PCIE_REG_LINK_STATUS, EXPRESS, 0x12, 2 },
    { PCIE_REG_LINK_CONTROL_2, EXPRESS, 0x30, 2 },
    { PCIE_REG_L1SS_CONTROL_1, L1PM, 0x08, 4 },
};
static constexpr size_t REGS = sizeof regs / sizeof regs[0];
static_assert(REGS == PCIE_REG_COUNT, "every register egpuctl reads");

int LLVMFuzzerInitialize(int *, char ***)
{
    struct statfs fs;
    struct stat st;
    if (access(MARKER, F_OK) != 0 || statfs(CONFIG, &fs) != 0 || fs.f_type == SYSFS_MAGIC
        || stat(CONFIG, &st) != 0 || !S_ISREG(st.st_mode)) {
        (void)fprintf(stderr, "fuzz_pcie: %s isn't a fake device's config file, so nothing is "
                              "written: run it through tests/fuzz/fake_device.py\n", CONFIG);
        exit(2);
    }
    return 0;
}

// ---- the model

static uint8_t config[4096];   // the config file, as the model has it
static size_t config_length;

// WIDTH bytes at POS, as libpci's sysfs method reads them: little-endian, or all ones where the
// file ends before them, as a short read gives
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

// libpci's capability lists, as pciutils 3.15 follows them: where the first capability with ID
// lies, among the normal ones, or with EXTENDED among the extended ones; 0 if there is none. The
// extended ones are looked for only if the normal ones have a PCI Express capability.
[[nodiscard]] static unsigned find_capability(unsigned id, bool extended)
{
    unsigned found = 0;
    bool express = false;
    if ((read_at(0x06, 2) & 0x0010u) != 0) {   // Status: Capabilities List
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

// What pcie_read() must give for regs[R]; *POS is where it lies
[[nodiscard]] static enum pcie_status model_read(size_t r, unsigned *pos, uint32_t *value)
{
    *pos = 0;
    *value = 0;
    unsigned start = 0;
    unsigned end = 0x40;   // the header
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

[[nodiscard]] static size_t index_of(enum pcie_reg reg)
{
    size_t r = 0;
    while (regs[r].reg != reg) {
        r++;
    }
    return r;
}

// ---- the config file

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

// The config file holds what the model has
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

static void check_reads(void)
{
    for (size_t r = 0; r < REGS; r++) {
        uint32_t got = 12345;
        uint32_t want = 0;
        unsigned pos = 0;
        FUZZ_CHECK(pcie_read(ADDRESS, regs[r].reg, &got) == model_read(r, &pos, &want)
                   && got == want);
    }

    // What pcie.c reads and puts in v4's words, from the model's values
    unsigned pos = 0;
    uint32_t value = 0;
    char got[PCIE_TEXT_SIZE];
    char want[PCIE_TEXT_SIZE];
    unsigned type = 99;
    enum pcie_status status = model_read(index_of(PCIE_REG_CAPABILITIES), &pos, &value);
    FUZZ_CHECK(pcie_port_type(ADDRESS, &type) == (status == PCIE_OK)
               && (status != PCIE_OK || type == (value & 0x00f0u) >> 4u));
    status = model_read(index_of(PCIE_REG_LINK_CAPABILITIES), &pos, &value);
    FUZZ_CHECK(pcie_max_speed(ADDRESS) == (status == PCIE_OK ? value & 0x000fu : 0));
    status = model_read(index_of(PCIE_REG_LINK_STATUS), &pos, &value);
    FUZZ_CHECK(pcie_current_speed(ADDRESS) == (status == PCIE_OK ? value & 0x000fu : 0));
    pcie_link_line(got, ADDRESS);
    pcie_link_words(want, status, value);
    FUZZ_CHECK(strcmp(got, want) == 0);
    status = model_read(index_of(PCIE_REG_LINK_CONTROL_2), &pos, &value);
    pcie_lnkctl2_line(got, ADDRESS);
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

static void check_writes(const uint8_t *data, size_t size)
{
    static const enum pcie_reg written[] = {
        PCIE_REG_LINK_CONTROL, PCIE_REG_LINK_CONTROL_2, PCIE_REG_L1SS_CONTROL_1,
        PCIE_REG_LINK_STATUS,   // which egpuctl never writes: a write would clear its status bits
    };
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
