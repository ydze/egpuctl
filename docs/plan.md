# Development plan

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

The helper came first, in 16 small steps, and step 17, which the update of Nov 28 called for; then the refactoring the user asked for on Dec 2, steps 18 to 20, the documentation of the sources they asked for on Dec 6, steps 21 to 25, and the old script's removal from the repository, which they asked for on Dec 8, steps 26 to 31. The tray's steps are locked until the user gives the go-ahead. Each step ends with something that builds and runs; one commit per step, tagged `step-NN`. What a step did, decided and tested is in its commit message (`git show step-NN`); how its parts work is in the other files, as they read now.

**Foundations: nothing touches the system**

- [x] **1. Project setup:** CMake, presets, warnings and hardening, `texts.h`, `help` and `version`, git. `step-01`, Nov 21.
- [x] **2. Command skeleton:** the command table, the argument grammar (S3), the help texts, exit codes. `step-02`, Nov 21.
- [x] **3. Messages and errors:** the log, step, warn and fail output, the journal through `syslog()`, JSON lines, result codes. `step-03`, Nov 21.
- [x] **4. Tests:** CTest, unit tests for the grammar and the messages, the sanitize and analyze presets, the workflow presets. `step-04`, Nov 22.

**Reading the system: read-only, safe on the user's machine**

- [x] **5. Reading sysfs:** small files read safely, numbers parsed, the fake system mounted over the real paths, no test hooks (S5). `step-05`, Nov 22.
- [x] **6. Finding the eGPU:** the GPU, its functions, and the PCI path up to the root port. `step-06`, Nov 22.
- [x] **7. PCI registers through libpci:** capabilities, reading and decoding registers, named constants (C4). `step-07`, Nov 22.
- [x] **8. Running other programs:** absolute paths, a clean environment, time limits, abandoning a stuck program (R1). `step-08`, Nov 22.
- [x] **9. `status`:** the first complete command, and the lock record's format. `step-09`, Nov 22; the user ran it on the laptop the same day.

**Changing the system: carefully**

- [x] **10. `prepare` and `undo`** (now `system --prepare` and `--restore`): files written whole, backups, the GRUB line. `step-10`, Nov 22.
- [x] **11. `run`, planning:** every check and the dry run (H6). `step-11`, Nov 22; on the laptop on Nov 23 the dry run planned exactly the lock's writes.
- [x] **12. `run`, the lock:** keep awake, ASPM and L1 substates off, lock, retrain and verify, H1, held signals (R3), journal syncs (R4). `step-12`, Nov 23.
- [x] **13. `run`, the driver:** module loading, the checks after it, clocks, the lock record, the run lock (H7). `step-13`, Nov 24.
- [x] **14. Harness:** egpuctl's runs on fake systems, judged by their timelines, with a simulator in the hardware's place. `step-14`, Nov 25.
- [x] **15. Hardening pass:** fuzz targets in `tests/fuzz`, `clearenv()` first in `main()` (S2), the analyzers' last look, release-build checks (S5, S7). `step-15`, Nov 26.
- [x] **16. Package:** the PKGBUILD, `tools/package.sh` and `check_package.py`. `step-16`, Nov 27; the user installed it and made the first real run the same day.

**After the update of Nov 28**

- [x] **17. The block's check and the softdep file:** the driver 620 had loaded at boot past the block, which `status` said was in place. `step-17`, Nov 29; also every test's scratch folder in /tmp.

**The refactoring, from Dec 2**

After days of use without a problem, the user asked for a new command line (under "The command line"), in three steps.

- [x] **18. The new command line**, with the behaviour as it was: `link --lock GEN`, `system` with its four actions, `COMMAND help`. `step-18`, Dec 3.
- [x] **19. `clock --lock CLOCKS` and `clock --unlock`**, from the driver's own list of clocks. `step-19`, Dec 4; the user ran it on the laptop the same day.
- [x] **20. `link --unlock`**, and `clock` holding Ctrl+C. `step-20`, Dec 5; the user ran its plan on the laptop the same day.

**The documentation, from Dec 6**

While the installed package goes through its days of testing, the user asked for every source to be documented with Doxygen comments and its wrapped lines joined, to the rules in conventions.md, in five steps: the tests, planned as one, became three on Dec 7.

- [x] **21. The helper's sources:** a file block and a comment for every function, type, constant, field and enumerator in `egpuctl/src`, every wrapped line of code joined, the history notes gone; `tools/check_docs.py` checks the rules as part of `./tools/check.sh`. The binary is unchanged but for `grub_is_cmdline()`, now private. `step-21`, Dec 6.
- [x] **22. The tools** in `tools/`, and `packaging/PKGBUILD`, to the same rules: what they mean for Python and bash is settled in conventions.md, and `tools/check_docs.py` checks them too. `step-22`, Dec 6.
- [x] **23. The C tests** in `tests/unit` and `tests/fuzz`, with the fuzz targets' `seeds.py` and `fake_device.py`, to the same rules, and `./tools/check.sh` checks them too. A test's case written as one macro call keeps its fields on its line (conventions.md, For the tests). `pcie_link_line()` and `pcie_lnkctl2_line()`, which only the tests called, are gone. `step-23`, Dec 7.
- [x] **24. The fake system** in `tests/fakesystem`, and `tests/testlib.py`, to the same rules, and `./tools/check.sh` checks them too. A Python text of several lines is laid out as a C text is (conventions.md, Python). `step-24`, Dec 7.
- [x] **25. The Python tests**, `tests/check_*.py`, to the same rules, and `./tools/check.sh` checks them too. A table that goes to a call is a variable first, as a text is (conventions.md, Python). `step-25`, Dec 8.

**v4 out of the repository, from Dec 8**

The user asked for v4 to go from the repository, with every mention of it in the code, the comments, the docs and CLAUDE.md, so that egpuctl is the base and its terminal texts and prepare's files can change. It stays in git history. Six steps:

- [x] **26. The tests without v4:** the `run` and `blocks` tests hold what they took from v4 as constants, with sed and awk of their own; the harness runs egpuctl alone and compares each run with its expected file in `tests/expected/`, which `--update` writes anew where only texts changed; `v4tools.py` is gone. `step-26`, Dec 9.
- [x] **27. The docs and CLAUDE.md without v4:** `reference/` deleted, parity.md folded into commands.md and helper.md; README.md and CHANGELOG.md with the user's OK. `step-27`, Dec 9.
- [x] **28. The helper's sources:** comments and names with the real reasons in place of v4, the texts that name v4, and restore without the old boot service's cleanup and its note about /usr/local/sbin. `step-28`, Dec 10.
- [x] **29. The tests and tools** the same way; then `tools/check_docs.py` refuses "v4" anywhere, and "egpu-linklock" in a comment but as the block file's name. `step-29`, Dec 10.
- [x] **30. The terminal texts:** the tests' expected texts gathered in `tests/texts.py`, each built from its text there and the values; then the user's rules for how every text looks (conventions.md, Texts): a bullet, `• `, in place of `== `, each line at column 1 or indented by two per level, and a help option's description on the line below it; and restore says when the softdep file isn't there, as it does of the block file. `step-30`, Dec 11.
- [x] **31. Prepare's files:** the block file renamed `egpuctl-block.conf`, both files with texts that name today's commands, the GRUB file's backup `grub.egpuctl-backup`; prepare compares each file byte for byte and says when it replaces one. No migration code: on the laptop the user runs the new `system --prepare`, then removes `/etc/modprobe.d/egpu-linklock.conf` by hand, so a block is in place throughout. `step-31`, Dec 12; on the laptop on Dec 19 the user ran its prepare and removed the old file, and the block works.

**The tray** is locked: the helper passed the week of cold boots on Dec 11, but no tray step starts until the user gives the go-ahead. Then it gets its own list; a draft order, to agree with the user then:

1. CMake for C++23, Qt 6, KF6 and libudev; the state logic as a plain class, with replay tests.
2. Watching: the udev monitor, the sysfs reads at start, the state file, the settle timer.
3. The tray icon and menu for every state; the texts file.
4. Start, Lock clocks and Unlock clocks: the pkexec runner, JSON line parsing, exit codes 126 and 127, `busy`, the interface check.
5. The nvidia-smi monitor and Not responding.
6. The details window, Full status, Settings and Start at login.
7. Notifications, the package files, and the checks for login and a Plasma restart.

## Rollout and rollback

egpuctl passes four gates on its way to daily use. A stage starts only when the gate before it is passed. A failed gate means a fix and a repeat of that stage.

1. **Build:** the C23 helper, tests, harness and analyzers, all against fakes. Gate: the harness passes and every check is clean.
2. **The user's machine:** `status`, the dry run, the first real run. Gate: the dry run plans exactly the lock's writes, and the first run locks at Gen 4. Passed Nov 27, with the package.
3. **Daily use:** locking from the terminal through cold boots. Gate: a week of cold boots without a problem. Passed Dec 11, in the user's judgement: from Nov 27 on, egpuctl works as intended.
4. **Tray:** build it, test it on Plasma, lock from the tray. Gate: every Done-when box ticked. Locked until the user gives the go-ahead.

**When something goes wrong**

- After a reset during testing, `sudo journalctl -b -1 -t egpuctl` shows how far the run got. The Timeshift snapshot from the first real run covers anything else.
- To remove the program: `sudo pacman -R egpuctl`. Its blocks and the GRUB parameters stay, and keep the driver from loading; `sudo egpuctl system --restore` before it removes them too, and the resets come back.
