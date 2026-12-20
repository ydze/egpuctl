# egpuctl

A C23 root helper, `egpuctl`, and a C++23/Qt 6 tray, `egpuctl-tray`, that lock the eGPU's PCIe link speed before the NVIDIA driver loads.
Without the lock, the GPU's changes of link speed over USB4 reset the user's computer (`docs/hardware/link-fix.md`).

Before any work, read `docs/DESIGN.md` in full, the core of the brief: the rules for this machine; `docs/architecture.md`, the goals and the two programs; `docs/state.md`, what exists now; and `docs/workflow/`, how to work with the user.
`docs/index.md` maps the other files in `docs/` and says when to read each; read the ones the work
touches, `docs/plan.md` at the start of every step, and `docs/conventions.md` before writing code.
The docs define the behaviour, `egpuctl/src/texts.h` holds the messages, and the harness's expected
files (`tests/expected/`) pin both.

## Hard rules (details in docs/DESIGN.md, "Rules for working on this machine")

- This is the laptop with the eGPU. Never run `sudo`, `pkexec` or anything else as root. Give the
  user root commands to run and ask for the output.
- Never run egpuctl's `link`, `clock` or `system` (`--plan` included) against the real system.
  They run only in the test harness, against fakes, under `unshare --map-root-user`.
- Never write PCI registers or files under `/sys`, load kernel modules, or touch GRUB,
  `/etc/modprobe.d`, systemd units or udev rules.
- Never run `nvidia-smi`, `prime-run` or anything else that uses the NVIDIA GPU before the user has
  locked it.
- Install nothing, and push nothing, without asking.
- egpuctl-tray is locked: start none of its steps, and write none of its code, build files or
  tests, until the user gives the go-ahead.
