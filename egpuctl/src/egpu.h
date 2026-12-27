/**
 * @file egpu.h
 * @brief Finding the eGPU: the NVIDIA GPU on the PCI bus, its functions, and the PCI path from it
 * up to the root port.
 *
 * @details Finds the one NVIDIA GPU on the PCI bus, or the one --gpu names, lists the functions of
 * its device, and works out the PCI path from it up to the root port, whose second device is the
 * port right above the GPU: the lock goes on both. It all comes from sysfs: /sys/bus/pci/devices
 * has an entry for every PCI device, named by its address, with the device's vendor and class in
 * it, and each entry links to the device's folder under /sys/devices, whose path runs through every
 * bridge above the device. It is needed because every register egpuctl reads or writes belongs to a
 * device on that path, the GPU included, or to another function of one. It is used in link's and
 * clock's checks, before they read a register, and in status, before it shows the link.
 *
 * @par The path on the user's computer
 * The GPU's folder under /sys/devices, and what each device on its path is:
 * @verbatim
 *   /sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.0
 *                           root port    switch,      switch,      the GPU
 *                                        upstream     downstream
 * @endverbatim
 * So the path is 0000:03:00.0 0000:02:00.0 0000:01:00.0 0000:00:01.1, and the port right above
 * the GPU is 0000:02:00.0.
 *
 * @see egpu.c
 *
 * @author Claude Code (Anthropic)
 * @par Reviewer
 * Yuriy Dzera
 */

#ifndef EGPUCTL_EGPU_H
#define EGPUCTL_EGPU_H

#include <stddef.h>

// For PCI_ADDRESS_SIZE.
#include "args.h"
// For SYSFS_PATH_SIZE.
#include "sysfs.h"

/** @brief NVIDIA's PCI vendor ID: what the search looks for, and what the GPU must answer with. */
constexpr unsigned EGPU_VENDOR_NVIDIA = 0x10de;

/** @brief How many functions a PCI device has at most, numbered 0 to 7. */
constexpr size_t EGPU_FUNCTIONS_MAX = 8;

/**
 * @brief How many devices a PCI path holds at most.
 *
 * @details Each device on a sysfs path takes PCI_ADDRESS_SIZE characters of it ("/0000:03:00.0"),
 * so a path that fits SYSFS_PATH_SIZE never holds more devices than this.
 */
constexpr size_t EGPU_PATH_MAX = SYSFS_PATH_SIZE / PCI_ADDRESS_SIZE;

/** @brief How many GPUs "Several NVIDIA GPUs found" lists at most. */
constexpr size_t EGPU_GPUS_MAX = 16;

/**
 * @brief Size of the text egpu_join() writes for any list in struct egpu.
 *
 * @details Each address takes PCI_ADDRESS_SIZE: its characters, then a space or the closing NUL.
 */
constexpr size_t EGPU_LIST_SIZE = EGPU_PATH_MAX * PCI_ADDRESS_SIZE;

/** @brief What egpu_find() found. */
struct egpu {
    /** The GPU. */
    char gpu[PCI_ADDRESS_SIZE];
    /** The port right above it, path[1]. */
    char port[PCI_ADDRESS_SIZE];
    /** How many of functions hold an address. */
    size_t function_count;
    /** Every function of the GPU's device, the GPU itself included, in order. */
    char functions[EGPU_FUNCTIONS_MAX][PCI_ADDRESS_SIZE];
    /** How many of path hold an address. */
    size_t path_length;
    /** The GPU, the port above it, and so on up to the root port. */
    char path[EGPU_PATH_MAX][PCI_ADDRESS_SIZE];
    /** How many NVIDIA GPUs the search found, for "Several NVIDIA GPUs found". */
    size_t gpu_count;
    /** The first EGPU_GPUS_MAX of them, by address. */
    char gpus[EGPU_GPUS_MAX][PCI_ADDRESS_SIZE];
};

/** @brief What egpu_find() found, or why it found no eGPU. */
enum egpu_result {
    /** The eGPU, its path and the port above it. */
    EGPU_FOUND,
    /** No NVIDIA GPU on the bus. */
    EGPU_NO_GPU,
    /** More than one, and no --gpu to choose. */
    EGPU_SEVERAL_GPUS,
    /** The GPU isn't on the bus: --gpu's, or one unplugged just now. */
    EGPU_NOT_FOUND,
    /** Its sysfs path can't be resolved. */
    EGPU_NO_PATH,
    /** Nothing is above it on the path. */
    EGPU_NO_PORT,
};

/**
 * @brief Finds the eGPU and fills @p egpu.
 *
 * @details Without --gpu, looks through /sys/bus/pci/devices for the one NVIDIA GPU on the bus:
 * vendor 0x10de, class 0x0300xx (a VGA controller) or 0x0302xx (a 3D controller). With --gpu, it
 * takes that address without a search, whatever the device is, so the user can name a GPU the
 * search wouldn't count. Then it checks that the GPU is on the bus, lists its device's functions,
 * and takes the PCI path from the end of its resolved sysfs path. It is needed because every
 * command that looks at the hardware works on that GPU and the devices above it. It is used in
 * link's and clock's checks and in status, and again by link --lock and link --unlock to check that
 * the GPU and the port above it are still the same (H1).
 *
 * @param[in]  address  The GPU's address: --gpu's, or the one found before, to check it again; or
 *                      "" to search the bus.
 * @param[out] egpu     Receives what was found; after a failure, what egpu_fail() needs.
 *
 * @retval EGPU_FOUND  @p egpu holds the GPU, its functions, its path and the port above it.
 * @return Otherwise why no eGPU was found.
 */
[[nodiscard]] enum egpu_result egpu_find(const char address[static PCI_ADDRESS_SIZE], struct egpu *egpu);

/**
 * @brief Stops egpuctl with the message for why no eGPU was found.
 *
 * @details Fails with the result code and the text for @p result; for several GPUs, the text lists
 * the first EGPU_GPUS_MAX by address. It is needed so that every command reports these the same
 * way, in the same words. It is used when egpu_find() found no eGPU, and when the GPU it found
 * turns out not to be there after all.
 *
 * @param[in] result  Why no eGPU was found; not EGPU_FOUND.
 * @param[in] egpu    What egpu_find() filled in.
 *
 * @pre @p result is not EGPU_FOUND.
 */
[[noreturn]] void egpu_fail(enum egpu_result result, const struct egpu *egpu);

/**
 * @brief Lists every function of the device at @p address that is on the bus.
 *
 * @details Looks in /sys/bus/pci/devices for functions 0 to 7 of the device, the device itself
 * included, and gives those that are there in order. It is needed because a device can have other
 * functions, such as the GPU's audio, and link --lock has to keep them awake and turn their ASPM
 * off too. It is used when egpu_find() finds the eGPU, and when link --lock turns off ASPM
 * on each link of the path, for the device below each port.
 *
 * @param[in]  address    Any function of the device.
 * @param[out] functions  Receives the addresses of the functions that are on the bus.
 *
 * @return How many functions are in @p functions, 0 to EGPU_FUNCTIONS_MAX.
 */
[[nodiscard]] size_t egpu_functions(const char address[static PCI_ADDRESS_SIZE], char functions[static EGPU_FUNCTIONS_MAX][PCI_ADDRESS_SIZE]);

/**
 * @brief Takes the PCI devices from the end of a resolved sysfs path into @p egpu, the last first.
 *
 * @details Reads @p path back from its end, one part at a time, up to the first part that isn't a
 * PCI address: ".../pci0000:00/0000:00:01.1/0000:01:00.0" gives 0000:01:00.0, then 0000:00:01.1.
 * It is needed to turn the GPU's folder under /sys/devices into the path of devices from the GPU
 * up to the root port. It is used by egpu_find(), and by the unit tests and the fuzzer, which can
 * give it any path.
 *
 * @param[in]  path  A path as realpath() gives it.
 * @param[out] egpu  Receives the devices in path, and their count in path_length.
 *
 * @retval true   The devices are in @p egpu; none if the path doesn't end with one.
 * @retval false  There are more than EGPU_PATH_MAX, which a path that fits SYSFS_PATH_SIZE can't
 *                have; path_length is 0.
 */
[[nodiscard]] bool egpu_parse_path(const char *path, struct egpu *egpu);

/**
 * @brief Writes the first @p count addresses of @p list into @p text, with a space between.
 *
 * @details Gives "" for no address, and no space after the last. It is needed to show the path and
 * the functions in a message, and to list the GPUs found. It is used when a command shows the eGPU
 * it found, and when egpu_fail() lists several GPUs.
 *
 * @param[out] text   Receives the addresses, NUL-terminated.
 * @param[in]  list   The addresses.
 * @param[in]  count  How many to join; at most EGPU_PATH_MAX are.
 */
void egpu_join(char text[static EGPU_LIST_SIZE], const char list[][PCI_ADDRESS_SIZE], size_t count);

#endif
