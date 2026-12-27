# The unlock test

`tests/check_unlock.py`, CTest's `unlock`: `egpuctl link --unlock` and `link --plan unlock` on fake systems, on the terminal and with `--json`, each on a fresh system.
76 runs, 152 checks, about 7 s.

- Compared byte for byte: stdout, stderr, journal, programs called and every file of the fake system afterwards.
- The config files of the port and the GPU must hold what the unlock leaves there, worked out from their registers (`unlocked_value()`), and the lock record its time and uptime within the run.

## Its cases

- Not root and lockdown.
- The reference locked, with `--gpu`, over the lock's record, not locked (the same writes, which change nothing), with bits outside the lock's mask set in Link Control 2, which stay, and with its link at Gen3, which gets the line that it stays there.
- The plan, locked and not.
- A root port above the GPU, refused, and with `--force`, its plan and the unlock.
- For the unlock and its plan, each changing nothing: the driver loaded (locked and not), the GPU bound to vfio-pci, no box, a `--gpu` not on the bus, and the Max Link Speed of the port or the GPU unreadable.
- The port's write failing (a read-only mount), nothing changed and the lock's record kept; the GPU's write failing, the port back as it was and the record kept; and neither writable, so the unlock stops at the port's.
- H1: the GPU coming back at the sync, nothing written.
- R3: SIGINT and SIGTERM at the sync, held, both written and then the warning; SIGHUP ignored as under nohup.
- `busy` while another egpuctl holds the run lock, but the plan runs as usual; and a folder where the unlock's record goes.

Not staged: the rollback's own write failing, which needs the port's first write to work and its second to fail; it is covered by review.
