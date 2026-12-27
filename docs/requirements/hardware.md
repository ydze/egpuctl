# Hardware safety requirements (H)

H1 to H7: how egpuctl touches the PCIe registers and the driver without resetting the user's computer, and what checks each.

| ID | Requirement | Checked by |
| --- | --- | --- |
| H1 | Before writing, it re-checks the target: the GPU's vendor ID, and that the port is the GPU's parent and a switch downstream port | Tests |
| H2 | Every register write changes only the bits in its mask, at the register's width: 16-bit Link Control and Link Control 2, 32-bit L1 PM Substates Control 1 | Harness |
| H3 | A register read of all ones means the device is gone: it stops writing and reports it | Tests |
| H4 | The steps keep their order, and every wait is as long as the lock needs: 0.1 s and 0.3 s around the training wait after the retrain, the training polled every 0.1 s for up to 4 s, 2 s once udev has settled | Harness, review |
| H5 | The driver loads only after the lock is verified; any earlier failure loads nothing | Tests |
| H6 | `link --plan lock GEN` reads what `link --lock` reads, changes nothing, and prints each planned write with device, register, old value and new value; `link --plan unlock` the same for `link --unlock`'s two writes; `clock --plan` reads what `clock` reads, changes nothing, and prints each nvidia-smi call it would make | Tests |
| H7 | One run at a time, through an exclusive lock in /run/egpuctl; a second run gets `busy` | Tests |

## How they are met

- H1: the lock also compares the GPU's sysfs inode, at each point it checks again (`docs/commands/lock-recheck.md`), and so does the unlock (`docs/commands/unlock.md`).
- H3 goes further than setpci: a register that can't be read isn't written, where setpci writes back whatever it read, all ones too, with the change made; and egpuctl reports a write the kernel refuses, which setpci doesn't do (`docs/helper/pcie.md`).
- H7: which commands take the run lock, and why the others don't, is in `docs/helper/runlock.md`.
- H2 and H4: the harness checks them against its expected files, where every message, program and write comes in the expected order (`docs/testing/harness.md`), each write as its register in setpci's notation (`docs/testing/simulator.md`), and times H4's waits in checks of their own.
