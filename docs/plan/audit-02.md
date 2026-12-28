# Audit batch 2: the brief's first half and the README

Terminology, as `docs/plan/audit.md` says; places for W1 to W15 went to `docs/plan/audit-01.md`.

- [x] `CLAUDE.md`, `README.md`
- [x] `.claude/`: `settings.json`, the 13 files of `rules/`, the four skills
- [x] `docs/`: `architecture.md`, `decisions.md`, `index.md`, `state.md`
- [x] `docs/plan/`: `audit.md`, `next.md`, `rollout.md`, `tray-steps.md`
- [x] `docs/requirements/`: its six files
- [x] `docs/hardware/`: its six files
- [x] `docs/interface/`: its six files

## Clashes

Each was seen in the texts; a macro is named without its `TXT_`.

| ID | The thing or the word | Its names or meanings, and where | Proposed |
| --- | --- | --- | --- |
| W16 | "Ready" | The tray's state before the lock, the box settled and the driver not loaded: `docs/tray/states.md`; what the lock prints once the link is locked and the driver loaded: `LOCK_READY` | The tray keeps it; the lock's closing text starts another way, such as "Locked." |
| W17 | The interface's version | "interface version": `HELP`, `HELP_VERSION`, README, `EGPUCTL_INTERFACE_VERSION`; "the interface's number": `docs/interface/version.md`, its title too, `docs/interface/json.md`, `docs/interface/lock-record.md`, `docs/commands/overview.md`, `docs/index.md` | "interface version", as egpuctl prints it |
| W18 | What `egpuctl help` shows | "the overview": `HELP_HELP`, README, `args.h`, `args.c`, `main.c`; "the general help": `.claude/rules/texts.md`, `docs/interface/json.md`, `docs/commands/overview.md`, `docs/helper/command-line.md`; both: `docs/testing/parts.md`, `check_cli.py` | "the overview", as the help itself says |
| W19 | The two files in `/run/egpuctl` | "the state files": `docs/architecture.md`, S8 in `docs/requirements/security.md`; "the lock record and the clock record", or "the two records": everywhere else; "the three records", the unlock's counted on its own: `docs/testing/unit.md` | "the records", two of them, as the unlock's is a lock record |
| W20 | The programs egpuctl runs | "outside programs": S4 and R1; "system programs": `docs/architecture.md`; "other programs": the comments of `texts.h`, `docs/helper/programs.md`; "tool", for update-grub: `GRUB_NO_TOOL`, `grub.h`, `docs/commands/prepare.md`, the result code `no-grub-tool`, which can't change | "other programs", each a "program" |
| W21 | Autonomous speed changes | "the hardware's own speed changes": README; "hardware autonomous speed changes": `docs/hardware/link-fix.md`, `lock.c`; "autonomous changes": `check_registers.py`; "autonomous speed changes": every printed text | "autonomous speed changes" |
| W22 | The box settled | "has finished connecting": README; "has settled": everywhere else | "has settled" |
| W23 | The computer | "laptop": README, in five places, "simulated laptop" among them; "the user's computer" or "the computer": everywhere else | "computer"; README changes only with the user's OK |
| W24 | "helper" | egpuctl, beside the tray: CLAUDE.md, `docs/architecture.md`, `docs/state.md`; nvidia-modprobe: `LOCK_LOADED_NO_BLOCK`; the modules another one needs: `docs/hardware/program-readings.md`; the tests' own programs: `docs/testing/fake-programs.md` | Only egpuctl; nvidia-modprobe is "NVIDIA's own program", and the others are "modules" and "programs" |
| W25 | "link" | The PCIe link; a symlink: "the GPU's driver link" in `docs/hardware/egpu-readings.md` and the comments of `texts.h`, "a link in its place" in `docs/interface/lock-record.md`, and most of `docs/helper/`, `docs/commands/` and `docs/testing/`, `check_unbound()` in `lock.c`, `runlock.c`, `record.c`, `blocks.c`, `host.c`, `files.h`, `files.c`, `sysfs.h` and its tests, and in `tests/fakesystem/` `fakesys.py`, `hardware.py`, `kmod.py`, `run.sh`, and `check_discover.py` and `check_fakesys.py`; "symbolic link": `sysfs.h`, `test_sysfs.c`, and `test_files.c` and `check_lock.py`, which say "link" too, as `seeds.py` and `check_status.py` do; both: `check_blocks.py`, whose `link()` makes one, while `link()` in `check_registers.py` is the PCIe link's words; S6 says "symlink" | "symlink" for a file |
| W26 | "locked" | The link or the clocks; the tray, whose work waits for the user's go-ahead: CLAUDE.md, `docs/plan/rollout.md`, `docs/plan/tray-steps.md`; the driver loaded, whatever the link: `LOCKED` in `check_fakesys.py` | "on hold" for the tray's work; `DRIVER_LOADED` for the last |
| W27 | Locking by hand after login | "manual mode": `docs/architecture.md`; "by hand": `docs/hardware/driver-block.md` and that same line | "by hand", as there is no other mode |
| W28 | A lock that no longer holds | "lost": `RECORD_GPU_CHANGED`, `LOCK_LOST_END`, the state `lost` in `docs/interface/status-json.md`; "gone": `docs/interface/lock-record.md` and `docs/commands/status.md`, which say "lost" too | "lost" |
| W29 | The highest speed of an end of the link | "top speed": `HELP_LINK`; "max": `LINK_NOW`, the names in `link.c` and `lock.c`; "full": a name in `lock.c`; "highest speed": the comments of `texts.h`, `docs/commands/lock.md`, `docs/testing/simulator.md`; "Max Link Speed": `UNLOCK_NO_MAX`, the register's own name | "highest speed" in sentences, "max" in `LINK_NOW`, the register's name for the register |
| W30 | "plan" | What `--plan` shows; the work's plan: `docs/plan/`, `.claude/skills/step/SKILL.md` | Leave: a command or a folder stands next to it |
| W31 | "step" | A step of the work; one of the lock's five; a title egpuctl prints: `docs/interface/json.md` | Leave: the sentence tells which |
