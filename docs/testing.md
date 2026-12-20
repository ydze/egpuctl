# Testing and verification

Most of the tray, its state logic included, can be tested without a desktop. The tray icon and notifications are checked on the user's desktop.

**On the user's machine, in this order (the user runs each command)**

1. `./tools/package.sh` builds the package and checks it; its `check()` runs the tests again with makepkg's flags (Claude Code may run it, as it installs nothing). The user installs that file with the `sudo pacman -U …` it gives, then `pacman -Qi egpuctl`, `pacman -Qkk egpuctl` and `ls -l /usr/bin/egpuctl` show what pacman installed.
2. `sudo egpuctl status`, read-only: every fact it shows checked against the laptop.
3. After the box has settled, the user runs `sudo egpuctl link --plan lock 4` and pastes the output. Check every planned write against the lock's steps (`docs/commands/lock-plan.md`).
4. First real run, at a quiet moment: a fresh Timeshift snapshot, nothing unsaved, from a terminal. Then `status` and a short game.
5. A week of normal use with cold boots, locking from the terminal first, then from the tray.
6. One replug with the driver not loaded: the tray must wait for the box to settle, and the GPU's sysfs inode number must change.

Items 1 to 4 were done with the package on Nov 27, the first real run followed by an evening of games (under "The user's laptop"). Item 5's week of cold boots, locking from the terminal, passed on Dec 11 (rollout's stage 3); locking from the tray waits for the tray. Never replug while the driver is loaded.

**Done when**

- [x] The harness passes in every scenario (step 14), against its expected files since step 26
- [ ] All tests pass under the sanitizers; the analyzers and clazy report nothing
- [x] Fuzzing finds no crash (step 15)
- [x] The dry run on the user's machine plans exactly the lock's writes (Nov 23 with the dev build, Nov 27 with the package)
- [x] The first real run locks at Gen 4, loads the driver, and a game runs (Nov 27)
- [ ] Five cold boots, each locked from the tray without a problem
- [ ] The replug test passes
- [ ] The tray starts at login and survives a Plasma restart
