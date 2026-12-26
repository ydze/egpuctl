# The tray's runs

What happens while the tray runs the helper; the calls themselves, through pkexec, are in `docs/interface/calling.md`.

## Clocks

- The state stays Locked while a clock command runs and after it, as a clock command never overwrites the lock record (`docs/interface/clock-record.md`).
- The result comes as a notification, and the tooltip and the details window show the clock record: the clocks locked low or at the driver's defaults, or that the last clock command failed, and why.
- A replug makes the clock record stale along with the lock, which Lock lost covers.

## One call at a time

- While Start, a clock command or Full status runs, the other three are disabled.
- When the helper answers `busy`, as a terminal run holds the run lock, the tray says another egpuctl is running, and the state stays as it was.
