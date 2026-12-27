/**
 * @file egpu.c
 * @brief Implementation of egpu.h: the eGPU found in sysfs.
 *
 * @details Implements egpu.h by reading /sys/bus/pci/devices: the vendor and class of every
 * device to find NVIDIA's GPUs, the entries of a device's functions, and where the GPU's entry
 * links to under /sys/devices for its path. The GPUs found are kept sorted by address, so what
 * egpuctl lists doesn't depend on the order the folder is read in. Keeping the search in one file
 * is needed so that every command finds the GPU the same way, and a review finds each test in one
 * place. It runs in link's and clock's checks and in status, and again when link --lock or link
 * --unlock checks the target (H1).
 *
 * @see egpu.h
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#include "egpu.h"

#include <dirent.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "exit_codes.h"
#include "output.h"
#include "texts.h"

/** @brief The folder with an entry for every PCI device, named by its address. */
static constexpr char DEVICES[] = "/sys/bus/pci/devices";

/**
 * @name GPU classes
 * The classes that count as a GPU, without the programming interface, which is the low byte.
 */
/** @{ */
/** VGA compatible controller. */
static constexpr unsigned CLASS_VGA = 0x0300;
/** 3D controller. */
static constexpr unsigned CLASS_3D = 0x0302;
/** @} */

/**
 * @brief Tells whether the device at @p address is an NVIDIA GPU, by its vendor and class.
 *
 * @details Reads the device's vendor and class from sysfs: vendor 0x10de, and class 0x0300xx or
 * 0x0302xx. A device whose vendor or class can't be read isn't one. It is needed to tell the GPU
 * from the other devices on the bus. It is used for every entry of /sys/bus/pci/devices named by a
 * PCI address when no --gpu is given.
 *
 * @param[in] address  The device's PCI address.
 *
 * @retval true   It is an NVIDIA VGA or 3D controller.
 * @retval false  It isn't, or its vendor or class can't be read.
 */
[[nodiscard]] static bool is_nvidia_gpu(const char *address)
{
    char path[SYSFS_PATH_SIZE];
    unsigned vendor = 0;
    unsigned class_code = 0;
    if (!sysfs_path(path, "%s/%s/vendor", DEVICES, address) || sysfs_read_hex(path, 0xffff, &vendor) != SYSFS_OK || !sysfs_path(path, "%s/%s/class", DEVICES, address) || sysfs_read_hex(path, 0xffffff, &class_code) != SYSFS_OK) {
        return false;
    }
    const unsigned class_only = class_code >> 8u;
    return vendor == EGPU_VENDOR_NVIDIA && (class_only == CLASS_VGA || class_only == CLASS_3D);
}

/**
 * @brief Adds @p address to the GPUs found, keeping them sorted.
 *
 * @details Inserts @p address into egpu->gpus in order of address, and counts it in
 * egpu->gpu_count. When the list is full, it keeps the first ones by address, and gpu_count still
 * counts every GPU. It is needed so that "Several NVIDIA GPUs found" lists the same GPUs in the
 * same order whatever order the folder is read in. It is used for each NVIDIA GPU the search
 * finds.
 *
 * @param[in,out] egpu     Holds the GPUs found so far.
 * @param[in]     address  The GPU found.
 */
static void add_gpu(struct egpu *egpu, const char address[static PCI_ADDRESS_SIZE])
{
    size_t kept = egpu->gpu_count < EGPU_GPUS_MAX ? egpu->gpu_count : EGPU_GPUS_MAX;
    egpu->gpu_count++;

    // Where the address goes: after every one kept that comes before it.
    size_t at = 0;
    while (at < kept && strcmp(egpu->gpus[at], address) < 0) {
        at++;
    }
    if (at == EGPU_GPUS_MAX) {
        // After all the ones kept, and there's no room.
        return;
    }
    if (kept == EGPU_GPUS_MAX) {
        // The last one kept drops out.
        kept--;
    }
    if (at < kept) {
        memmove(egpu->gpus[at + 1], egpu->gpus[at], (kept - at) * PCI_ADDRESS_SIZE);
    }
    memcpy(egpu->gpus[at], address, PCI_ADDRESS_SIZE);
}

/**
 * @brief Searches the PCI bus for the one NVIDIA GPU.
 *
 * @details Reads every entry of the folder, adds each NVIDIA GPU to egpu->gpus, and takes the GPU
 * into egpu->gpu if it is the only one. A folder that couldn't be read to its end may hide a GPU,
 * so then none counts as found. It is needed because without --gpu, egpuctl works on the one NVIDIA
 * GPU there is. It is used by egpu_find() when no --gpu is given.
 *
 * @param[in,out] egpu  Receives the GPUs found and, if there is only one, the GPU.
 *
 * @retval EGPU_FOUND         The one GPU is in egpu->gpu.
 * @retval EGPU_NO_GPU        None was found, or the folder couldn't be read to its end.
 * @retval EGPU_SEVERAL_GPUS  More than one was found; egpu->gpus lists them.
 */
[[nodiscard]] static enum egpu_result search(struct egpu *egpu)
{
    DIR *folder = opendir(DEVICES);
    if (folder == nullptr) {
        // A folder that can't be read shows no GPU, as one read only in part does below.
        return EGPU_NO_GPU;
    }
    bool complete = false;
    for (;;) {
        errno = 0;
        const struct dirent *entry = readdir(folder);
        if (entry == nullptr) {
            complete = errno == 0;
            break;
        }
        // Only names that are full PCI addresses, as --gpu takes one: a device in a PCI domain
        // above ffff has a longer name, which egpuctl's buffers and messages don't take.
        if (args_is_pci_address(entry->d_name) && is_nvidia_gpu(entry->d_name)) {
            add_gpu(egpu, entry->d_name);
        }
    }
    // Nothing to lose: the folder was only read.
    (void)closedir(folder);

    if (!complete || egpu->gpu_count == 0) {
        return EGPU_NO_GPU;
    }
    if (egpu->gpu_count > 1) {
        return EGPU_SEVERAL_GPUS;
    }
    memcpy(egpu->gpu, egpu->gpus[0], PCI_ADDRESS_SIZE);
    return EGPU_FOUND;
}

size_t egpu_functions(const char address[static PCI_ADDRESS_SIZE], char functions[static EGPU_FUNCTIONS_MAX][PCI_ADDRESS_SIZE])
{
    // The kernel numbers a device's functions 0 to 7, and names each entry by its address, so
    // trying every number finds them all, in order.
    size_t count = 0;
    for (unsigned function = 0; function < EGPU_FUNCTIONS_MAX; function++) {
        char candidate[PCI_ADDRESS_SIZE];
        memcpy(candidate, address, sizeof candidate);
        candidate[sizeof candidate - 2] = (char)('0' + function);
        char path[SYSFS_PATH_SIZE];
        if (sysfs_path(path, "%s/%s", DEVICES, candidate) && sysfs_kind(path, true) == SYSFS_DIRECTORY) {
            memcpy(functions[count++], candidate, sizeof candidate);
        }
    }
    return count;
}

enum egpu_result egpu_find(const char address[static PCI_ADDRESS_SIZE], struct egpu *egpu)
{
    *egpu = (struct egpu){};

    if (address[0] == '\0') {
        const enum egpu_result result = search(egpu);
        if (result != EGPU_FOUND) {
            return result;
        }
    } else {
        // --gpu: the address given, without a search; the check below finds whether it is there.
        memcpy(egpu->gpu, address, PCI_ADDRESS_SIZE);
        egpu->gpu[PCI_ADDRESS_SIZE - 1] = '\0';
    }

    // The GPU must be on the bus: --gpu's address may name nothing, and the GPU found may have
    // gone since.
    char device[SYSFS_PATH_SIZE];
    if (!args_is_pci_address(egpu->gpu) || !sysfs_path(device, "%s/%s", DEVICES, egpu->gpu) || sysfs_kind(device, true) != SYSFS_DIRECTORY) {
        return EGPU_NOT_FOUND;
    }
    egpu->function_count = egpu_functions(egpu->gpu, egpu->functions);

    // The PCI addresses from the end of the resolved path. A device's folder is named by its
    // address, so the path must end with the GPU; anything else isn't its path.
    char resolved[SYSFS_PATH_SIZE];
    if (realpath(device, resolved) == nullptr || !egpu_parse_path(resolved, egpu) || egpu->path_length == 0 || strcmp(egpu->path[0], egpu->gpu) != 0) {
        return EGPU_NO_PATH;
    }
    if (egpu->path_length < 2) {
        return EGPU_NO_PORT;
    }
    memcpy(egpu->port, egpu->path[1], PCI_ADDRESS_SIZE);
    return EGPU_FOUND;
}

void egpu_fail(enum egpu_result result, const struct egpu *egpu)
{
    switch (result) {
    case EGPU_FOUND:
        // Not a failure.
        break;
    case EGPU_NO_GPU:
        output_fail(RESULT_NO_GPU, TXT_EGPU_NO_GPU);
    case EGPU_SEVERAL_GPUS: {
        const size_t listed = egpu->gpu_count < EGPU_GPUS_MAX ? egpu->gpu_count : EGPU_GPUS_MAX;
        char list[EGPU_LIST_SIZE];
        egpu_join(list, egpu->gpus, listed);
        output_fail(RESULT_SEVERAL_GPUS, TXT_EGPU_SEVERAL_GPUS, list, egpu->gpu_count > listed ? TXT_EGPU_MORE_GPUS : "");
    }
    case EGPU_NOT_FOUND:
        output_fail(RESULT_GPU_NOT_FOUND, TXT_EGPU_NOT_FOUND, egpu->gpu);
    case EGPU_NO_PATH:
        output_fail(RESULT_NO_GPU_PATH, TXT_EGPU_NO_PATH, egpu->gpu);
    case EGPU_NO_PORT:
        output_fail(RESULT_NO_PORT_ABOVE_GPU, TXT_EGPU_NO_PORT, egpu->gpu);
    }
    // Not reached: callers pass only failures, and each one exits above.
    exit(EXIT_FAILED);
}

bool egpu_parse_path(const char *path, struct egpu *egpu)
{
    egpu->path_length = 0;
    size_t end = strlen(path);
    for (;;) {
        size_t start = end;
        while (start > 0 && path[start - 1] != '/') {
            start--;
        }
        char name[PCI_ADDRESS_SIZE];
        if (end - start != sizeof name - 1) {
            // Too short or too long for a PCI address, such as pci0000:00, the host bridge, where
            // the PCI path starts.
            return true;
        }
        memcpy(name, &path[start], sizeof name - 1);
        name[sizeof name - 1] = '\0';
        if (!args_is_pci_address(name)) {
            // As long as a PCI address, but not one.
            return true;
        }
        if (egpu->path_length == EGPU_PATH_MAX) {
            egpu->path_length = 0;
            return false;
        }
        memcpy(egpu->path[egpu->path_length++], name, sizeof name);
        if (start == 0) {
            // A relative path ends here; realpath() never gives one.
            return true;
        }
        // Before the slash.
        end = start - 1;
    }
}

void egpu_join(char text[static EGPU_LIST_SIZE], const char list[][PCI_ADDRESS_SIZE], size_t count)
{
    size_t used = 0;
    for (size_t i = 0; i < count && i < EGPU_PATH_MAX; i++) {
        if (i > 0) {
            text[used++] = ' ';
        }
        const size_t length = strnlen(list[i], PCI_ADDRESS_SIZE - 1);
        memcpy(&text[used], list[i], length);
        used += length;
    }
    text[used] = '\0';
}
