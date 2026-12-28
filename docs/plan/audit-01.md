# Audit batch 1: the printed texts

Terminology, as `docs/plan/audit.md` says; a later batch adds its places to a clash here.

- [x] `egpuctl/src/texts.h`
- [x] `tests/texts.py`

## Clashes

Each was seen in the texts, which are the same in both files; a macro is named without its `TXT_`, and a comment is one in `texts.h`, or in `texts.py` where it says so.

| ID | The thing | Its names, and where | Proposed |
| --- | --- | --- | --- |
| W1 | What prepare stops | "autoload": `HELP_STATUS`, `STATUS_STEP_BLOCKS`, `LOCK_NOT_BLOCKED`, and "driver-autoload" with a hyphen in `RESTORE_STEP_BLOCKS`, `docs/commands/status.md`, `docs/build/sources.md`; "automatic loading": `HELP`, `HELP_SYSTEM`, `PREPARE_STEP`, `LOCK_LOADED_NO_BLOCK` | "automatic loading", which needs no explaining |
| W2 | The parameters prepare adds | "kernel parameters": `HELP_SYSTEM`, the comments; "boot parameters": `PREPARE_PARAMS_IN_PLACE`, `RESTORE_PARAMS_ABSENT`, `LOCK_LOADED_NO_BLACKLIST`; "GRUB parameters": `docs/plan/rollout.md`, `docs/build/installed.md` | "kernel parameters", the kernel's own name |
| W3 | The link between the GPU and the port above it | "GPU link": `HELP_LINK`, `LINK_NOW`, `LOCK_STEP_LOCK`, `UNLOCK_STEP`, `docs/commands/lock.md`; "eGPU link": `STATUS_STEP_LINK`, `LOCK_READY`, `docs/commands/status.md`; "the eGPU's PCIe link": `HELP_LINK`, CLAUDE.md | "GPU link"; "eGPU links" (`HELP_LINK`, `LOCK_STEP_ASPM`) is every link on the path, so one word more tells them apart |
| W4 | The devices from the GPU up to the root port | "eGPU path": `HELP_LINK`, `LOCK_STEP_AWAKE`; "path from the GPU to the computer": `HELP_STATUS`, `EGPU_PATH`; "the eGPU's PCIe path": README; "the PCI path": `docs/helper/egpu.md`, `docs/build/sources.md`, `docs/tray/menu.md` | "eGPU path", with the long form only where it is explained |
| W5 | "target" | The speed Link Control 2 asks for: `PCIE_LNKCTL2`, `HELP_STATUS`, `UNLOCK_NO_MAX`, `docs/hardware/egpu-readings.md`; the GPU and port that the lock works on: the comments on H1, H1 itself in `docs/requirements/hardware.md`, `docs/commands/lock-recheck.md` and the docs of the lock and the unlock | "target speed" for the first, in full; another name for the second |
| W6 | The GPU's own clock | "GPU clock": `HELP`, README; "graphics clock": every other text, and README below its commands | "graphics clock", nvidia-smi's name |
| W7 | "set up" | What the lock does: `LOCK_DONE`, `LOCK_LOADED`; what prepare does: `HELP_SYSTEM`; the computer without the blocks: `RESTORE_DONE` | The lock's texts say "lock" |
| W8 | "restore" | The command `system --restore`; writing the lock again after the driver changed it: `LOCK_LNKCTL2_CHANGED`, `LOCK_WOULD_CHECK_DRIVER`, `docs/commands/lock.md`, `restore_lock()` | "put back" for the second, as the unlock's texts say |
| W9 | "block" | All that prepare sets up: `HELP`, `HELP_SYSTEM`; the block file alone: `HOST_BLOCK_WORKS`, `LOCK_LOADED_SKIPPED`; "both blocks", the boot blacklist and the block file: `LOCK_LOADED_SKIPPED`; the softdep file, a block of its own: `PREPARE_SOFTDEP`, `docs/architecture.md`, `docs/commands/system.md`; two blocks, the softdep file none of them: README, `docs/hardware/driver-block.md`, whose title has only one | Two blocks, "the boot blacklist" and "the block for apps"; `PREPARE_SOFTDEP` gets a name without "block" |
| W10 | The driver's defaults | "driver defaults": `HELP`, `HELP_LINK`, `LOCK_DEFAULT_CLOCKS`, `LOCK_WOULD_KEEP_CLOCKS`; "the driver's defaults": `HELP_CLOCK`, the clock texts | "the driver's defaults" |
| W11 | Making the GRUB menu anew | "rebuild": `HELP_SYSTEM`, the comments of `texts.py`, `.claude/skills/computer/SKILL.md`, `docs/commands/`; "update the GRUB menu": `GRUB_UPDATING`, `GRUB_WOULD_UPDATE`; "updating GRUB": `GRUB_UPDATE_FAILED` | "rebuild the GRUB menu", as the help and the brief say |
| W12 | The clocks nvidia-smi lists | "list of supported clocks": `HELP_CLOCK`, `CLOCK_LIST_EMPTY`; "list of the clocks the driver supports": `CLOCK_LIST_CUT`, `CLOCK_LIST_BAD_LINE`; "list of clocks": `docs/requirements/inputs.md`, `docs/helper/programs.md`, `docs/build/`, `docs/testing/` | "the driver's list of supported clocks" |
| W13 | A speed's form | "16 GT/s" and "Gen 4": `HELP_LINK`, `docs/hardware/link-fix.md`, `docs/architecture.md`, `docs/plan/rollout.md`, `docs/interface/status-json.md`, `docs/commands/lock-plan.md`, `docs/testing/computer.md`; "16GT/s" and "Gen4": `PCIE_SPEED_GEN4` and the others, `docs/hardware/egpu-readings.md` | "16GT/s" and "Gen4", as egpuctl prints them for every register |
| W14 | "the lock" | A run of `link --lock`: `HELP_STATUS`; what it leaves in the registers: `RECORD_APPLIES`, `LOCK_LNKCTL2_CHANGED`; step 3 alone: `docs/commands/lock-link.md`; the run lock: the comment on `RUNLOCK_FAILED`, `docs/helper/runlock.md`, `docs/testing/lock-cases.md`; "the clock lock": `docs/hardware/program-readings.md` | Leave the link's, as the sentence tells which; the run lock is "the run lock" in full |
| W15 | "reset" | The whole computer resetting: every text that prints the word; a clock put back at the driver's defaults: the names `CLOCK_MEMORY_RESET`, `CLOCK_GRAPHICS_RESET`, `CLOCK_RESET_FAILED` and the like, and their comments in `texts.py`, `docs/commands/clock.md`, `docs/testing/clock.md`; the GPU's own reset: `docs/interface/lock-record.md` | "back at the defaults" for the clocks, in names too, as what is printed says already |
