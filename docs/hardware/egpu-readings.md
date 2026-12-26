# The eGPU's readings

What was read of the eGPU path on the user's computer, with dates; the reference, `reference()` in `tests/fakesystem/fakesys.py`, and the tests model it.

## The path

From sysfs on Nov 22, cached attributes only:

- The root port 0000:00:01.1 (1022:150a); then the box's switch, with its upstream port 0000:01:00.0 and its downstream ports 0000:02:00.0 to 0000:02:03.0 (8086:5786); then the GPU 0000:03:00.0 (10de:2d04, class 0x030000) and its audio function 0000:03:00.1 (10de:22eb, class 0x040300).
- The iGPU is 0000:63:00.0 (1002:150e); its class is 0x038000, and it isn't NVIDIA's, so the search for the eGPU skips it.
- The GPU's driver link is relative: `../../../../../../bus/pci/drivers/nvidia`.

## The registers

- As the journal had them on Nov 22: the link at 16GT/s (Gen4) x4, the GPU's max Gen5 and the port's Gen4; Link Control 2 on the port targets Gen4 and on the GPU Gen5, both with autonomous speed changes on, until the lock sets Gen4 with them off on both.
- ASPM is off everywhere, and no device on the path has L1 PM Substates.
- The reference's widths, and the link from the root port to the box (a PCIe tunnel through USB4), are assumed.
- Raw, as the lock's plan showed them on Nov 23, before the lock: Link Control is 0x0040 (Common Clock Configuration) on every device on the path and the GPU's audio function, but 0x0c40 on the port, where the kernel's PCIe bandwidth controller has set the two link bandwidth interrupt enables too.
- Link Control 2 is 0x0044 on the port, Selectable De-emphasis besides the Gen4 target, and 0x0005 on the GPU; so the lock writes 0x0064 on the port and 0x0024 on the GPU, and the retrain 0x0c60; the masks keep the other bits.
- power/control is `on` for the GPU, which has no driver yet, and `auto` for the other devices.
- The reference has 0x0040 and 0x0004 on the port, and `auto` everywhere.
- The unlock's plan, on Dec 5 before a lock, showed the writes `0044 -> 0044` on the port and `0005 -> 0005` on the GPU: the unlock's defaults are what the computer starts with, Selectable De-emphasis on the port kept.
- After every lock, from Nov 27 on, Link Control 2 is at Gen4 with autonomous speed changes off on the port and the GPU, after the lock and after the driver's load: the driver changes neither.
