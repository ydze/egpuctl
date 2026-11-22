// egpu.h - finding the eGPU, as v4's discover() does: the NVIDIA GPU on the PCI bus, its
// functions, and the PCI path from it up to the root port.
//
// It all comes from sysfs. /sys/bus/pci/devices has an entry for every PCI device, named by
// its address, with the device's vendor and class in it. Each entry links to the device's
// folder under /sys/devices, whose path runs through every bridge above the device. On this
// laptop:
//
//   /sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/0000:02:00.0/0000:03:00.0
//                           root port    switch,      switch,      the GPU
//                                        upstream     downstream
//
// So the path is 0000:03:00.0 0000:02:00.0 0000:01:00.0 0000:00:01.1, and the port right
// above the GPU, where the lock goes, is 0000:02:00.0.

#ifndef EGPUCTL_EGPU_H
#define EGPUCTL_EGPU_H

#include <stddef.h>

#include "args.h"    // PCI_ADDRESS_SIZE
#include "sysfs.h"   // SYSFS_PATH_SIZE

// NVIDIA's PCI vendor ID, which v4 looks for and checks the GPU still answers with
constexpr unsigned EGPU_VENDOR_NVIDIA = 0x10de;

// A PCI device has at most 8 functions, 0 to 7.
constexpr size_t EGPU_FUNCTIONS_MAX = 8;

// Each device on a sysfs path takes PCI_ADDRESS_SIZE characters of it ("/0000:03:00.0"), so a
// path that fits SYSFS_PATH_SIZE never holds more devices than this.
constexpr size_t EGPU_PATH_MAX = SYSFS_PATH_SIZE / PCI_ADDRESS_SIZE;

// The most GPUs that "Several NVIDIA GPUs found" lists
constexpr size_t EGPU_GPUS_MAX = 16;

// What egpu_join() needs for any of the lists below: each address takes PCI_ADDRESS_SIZE,
// with a space or the terminating NUL after it.
constexpr size_t EGPU_LIST_SIZE = EGPU_PATH_MAX * PCI_ADDRESS_SIZE;

// What egpu_find() found, with v4's names in brackets
struct egpu {
    char gpu[PCI_ADDRESS_SIZE];    // the GPU [GPU]
    char port[PCI_ADDRESS_SIZE];   // the port right above it, path[1] [DSP]

    // Every function of the GPU's device, the GPU itself included [GPU_FUNCS]
    size_t function_count;
    char functions[EGPU_FUNCTIONS_MAX][PCI_ADDRESS_SIZE];

    // The GPU, the port above it, and so on up to the root port [CHAIN]
    size_t path_length;
    char path[EGPU_PATH_MAX][PCI_ADDRESS_SIZE];

    // The NVIDIA GPUs the search found, for "Several NVIDIA GPUs found": how many, and the
    // first EGPU_GPUS_MAX of them by address [found]
    size_t gpu_count;
    char gpus[EGPU_GPUS_MAX][PCI_ADDRESS_SIZE];
};

enum egpu_result {
    EGPU_FOUND,
    EGPU_NO_GPU,         // no NVIDIA GPU on the bus
    EGPU_SEVERAL_GPUS,   // more than one, and no --gpu to choose
    EGPU_NOT_FOUND,      // the GPU isn't on the bus: --gpu's, or one unplugged just now
    EGPU_NO_PATH,        // its sysfs path can't be resolved
    EGPU_NO_PORT,        // nothing above it on the path
};

// Finds the eGPU as v4's discover() does. ADDRESS is --gpu's, as args_parse() checked it, or
// "" to look for the one NVIDIA GPU on the bus: vendor 0x10de, class 0x0300xx (a VGA
// controller) or 0x0302xx (a 3D controller).
[[nodiscard]] enum egpu_result egpu_find(const char address[static PCI_ADDRESS_SIZE],
                                         struct egpu *egpu);

// Stops egpuctl with v4's message for why egpu_find() found no eGPU.
[[noreturn]] void egpu_fail(enum egpu_result result, const struct egpu *egpu);

// v4's funcs_of(): every function of the device at ADDRESS that is on the bus, the device
// itself included, in order, into FUNCTIONS. Gives how many.
[[nodiscard]] size_t egpu_functions(const char address[static PCI_ADDRESS_SIZE],
                                    char functions[static EGPU_FUNCTIONS_MAX][PCI_ADDRESS_SIZE]);

// The PCI devices at the end of a resolved sysfs path, the last one first, up to the first
// part that isn't a PCI address: ".../pci0000:00/0000:00:01.1/0000:01:00.0" gives 0000:01:00.0
// and 0000:00:01.1. Fills egpu->path and egpu->path_length. False if there are more than
// EGPU_PATH_MAX, which a path that fits SYSFS_PATH_SIZE can't have.
[[nodiscard]] bool egpu_parse_path(const char *path, struct egpu *egpu);

// The first COUNT addresses of LIST with a space between, as v4 printed ${CHAIN[*]}. COUNT
// is at most EGPU_PATH_MAX.
void egpu_join(char text[static EGPU_LIST_SIZE], const char list[][PCI_ADDRESS_SIZE],
               size_t count);

#endif
