---
name: computer
description: Runs what the user does with egpuctl on their own computer, one command at a time, from a new package to a real lock, and what comes first after a reset or a hang. Use it when the user is to install a build or run status, a plan or a real run, when they paste such a command's output, and at once when they say that the computer reset, hung or won't boot.
---

# On the user's computer

The user runs every command here; Claude Code gives it, and reads its output before it gives the next.
With each command goes what `.claude/rules/user.md` asks for under Changes to the system, and one that only reads is called read-only.

## After a reset or a hang

This comes before anything else, the step in progress included.

1. Stop: no retry, and no command that wakes the GPU; the hard rules in CLAUDE.md hold until the cause is understood.
2. The journal, read-only: `sudo journalctl -b -1 -t egpuctl`, the boot before this one; where the user has booted more than once since, `journalctl --list-boots` gives the number to put in place of `-1`.
3. How far it got: the last lines against the lock's steps (`docs/commands/lock-link.md`, `docs/commands/lock-driver.md`) and `tests/expected/lock-reference.on-the-terminal.txt`, a whole run in order. The journal is synced right before the retrain and right before loading the driver, so a log that ends in step 3 points at the retrain, one that ends in step 4 at the driver's load, and a whole one at what came after the lock.
4. The kernel's side, read-only: `sudo journalctl -b -1 -k`, its last lines, for the link, the driver or USB4.
5. The cause: said to be understood only when it explains every line; until then it is a guess, and called one.
6. The fix: a step of its own, with the failure as a scenario of the harness where the simulator can play it (`docs/testing/simulator.md`), then a new build, below.
7. Going back, or a computer that doesn't boot: `docs/plan/rollout.md`.

## A new build

1. Whether it is needed: only where the program, the README or the PKGBUILD changed; a step of docs, tests or names needs none, and its commit says so.
2. The way back first: `tools/package.sh` empties `build/package`, and pacman keeps no copy of a package installed from a file. So where the installed version's file (`pacman -Q egpuctl`) is still there, Claude Code copies it to `build/installed/` before the build; where it is gone, say so, and name the commit it can be built from again, the hash after the `g` in its version.
3. The build: Claude Code runs `./tools/package.sh`, after the commit, as the package holds only what is committed.
4. The install and its checks: items 2 and 3 of `docs/testing/computer.md`, the install with the exact command package.sh ends with; the way back is `sudo pacman -U` with the file in `build/installed/`.
5. Where the step changed prepare or its files: `sudo egpuctl system --plan prepare`, then `sudo egpuctl system --prepare`, which writes in `/etc` and rebuilds the GRUB menu; what it makes and how to remove it again is in `docs/build/installed.md`.

## A plan, then a real run

Only where the step changed the lock, the unlock, `clock` or what they use, and only the command it changed.

1. The state it needs: for the lock, a fresh boot, the box settled and the driver not loaded, which `sudo egpuctl status`, read-only, shows.
2. The plan, which changes nothing: for the lock, `sudo egpuctl link --plan lock 4`. Each write is compared with `tests/expected/lock-reference.plan-lock.txt` and `docs/hardware/egpu-readings.md`; one that neither explains stops it here.
3. The real run: offered only once every line of the plan is explained; the first after a change to the lock is made as item 5 of `docs/testing/computer.md` says.
4. After it: `sudo egpuctl status`, then what the user does with the GPU, in their own time.

## Afterwards

- What the user ran and what it showed: where `.claude/rules/docs.md` puts it.
- The installed version, and any version the update changed: `docs/hardware/computer.md`.
- A gate: never marked, or offered, by Claude Code (`.claude/rules/user.md`).
