# The link fix

The eGPU resets the user's computer unless its PCIe link speed is locked before the NVIDIA driver loads; egpuctl locks it.

## The problem

The GPU lowers its PCIe link speed when idle and raises it when rendering starts.
Over the USB4 link of the user's computer, that speed change resets the whole machine at once (kernel bug 221319).

## The fix

Before the driver loads, Link Control 2 on the switch's downstream port above the GPU, and on the GPU itself, is set to a target speed of Gen 4 with hardware autonomous speed changes off; then the link is retrained.
At its core it is three register writes, here with the addresses of the user's computer, which egpuctl finds on its own:

```
setpci -s 02:00.0 CAP_EXP+30.w=0024:002f   # Link Control 2 on the port: target 16 GT/s, no autonomous speed changes
setpci -s 03:00.0 CAP_EXP+30.w=0024:002f   # the same on the GPU
setpci -s 02:00.0 CAP_EXP+10.w=0020:0020   # Link Control on the port: retrain the link
```

Everything else makes that safe and visible: runtime power management off on the path, ASPM and L1 substates off, checks before and after, and the driver loaded by hand with runtime D3 off.
