# The clock test

`tests/check_clock.py`, CTest's `clock`: `egpuctl clock` on fake systems, on the terminal and with `--json`; stdout, stderr, journal, programs called and every file of the fake system afterwards compared byte for byte, the clock record's time and uptime within the run.
114 runs, 229 checks, about 11 s.

The fake nvidia-smi answers each option with the case's script, by default as the user's computer's would.

## Its cases

- Not root and lockdown.
- `--lock low` on the user's computer's list, as its driver printed it on Dec 3 (`tests/fakesystem/supported-clocks.csv`), with `--gpu`, and over an earlier record.
- Lists with the lowest pair first, a lower graphics clock with a higher memory clock before and after the lowest pair, leading zeros, and a warning on stderr, which isn't read.
- Lists it can't read (nvidia-smi failing, nothing, a header and units, a bad line after good ones, one over 64 KiB), which change nothing and write no record.
- Both clocks or neither: `-lmc` failing, so `-lgc` doesn't run, `-lgc` failing, and a signal ending `-lmc`, each followed by `-rmc` and `-rgc`, and either reset failing too, the other still tried, each recorded.
- `--unlock`, `--lock none` and `--unlock` over a record of `low`, and either reset failing, the other still tried.
- Each check for `--lock low`, `--unlock` and `--plan lock low`: the driver not loaded, nvidia-smi missing, no box, a GPU that reads as all ones, a port whose link is down, a link that isn't locked; and for `--lock low` alone, a `--gpu` that isn't on the bus.
- The three plans, and one whose list can't be read.
- `busy` while another egpuctl holds the run lock, but a plan runs as usual; and a folder where the record goes.

## R3

These runs start with the signals at their defaults.

- Ctrl+C during `-lmc` and SIGTERM during `-lgc`, held, both clocks locked, then the warning.
- SIGHUP ignored as under nohup, nothing said.
- Ctrl+C during `-lmc`, then `-lgc` failing, both back and the signal dropped.
- Ctrl+C during `-rmc`.
- Ctrl+C during the driver's list, before any change, which ends egpuctl at once with nothing written but the run lock.
