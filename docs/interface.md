# Interface between the programs

The two programs share a command line, exit codes, JSON lines on stdout and the state files in /run/egpuctl: the lock record and the clock record.

**Calling the helper**

- The interface is 1. The command line changed before any tray used the old one, and everything since only adds: the commands `clock` and `link --unlock`, the clock record, the member `clock` and the state `unlocked` of status's JSON, `"action":"unlock"` in the lock record, which a record without it still reads as before, and new result codes. Nothing that was there changed.

**State file** (the lock record, `record.h`)

- `/run/egpuctl/state.json`, owned by root and readable by everyone. `/run` is emptied at every boot, so nothing stays behind, and a record is always of this boot.
- `link --lock` writes it at the end, on success or failure, in one piece (`files_write()`: a temporary file, synced, then a rename, so no reader sees half a file and a link in its place is replaced, never followed), while it holds the run lock. Only a run that got to step 1 writes one: a run that stops in its checks changed nothing and leaves the record as it was, and a dry run writes none. `link --unlock` writes it too, the same way, but only once it has unlocked the link, replacing the lock's. `status` reads it.
- One JSON object on one line, as `json.c` writes it, members in this order:

```
{"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
 "text":"Setup finished: Gen4 lock, clocks=none","port_lnkctl2":36,"gpu_lnkctl2":36}
```

- `v` and `version`: the interface and program versions. `time`: when the run ended, Unix time, for the tray; `uptime`: the same in seconds since boot, which `status` shows. `gpu` and `inode`: the GPU and the inode number of its sysfs folder; `port`: the port above it. `gen` and `clocks`: the run's GEN and CLOCKS. `clocks` is always `none`, as `link --lock` leaves the clocks at the driver's defaults; `status` still reads `low` and `p0`, which egpuctl's `run` could write before the new command line of step 18. `clock` records what it sets in a file of its own, the clock record, below. `ok`, `code` and `text`: the run's result, as its result line gives it. `port_lnkctl2` and `gpu_lnkctl2`: Link Control 2 as the run wrote it.
- `gpu`, `inode` and `port` are there once the run has found the GPU, the two Link Control 2 values once it has written the lock on both; a run that succeeded has them all. `ok` is true exactly when `code` is `done`. Since a run records itself only from step 1 on, egpuctl writes the GPU's three in every record; the format still allows a record without them. The two Link Control 2 values are what the run last wrote there, the lock written again in step 4 included, with the bits outside the lock's mask as it found them: 0x0064 on this laptop's port, 0x0024 on its GPU. `inode` is the one the checks found.
- `status` reads it strictly: only a regular file, not a link, of at most one line as `json.c` writes it; every member there when it must be, of its type and in its range, each once, or the record can't be read. Members it doesn't know are passed over, so a later egpuctl with the same interface can add some. In the text it shows, any control code but the line break becomes `?`.
- **The unlock's record**: `"action":"unlock"` after `port`, in place of `gen` and `clocks`, which it never has; the rest as for the lock, `port_lnkctl2` and `gpu_lnkctl2` what the unlock wrote:

  ```
  {"v":1,"version":"1.0.0-dev","time":1795433400,"uptime":1903,"gpu":"0000:03:00.0","inode":9813,
   "port":"0000:02:00.0","action":"unlock","ok":true,"code":"done",
   "text":"Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0",
   "port_lnkctl2":4,"gpu_lnkctl2":5}
  ```

  Only an unlock that succeeded writes one, so it has every member but `gen` and `clocks`, and `ok` true; a record with `action` and either of those, or `ok` false, can't be read. `action` may also be `"lock"`, which the lock doesn't write: a record without it is the lock's, so the interface stays 1. `status` shows it as "In this boot: Link unlocked: … (1903 s after boot)" and doesn't check it: Link Control 2 shows in the link's lines below, and nothing is at stake once the lock is gone.
- The record applies only to the same GPU. A replug brings the GPU back with default registers and a new sysfs inode number, so a mismatch, or a GPU that has gone, means the lock is gone; the replug test on the user's machine is to confirm this. `status` also reads Link Control 2 of the port and the GPU: under the lock's mask, `002f`, it must hold what the run wrote, or the lock is lost too, after a reset say.

**The clock record** (`record.h`)

- `/run/egpuctl/clocks.json`, next to the lock record and kept the same way: root's and readable by all, written whole by the run lock's holder, and of this boot only. `clock --lock` and `clock --unlock` write it at their end, on success or failure, once they have asked nvidia-smi to change a clock; one that stops before, in its checks or on the driver's list, changed nothing and leaves it as it was, and a plan writes none. `status` reads it after the lock record (`docs/commands/status.md`).
- One JSON object on one line, members in this order:

```
{"v":1,"version":"1.0.0-dev","time":1795433115,"uptime":1618,"gpu":"0000:03:00.0","inode":9813,
 "clocks":"low","memory":405,"graphics":180,"ok":true,"code":"done",
 "text":"Clocks locked low: memory 405 MHz, graphics 180 MHz"}
```

- `v`, `version`, `time`, `uptime`, `gpu` and `inode` as in the lock record, always there, as `clock` records itself only once it has found the GPU. `clocks`: `low`, or `none` for `clock --lock none` and `clock --unlock`; never `p0`. `memory` and `graphics`: for `low` and only for it, the clocks it locked or was to lock, in MHz, from 1 to 999999999. `ok`, `code` and `text`: its result, as its result line gives it; `ok` is true exactly when `code` is `done`.
- Read as strictly as the lock record (`clock_record_parse()`), members it doesn't know passed over. A file of its own, so the lock record, which the tray will read, keeps its format, and a lock doesn't hide the clocks, nor a clock command the lock.
- A success applies while the GPU's sysfs inode is the one it was set on: a replug brings the GPU back with the driver's defaults. What the driver holds now isn't read back; status's nvidia-smi query shows the clocks the GPU runs at.

**What the tray reads without root:** the state file, the clock record, a few world-readable sysfs files (whether the GPU is there, its current link speed and width, whether the driver is loaded), and nvidia-smi. Reading the lock registers needs root, so the full `status` stays a terminal command, or a password-protected "Full status" in the tray.

**Versioning:** `egpuctl version` prints `egpuctl 1.0.0-dev (interface 1)`, and `version --json` reports the same two values: `{"v":1,"event":"result","ok":true,"code":"done","text":"egpuctl 1.0.0-dev (interface 1)","version":"1.0.0-dev","interface":1}`. The tray checks the interface number at start and refuses to run the helper on a mismatch. Both programs ship in one package, so a mismatch can only happen mid-update.
