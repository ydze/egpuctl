# The clock record's format

What `/run/egpuctl/clocks.json` holds and how it is read (`record.h`, `record.c`); when `clock` writes it is in `docs/commands/clock.md`.

- Next to the lock record and kept the same way (`docs/interface/lock-record.md`): readable by all and writable by root alone, written whole by the run lock's holder, and of this boot only.
- A file of its own, so that the lock record, which the tray will read, keeps its format, and neither a lock nor a clock command overwrites the other's record.
- `status` reads it after the lock record (`docs/commands/status.md`), and so does the tray.

## Its members

One JSON object on one line, members in this order, `text` left out:

```
{"v":1,"version":"1.0.0-dev","time":1795433115,"uptime":1618,"gpu":"0000:03:00.0","inode":9813,
 "clocks":"low","memory":405,"graphics":180,"ok":true,"code":"done","text":"..."}
```

- `v`, `version`, `time`, `uptime`, `gpu` and `inode` as in the lock record, always there, as `clock` records itself only once it has found the GPU.
- `clocks`: `low`, or `none` for `clock --lock none` and `clock --unlock`.
- `memory` and `graphics`: for `low` and only for it, the clocks it locked or was to lock, in MHz, from 1 to 999999999.
- `ok`, `code` and `text`: its result, as in the lock record.

## Reading it

- As strictly as the lock record (`clock_record_parse()`), members it doesn't know passed over.
- A success applies while the GPU's sysfs inode is the one it was set on (`docs/commands/status.md`).
- What the driver holds now isn't read back; status's nvidia-smi query shows the clocks the GPU runs at.
