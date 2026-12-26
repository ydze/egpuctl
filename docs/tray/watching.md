# What the tray watches

How the tray knows the box has settled, and where its GPU numbers come from; its states are in `docs/tray/states.md`.

## Settling

- The box drops and reconnects once or twice while it starts.
- So Ready means the GPU is present and no USB4 or PCI event has touched the eGPU path for the settle time: 20 s by default, adjustable.
- Events come from udev through libudev, which is part of systemd.
- At start-up the tray reads the current state from sysfs and the two records.

## GPU numbers

- Only in Locked and Not responding, one long-running `nvidia-smi --query-gpu=… --loop=2` process reports every 2 s: P-state, clocks, power, temperature, utilization, memory use, and link speed and width.
- Like `status`, the tray never wakes a GPU whose link may not be locked, as that can reset the user's computer.
- It can't read Link Control 2 without root, so it trusts the lock record, and never runs nvidia-smi in "Driver loaded, no lock", "Failed" or "Lock lost".
- If nvidia-smi prints nothing for 10 s, the tray switches to Not responding and stops waiting for that process.
- Nothing NVIDIA is touched before the lock has loaded the driver.
