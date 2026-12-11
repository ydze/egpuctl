# egpuctl

A C23 root helper (`egpuctl`) and a C++23/Qt 6 tray (`egpuctl-tray`) that lock the eGPU's PCIe link
speed before the NVIDIA driver loads.

Before any work, read `docs/DESIGN.md` in full. It is the core of the brief: how to work, the rules,
the state of the work, the background, and a map of the other design files in `docs/` (plan, build,
conventions, helper, commands, interface, requirements, testing, laptop, decisions, tray).
Then read the ones the work touches, as its map says; `docs/plan.md` at the start of every step,
and `docs/conventions.md` before writing code. The docs and the harness's expected files
(`tests/expected/`) define the behaviour and the messages.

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

## Working with the user

- The user comes from C# and reviews the code; you write it. Explain briefly what each step changed
  and how you checked it.
- One development step at a time ("Development plan" in docs/plan.md). Commit and tag each step
  (`step-NN`) once the user agrees.
