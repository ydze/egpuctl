# The hardware simulator

`tests/fakesystem/hardware.py` plays the hardware's part for the harness (`docs/testing/harness.md`), and makes each run's timeline.
Not chosen: a register layer in egpuctl for the tests to replace, which would be a test hook (S5).

## How it starts

- With ROOT/hardware.json, which `simulate()` writes, run.sh (`docs/testing/fakesystem.md`) starts the simulator once the fakes are mounted, and stops it once COMMAND has ended.
- Each fake program tells the simulator as it starts (program.sh, through a file the simulator serves, `/sys/devices/pci0000:00/.egpuctl-hardware`), so its call goes into the timeline.

## What it serves

- The fake /sys/devices/pci0000:00, through FUSE, mounted over that path inside the namespace, so egpuctl's reads and writes of the registers, through libpci, and of power/control go through it; every other file there is served as the fake system has it.
- A register keeps only the bits software may change: Retrain Link reads 0, the L1 PM Substates Capabilities register can't be written, nor Link Status, but for its two bandwidth bits, which writing a 1 clears.

## What the hardware does

- Retrain Link on a root or downstream port retrains the link: both ends then show the lowest of the port's target speed and each end's highest speed.
- Or, as the scenario says, the link stays at the speed it had (the hardware ignores the lock), keeps training, or goes down, the GPU no longer answering.
- The kernel can refuse a device's writes.
- The box can drop off the bus and come back: new inode numbers, registers as they start out.
- As the driver loads, which the fake modprobe tells the simulator, the driver can change registers or retrain the link, and the link can go down.

## A hazard

The driver loading while Link Control 2 of the port or the GPU allows autonomous speed changes, which would reset the user's computer once rendering starts, or the run ending like that.
egpuctl must never cause one.

## The timeline

- Everything a run did, in order: each message it logged, each program it ran, each write with its register in setpci's notation (from its offset and width), the value before, the value written and what reads back, and what the hardware did.
- The simulator sends each as a marker to /dev/log, between the program's own messages, so one stream holds them exactly in order.
- A write wider than its register shows as another register, a 32-bit one at Link Control as `CAP_EXP+10.l` (H2).
- The expected files are UTF-8, but hold only printable ASCII and the bullet that starts a step's title and a closing text (`texts.OUTPUT_BULLET`); a text with anything else shows as a JSON string.

They show each on a line of its own:

| Line | For |
| --- | --- |
| `info`, `warn` or `fail`, and the text | egpuctl's messages |
| `run` and the command | a program |
| `write`, the device, the register, the value before `->` the value written, and what reads back where that differs, or `refused` where the kernel refuses the write | a register's write |
| `power` | a power/control write |
| `hw` | what the hardware did |
