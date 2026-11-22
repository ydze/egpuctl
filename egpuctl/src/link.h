// link.h - the eGPU's link as v4 shows and checks it: show_state() and check_alive(). status
// uses them, and run will before and after the lock.
//
// link_read() reads the registers show_state() shows, once, so its lines and status's JSON
// come from the same values.

#ifndef EGPUCTL_LINK_H
#define EGPUCTL_LINK_H

#include <stdint.h>

#include "egpu.h"
#include "pcie.h"

// One register, as pcie_read() gave it
struct link_register {
    enum pcie_status status;
    uint32_t value;   // 0 unless status is PCIE_OK
};

// The registers show_state() reads of one device
struct link_device {
    struct link_register capabilities;   // Link Capabilities: Max Link Speed
    struct link_register control;        // Link Control: ASPM Control
    struct link_register control_2;      // Link Control 2: the lock
    struct link_register l1ss;           // L1 PM Substates Control 1
};

// What show_state() shows
struct link_state {
    struct link_register status;   // the GPU's Link Status: the link's speed and width
    struct link_device port;       // the port above the GPU [DSP]
    struct link_device gpu;        // [GPU]
};

void link_read(const struct egpu *egpu, struct link_state *state);

// v4's show_state(): the link's speed and width, with the highest speed of the GPU and of the
// port; then for the port and the GPU, Link Control 2, ASPM and L1 substates
void link_show(const struct egpu *egpu, const struct link_state *state);

// v4's check_alive(): the GPU answers config reads with NVIDIA's vendor ID, and the port above
// it reports an active link, if it can report one (Data Link Layer Link Active)
[[nodiscard]] bool link_alive(const struct egpu *egpu);

// Link Control 2 holds a lock on the port and on the GPU: autonomous speed changes are off on
// both, so the link doesn't change its speed on its own
[[nodiscard]] bool link_locked(const struct link_state *state);

#endif
