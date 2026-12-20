# Development plan

## Rollout and rollback

egpuctl passes four gates on its way to daily use. A stage starts only when the gate before it is passed. A failed gate means a fix and a repeat of that stage.

1. **Build:** the C23 helper, tests, harness and analyzers, all against fakes. Gate: the harness passes and every check is clean.
2. **The user's machine:** `status`, the dry run, the first real run. Gate: the dry run plans exactly the lock's writes, and the first run locks at Gen 4. Passed Nov 27, with the package.
3. **Daily use:** locking from the terminal through cold boots. Gate: a week of cold boots without a problem. Passed Dec 11, in the user's judgement: from Nov 27 on, egpuctl works as intended.
4. **Tray:** build it, test it on Plasma, lock from the tray. Gate: every Done-when box ticked. Locked until the user gives the go-ahead.

**When something goes wrong**

- After a reset during testing, `sudo journalctl -b -1 -t egpuctl` shows how far the run got. The Timeshift snapshot from the first real run covers anything else.
- To remove the program: `sudo pacman -R egpuctl`. Its blocks and the GRUB parameters stay, and keep the driver from loading; `sudo egpuctl system --restore` before it removes them too, and the resets come back.
