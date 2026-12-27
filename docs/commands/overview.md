# The commands

What each of egpuctl's commands does, in a line, and the file that describes it; how egpuctl reads them is in `docs/helper/command-line.md`.
A plan, `--plan`, changes nothing (`docs/commands/plans.md`).

| Command | What it does | File |
| --- | --- | --- |
| `link --lock GEN` | Locks the GPU's link at GEN, 1 to 4, then loads the driver | `docs/commands/lock.md` |
| `link --plan lock GEN` | Every check of `--lock`, then each write and program it would make (H6) | `docs/commands/lock-plan.md` |
| `link --unlock` | Puts Link Control 2 of the port and the GPU back at the PCIe defaults, while no driver is at work on the GPU | `docs/commands/unlock.md` |
| `link --plan unlock` | Every check of `--unlock`, then the two writes it would make | `docs/commands/unlock.md` |
| `clock --lock CLOCKS` | Locks the GPU's memory and graphics clocks at the lowest the driver lists, `low`, or puts them back at the driver's defaults, `none` | `docs/commands/clock.md` |
| `clock --unlock` | Puts both clocks back at the driver's defaults | `docs/commands/clock.md` |
| `clock --plan lock CLOCKS`, `clock --plan unlock` | Every check of `clock`, the driver's list for `low`, then the nvidia-smi calls it would make | `docs/commands/clock.md` |
| `status` | The lock and clock records, conflicting software, the driver blocks and whether modprobe gets past them, the driver, the eGPU's path and the state of its link, nvidia-smi's numbers | `docs/commands/status.md` |
| `system --prepare` | Adds the block file, the softdep file and the kernel parameters, and rebuilds the GRUB menu where needed | `docs/commands/prepare.md` |
| `system --restore` | Removes them and rebuilds the GRUB menu; pacman removes egpuctl itself | `docs/commands/restore.md` |
| `system --plan prepare`, `system --plan restore` | What `--prepare` or `--restore` would change | `docs/commands/prepare.md`, `docs/commands/restore.md` |
| `help`, `COMMAND help` | The general help, or one command's | `docs/helper/command-line.md` |
| `version` | The program's version and the interface's number | `docs/interface/version.md` |
