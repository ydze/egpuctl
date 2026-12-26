# The helper's sources

The files in `egpuctl/src/`, a C file and its header for each part, and what each holds.

| File | What it holds |
| --- | --- |
| `egpuctl/src/main.c` | Checks the arguments, then runs one command |
| `egpuctl/src/args.c`, `args.h` | The command table and the argument grammar (S3) |
| `egpuctl/src/output.c`, `output.h` | The messages, the journal, the JSON lines, the result codes |
| `egpuctl/src/json.c`, `json.h` | JSON: a line built in a fixed buffer, and a flat object read back, for the two records |
| `egpuctl/src/kmsg.c`, `kmsg.h` | The kernel log, /dev/kmsg as dmesg reads it: when the driver loaded |
| `egpuctl/src/sysfs.c`, `sysfs.h` | Small files from /sys and /proc, read safely; power/control written |
| `egpuctl/src/egpu.c`, `egpu.h` | Finding the eGPU: the GPU, its functions and its PCI path |
| `egpuctl/src/pcie.c`, `pcie.h` | PCI registers read and written through libpci, and the words for them |
| `egpuctl/src/pcie_regs.h` | The register offsets and field masks, by their PCIe names (C4) |
| `egpuctl/src/program.c`, `program.h` | Other programs: absolute paths, a fixed environment, time limits |
| `egpuctl/src/host.c`, `host.h` | The checks of the host: preflight, the driver autoload blocks, the driver, supergfxd |
| `egpuctl/src/files.c`, `files.h` | Files in /etc and /boot: read whole, searched, written whole (S6) |
| `egpuctl/src/grub.c`, `grub.h` | The kernel parameters in /etc/default/grub, and the GRUB menu |
| `egpuctl/src/blocks.c`, `blocks.h` | `system --prepare` and `--restore`: the driver autoload blocks |
| `egpuctl/src/link.c`, `link.h` | The eGPU's link, read, shown and checked: `link_show()`, `link_alive()` |
| `egpuctl/src/record.c`, `record.h` | The lock record, /run/egpuctl/state.json, and the clock record, /run/egpuctl/clocks.json: read, and written |
| `egpuctl/src/runlock.c`, `runlock.h` | The run lock (H7), /run/egpuctl/lock |
| `egpuctl/src/nvidia.c`, `nvidia.h` | What nvidia-smi prints: status's query, and the driver's list of clocks |
| `egpuctl/src/status.c`, `status.h` | The `status` command |
| `egpuctl/src/lock.c`, `lock.h` | `link --lock`: its checks, its five steps, the lock record of how it ended, and the plan of each write; `link --unlock` and its plan |
| `egpuctl/src/clock.c`, `clock.h` | `clock --lock` and `clock --unlock`: the clocks through nvidia-smi, from the driver's list, and the clock record |
| `egpuctl/src/signals.c`, `signals.h` | Ctrl+C and the termination signals held (R3), for the lock, clock and the unlock |
| `egpuctl/src/exit_codes.h` | The exit codes |
| `egpuctl/src/texts.h` | Every text egpuctl shows |
