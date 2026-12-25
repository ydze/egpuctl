# The lock's plan

`link --plan lock GEN` (`docs/commands/plans.md`) does the lock's start, checks and Before (`docs/commands/lock.md`), then goes through its five steps and shows each write instead of making it (H6).

## A write

- `TXT_LOCK_WOULD_WRITE`: the device; the write in setpci's notation, REG=VALUE:MASK, or `power/control=on`; then what is there now and what the write would leave there, with `TXT_LOCK_NO_CHANGE` when they are the same.
- Each write starts by reading its register, as setpci's masked writes do.
- The plan is in sequence: where the run writes a register twice, the second write starts from what the first would leave. That happens on the port, whose Link Control step 2 changes before the retrain, and on the GPU, whose power/control step 1 writes twice; so the plan keeps what it would write to those two devices, and to no other.
- A program steps 4 and 5 would start: `TXT_PROGRAM_WOULD_RUN`, from the same arguments the run will pass.
- What the run checks after a step's writes, which a plan can't: one "Would then" line, `TXT_LOCK_WOULD_CHECK_LOCK` in step 3 and `TXT_LOCK_WOULD_CHECK_DRIVER` in step 4.

## The five steps

1. power/control of every device on the path, then of every function of the GPU, where egpuctl may write it. The GPU is in both lists, so it comes twice. The run then checks each device's power_state, which depends on these writes; the plan can't.
2. Every real link: ASPM Control off (`CAP_EXP+10.w=0000:0003`) on every function of the device below, then on the port; then the enable bits of L1 PM Substates Control 1 (`ECAP_L1PM+08.l=00000000:0000000f`) on those that have the capability, in the same order.
3. Link Control 2 (`CAP_EXP+30.w=0024:002f` for Gen 4) on the port, then on the GPU; then Retrain Link on the port (`CAP_EXP+10.w=0020:0020`).
4. modprobe for each module, in step 4's order, then `udevadm settle --timeout=30` where udevadm is installed.
5. `nvidia-smi -pm 1`, then `TXT_LOCK_WOULD_KEEP_CLOCKS`; without nvidia-smi, the warning `TXT_LOCK_SMI_MISSING`.

Last, `TXT_LOCK_WOULD_RECORD`.

## A register it can't read

It isn't written, with the run's warning, and the plan goes on or stops where the run would (`docs/commands/lock-link.md`).

## What it runs

No program but udevadm settle, the block's check's `modprobe --show-depends`, which loads nothing, and the journal's sync after a failure; it changes no file.
The `lock` test checks every file of the fake system after each run.
