# egpuctl

A C23 root helper (`egpuctl`) and a C++23/Qt 6 tray (`egpuctl-tray`) that lock the eGPU's PCIe link
speed before the NVIDIA driver loads. They replace the bash script egpu-linklock v4.

Before any work, read `docs/DESIGN.md` in full. It is the complete brief: background, requirements,
interfaces, build setup, tests and the step-by-step plan. v4 in `reference/` is the source of truth for
behaviour and messages.

## Hard rules (details in docs/DESIGN.md, "Rules for working on this machine")

- This is the laptop with the eGPU. Never run `sudo`, `pkexec` or anything else as root. Give the user
  root commands to run and ask for the output.
- Never run egpuctl's `run`, `prepare` or `undo`, or v4, against the real system. They run only in
  the test harness, against fakes, under `unshare --map-root-user`.
- Never write PCI registers or files under `/sys`, load kernel modules, or touch GRUB, `/etc/modprobe.d`,
  systemd units or udev rules.
- Never run `nvidia-smi`, `prime-run` or anything else that uses the NVIDIA GPU before the user has
  locked it.
- Install nothing, and push nothing, without asking.

## Working with the user

- The user comes from C# and reviews the code; you write it. Explain briefly what each step changed
  and how you checked it.
- One development step at a time ("Development plan" in docs/DESIGN.md). Commit and tag each step
  (`step-NN`) once the user agrees.
