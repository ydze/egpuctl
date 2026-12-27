# The lock record's format

What `/run/egpuctl/state.json` holds, how it is read and when it applies (`record.h`, `record.c`); when the lock writes it is in `docs/commands/lock-record.md`, and when the unlock does, in `docs/commands/unlock.md`.

- A file that all can read and only root can write, in `/run/egpuctl` (`docs/helper/runlock.md`); `/run` is emptied at every boot, so nothing stays behind, and a record is always of this boot.
- Written whole by `files_write()` (`docs/helper/files.md`), by a run that holds the run lock: no reader sees half a file, and a link in its place is replaced, never followed.
- `status` reads it, and so does the tray.

## The lock's

One JSON object on one line, as `json.c` writes it, members in this order, `text` left out:

```
{"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
 "text":"...","port_lnkctl2":36,"gpu_lnkctl2":36}
```

| Member | Meaning |
| --- | --- |
| `v`, `version` | The interface's number and the program's version |
| `time` | When the run ended, Unix time, for the tray |
| `uptime` | The same in seconds since boot, which `status` shows |
| `gpu`, `inode` | The GPU, and the inode number of its sysfs folder as the checks found it |
| `port` | The port above the GPU |
| `gen`, `clocks` | The run's GEN, and `none`, as the lock leaves the clocks at the driver's defaults; any other value can't be read |
| `ok`, `code`, `text` | The run's result, as its result line gives it (`docs/interface/json.md`) |
| `port_lnkctl2`, `gpu_lnkctl2` | Link Control 2 as the run last wrote it, the lock written again in step 4 included, with the bits outside the lock's mask as it found them: 0x0064 on the port of the user's computer, 0x0024 on its GPU |

- `gpu`, `inode` and `port` are there once the run has found the GPU, the two Link Control 2 values once it has written the lock on both; a run that succeeded has them all.
- A run records itself only from step 1 on, once it has found the GPU, so egpuctl writes `gpu`, `inode` and `port` in every record; the format still allows a record without them.
- `clock` records what it sets in a file of its own (`docs/interface/clock-record.md`).

## The unlock's

`"action":"unlock"` after `port`, in place of `gen` and `clocks`; the rest as for the lock, `port_lnkctl2` and `gpu_lnkctl2` what the unlock wrote:

```
{"v":1,"version":"1.0.0-dev","time":1795433400,"uptime":1903,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","action":"unlock","ok":true,"code":"done","text":"...",
 "port_lnkctl2":4,"gpu_lnkctl2":5}
```

- Only an unlock that succeeded writes one, so it has every member but `gen` and `clocks`, and `ok` true; a record with `"action":"unlock"` and either of those, or `ok` false, can't be read.
- `action` may also be `"lock"`, which the lock doesn't write: a record without it is the lock's, so the interface stays 1.

## Reading it

- Strictly (`record_parse()`): only a regular file, not a link, of at most one line as `json.c` writes it; every member there when it must be, of its type and in its range, each once, or the record can't be read.
- Members it doesn't know are passed over, so a later egpuctl with the same interface can add some.
- As it is read, any control code in its text but the line break becomes `?`, as `status` shows the text.

## Whether the lock applies

`record_applies()`, for `status`:

- Only to the same GPU: a replug brings the GPU back with default registers and a new sysfs inode number, so a mismatch, or a GPU that has gone, means the lock is gone.
- Link Control 2 of the port and the GPU, under the lock's mask, `002f`, must hold what the run wrote; otherwise the lock is lost too, for example after a reset.
