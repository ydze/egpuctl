# Finding the eGPU

How `egpu.c` finds the GPU, the port above it, its functions and its PCI path, for `status`, the lock, the unlock and `clock`.

- `egpu_find()` returns a result (C3) and fills a `struct egpu`: the GPU, the port above it, the GPU's functions and the PCI path.
- `egpu_fail()` stops with the failure's message and code: `TXT_EGPU_NO_GPU` (`no-gpu`), `TXT_EGPU_SEVERAL_GPUS` (`several-gpus`), `TXT_EGPU_NOT_FOUND` (`gpu-not-found`), `TXT_EGPU_NO_PATH` (`no-gpu-path`) or `TXT_EGPU_NO_PORT` (`no-port-above-gpu`).

## The search

- It reads `vendor` and `class` of every entry in `/sys/bus/pci/devices` whose name is a full PCI address, as `--gpu` takes one, and counts vendor `0x10de` with class `0x0300xx` or `0x0302xx`.
- A GPU in a PCI domain above `ffff` has a longer address, so it isn't counted.
- A device whose vendor or class can't be read doesn't count, and a folder that can't be read to its end counts as no GPU.
- The GPUs found are sorted by address; `TXT_EGPU_SEVERAL_GPUS` lists the first 16, then `TXT_EGPU_MORE_GPUS`, and names `--gpu`.

## --gpu

- It skips the search, so it takes any device on the bus; its entry only has to lead to a device folder.
- An address that isn't on the bus gives `TXT_EGPU_NOT_FOUND`.

## The functions and the path

- The functions are those on the bus among the eight addresses with the GPU's domain, bus and device, the GPU's own included, in the order of their function number.
- The path comes from `realpath()` of the GPU's entry, read from its end while each part is a full PCI address.
- It must end with the GPU itself, since a device's folder is named by its address, and it needs the GPU and at least the port above it.
- It holds up to `PATH_MAX / 13` devices, as many as any resolved path can, so no path is ever cut.
