# On the user's computer

The checks on the user's computer, after every check in the build folder; the user runs each command.

## In this order

1. `./tools/package.sh` builds the package and checks it; its `check()` runs the tests again with makepkg's flags.
2. The user installs that file with the `sudo pacman -U …` it gives, then `pacman -Qi egpuctl`, `pacman -Qkk egpuctl` and `ls -l /usr/bin/egpuctl` show what pacman installed.
3. `sudo egpuctl status`, read-only: every fact it shows checked against the user's computer.
4. After the box has settled, the user runs `sudo egpuctl link --plan lock 4` and pastes the output; every planned write is checked against the lock's steps (`docs/commands/lock-plan.md`).
5. First real run, at a quiet moment: a fresh Timeshift snapshot, nothing unsaved, from a terminal; then `status` and a short game.
6. A week of normal use with cold boots, locking from the terminal first, then from the tray.
7. One replug with the driver not loaded: the tray must wait for the box to settle, and the GPU's sysfs inode number must change; never a replug while the driver is loaded.

Items 1 to 5, and item 6 from the terminal, are done (`docs/plan/rollout.md`); the rest waits for the tray.

## The tray

Its icon and notifications are checked on the user's desktop; the rest of it, its state logic included, is tested without one (`docs/testing/unit.md`).

## Done when

- [x] The harness passes in every scenario, against its expected files
- [ ] All tests pass under the sanitizers; the analyzers and clazy report nothing
- [x] Fuzzing finds no crash
- [x] The plan on the user's computer shows exactly the lock's writes (Nov 23 with the dev build, Nov 27 with the package)
- [x] The first real run locks at Gen 4, loads the driver, and a game runs (Nov 27)
- [ ] Five cold boots, each locked from the tray without a problem
- [ ] The replug test passes
- [ ] The tray starts at login and survives a Plasma restart
