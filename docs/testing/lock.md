# The lock test

`tests/check_lock.py`, CTest's `lock`: `egpuctl link --lock` on fake systems, with `--plan`, without it or both, most cases on the terminal and with `--json`, each run on a fresh system.
247 checks, about 25 s, its runs side by side (`docs/testing/parallel.md`), as most of their time is waits: 8.4 s for the link that keeps training, 2 s in each run that loads the driver, once udev has settled, and some for the fake modprobe's Python to start.
Its cases that lock are in `docs/testing/lock-cases.md`.

## What it compares

- Byte for byte: stdout, stderr, journal, programs called and every file of the fake system afterwards, the run lock's and the lock record's included; the record's time and uptime must lie within the run.
- Its messages and step titles come from texts.py; its writes in setpci's notation, its waits, and the programs it calls with their arguments are constants of the test.
- Each case's output, the programs it calls and the files it changes are worked out from the fake registers by the lock's rules, written again in Python (`model_run()`).
- That model is checked against the reference's run written out by hand: 3 bytes, 12 power/control writes, 17 programs called, the lines of steps 4 and 5, and the lock record.
- The fake modprobe loads nothing unless a case says so, so a case about steps 1 to 3 stops at step 4 with `driver-load-failed`, without step 4's waits.
- Where it loads the modules, their folders appear in `/sys/module`, and as nvidia loads it acts as the driver might.

## The checks, with --plan and without

- The command line; not root and lockdown; udevadm missing or failing.
- The driver loaded, with three of its four explanations (the fourth is below), and its time from the kernel log in eight forms (none, an empty log, the text in a dictionary line or in a line that isn't a record, two records, a caller field, no last line break, a FIFO).
- No box, several GPUs and `--gpu`; a GPU bound to a driver, with control codes in its name; the port all ones, or a root port, and `--force`; CLx and the block file; GEN above what the link supports.
- H1 before the first write: a GPU whose config space doesn't say NVIDIA, which nothing is written to.
- Without `--plan`, all five steps, the run lock and the lock record.

## The plan

- Its cases: the reference with four GENs, ASPM on everywhere, L1 PM Substates, the lock in place already, power/control on, missing or odd, nvidia-smi missing, a GPU function that doesn't answer or has no PCI Express capability, and the port's or the GPU's Link Control 2 unreadable.
- The plan it must show comes from a Python model of the lock's rules over the fake registers, itself checked against the reference's plan written out by hand, in texts.py's words.
- A plan changes no file of the fake system, and a run that fails its checks changes none but the run lock's.

## The block's check

- In every run that gets to it, in the programs called: the model's list for the reference has its four calls after udevadm settle, 17 programs in all.
- Its own cases: the driver 620's softdeps, a warning; with the softdep file, nothing said; CLx on and a check that fails, both warnings in their order.
- The driver loaded with both blocks in place and the driver 620's softdeps, the fourth explanation, `TXT_LOCK_LOADED_GOT_PAST`, after the check's warnings; and with a check that fails, its warning, then `TXT_LOCK_LOADED`.
