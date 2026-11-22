// status.h - the status command, in v4's order: the lock record (where v4 showed its boot
// service), software that fights over the eGPU, the driver autoload blocks, then the eGPU's
// link and, with the driver loaded and the link locked, nvidia-smi's numbers. It changes
// nothing.
//
// With --json, the result line carries what status found:
//
//   lock            the record and whether it still applies: "state" is none, unreadable,
//                   failed, applies or lost, and with a record its result, gen, clocks, time,
//                   uptime and gpu
//   conflicts       the services that fight over the eGPU, such as "supergfxd"
//   blocks          boot_blacklist and modprobe_block: whether each is active
//   driver_loaded   whether the nvidia module is loaded
//   gpu             the GPU's address, and whether it answers on the bus
//   path            the PCI addresses from the GPU up to the root port
//   link            speed and width now, gpu_max_speed and port_max_speed, as generations
//   ports           for the port and the GPU: target_speed, autonomous, aspm (ASPM Control,
//                   0-3) and l1ss (the enable bits of L1 PM Substates Control 1)
//   nvidia          nvidia-smi's values as it printed them, or null when it didn't run
//
// A register that can't be read gives null.

#ifndef EGPUCTL_STATUS_H
#define EGPUCTL_STATUS_H

#include "args.h"

// Shows the status, then gives the result line. Stops with v4's message where v4's status
// stopped: not root, kernel lockdown, no eGPU.
void status_command(const struct args *args);

#endif
