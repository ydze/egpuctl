# Interface between the programs

Part of egpuctl's design: `docs/DESIGN.md` is the core, and lists every part.

The two programs share a command line, exit codes, JSON lines on stdout and the state files in /run/egpuctl: the lock record and, since step 19, the clock record.

**Calling the helper**

- The tray runs `pkexec /usr/bin/egpuctl link --lock 4 --json`, with GEN from its settings, and since step 19 `clock --lock CLOCKS --json`, with CLOCKS from its settings, and `clock --unlock --json`. Only those fixed words and digits are passed.
- The interface stays 1 through step 18's new command line: no tray exists yet to run the old one, so the tray will be written against this one, and the JSON lines and the state file are unchanged. Step 19's `clock` only adds to it: a command, the clock record, the member `clock` of status's JSON and six result codes; nothing that was there changes, so it stays 1 too. Step 20's `link --unlock` adds the same way: an action, `"action":"unlock"` in the lock record, which a record without it still reads as before, and the state `unlocked` of status's `lock`; it uses result codes that were there.
- pkexec asks for the password in Plasma's own dialog, every time (polkit's default for pkexec).
- pkexec resets the environment and passes stdout and stderr through to the tray.
- A second call while one is running is refused with `busy`, whether it comes from the tray or a terminal.

**Exit codes**

| Code | Meaning |
| --- | --- |
| 0 | Done |
| 1 | Failed, as in v4; with `--json`, the result line says why |
| 126 | From pkexec: the user closed the password dialog |
| 127 | From pkexec: not authorized, or pkexec itself failed |

The helper never exits with 126 or 127, so the tray can tell them apart.

**JSON output (`--json`)**

- One JSON object per line on stdout, and nothing else on stdout or stderr. The human-readable messages still go to the journal.
- The format was fixed in step 3 (`output.h`) and stays. Every object starts with `"v":1` (the interface version) and its `"event"`, then that event's members in this order:

```
{"v":1,"event":"step","n":1,"total":5,"title":"..."}
{"v":1,"event":"info","text":"..."}
{"v":1,"event":"warn","text":"..."}
{"v":1,"event":"result","ok":false,"code":"gen-too-high","text":"..."}
```

- In a step, `n` 0 means a step without a number, such as "Checks", and `total` 0 a command without numbered steps.
- `result` is always the last line, on success too: `"ok":true,"code":"done"`. Nothing follows it; a message after it goes to the journal only. A command that reports data adds its members to its result line. `version --json` prints `{"v":1,"event":"result","ok":true,"code":"done","text":"egpuctl 1.0.0-dev (interface 1)","version":"1.0.0-dev","interface":1}`, and `status --json` adds the fields below.
- With `--json`, even a wrong command line ends in a result line, as long as the command takes `--json`.
- `system --prepare --json` (since step 10) prints its messages, `update-grub`'s lines among them, then a result line without data: "Done. Reboot now.". `system --restore --json` (since step 18) the same, with "Done. Reboot to return to the normal setup.". Their plans, `system --plan prepare --json` and `--plan restore --json`, end with "Dry run: nothing was changed.".
- `link --plan lock GEN --json` (since step 11, as `run --dry-run --json`) prints its messages, each planned write and program an info line, then the result line "Dry run: nothing was changed.", without data. `link --lock GEN --json` (whole since step 13) prints its messages, then the result line "Setup finished: Gen4 lock, clocks=none", without data, or its failure; what the tray needs besides is in the lock record, written before the result line.
- `clock --lock CLOCKS --json` and `clock --unlock --json` (since step 19) print their messages, nvidia-smi's lines among them, then the result line "Clocks locked low: memory 405 MHz, graphics 180 MHz" or "Clocks back at the driver's defaults", without data, or their failure; what they set is in the clock record, written before the result line. Their plans end with "Dry run: nothing was changed.".
- Strings are escaped so every line is valid JSON in plain ASCII: control codes as `\u00XX`, and any byte outside ASCII as `\ufffd`. A line is built in a fixed 16 KB buffer that always holds a whole message, and a line that doesn't fit is never printed cut.
- The codes follow v4's stopping points (`output.h` quotes v4's message for each). A name never changes once released; new ones may be added.
    - The brief's list: `not-root`, `lockdown`, `busy`, `driver-already-loaded`, `no-gpu`, `several-gpus`, `gpu-bound`, `not-switch-port`, `gen-too-high`, `write-failed`, `gpu-lost-after-retrain`, `lock-not-taken`, `driver-load-failed`, `gpu-lost-after-load`.
    - Added in step 3: `done` (success), `bad-arguments`, `gpu-not-found` (a `--gpu` address that isn't on the bus), `no-gpu-path`, `no-port-above-gpu` and `port-unreadable` (v4's "Cannot read the PCIe capability").
    - For prepare and restore: `grub-file-missing`, `no-grub-cmdline`, `backup-failed`, `file-write-failed`, `file-remove-failed`, `no-grub-tool` and `grub-update-failed`.
    - Added in step 7: `pci-error`, libpci stopped with an error (out of memory).
    - Added in step 10: `file-read-failed`, a GRUB file that can't be read whole.
    - Added in step 12: `gpu-changed`, the GPU or the port above it changed between the checks and a write (H1); `interrupted`, a signal held during the lock stopped the run after it (R3).
    - Since step 13, `busy`, `driver-load-failed` and `gpu-lost-after-load` are in use; `gpu-lost-after-load` also when H1 finds, once the driver is loaded, that the GPU or the port above it changed, and `interrupted` also at the end of step 4. `not-written-yet`, which marked a command not written yet, is gone: every command is.
    - Added in step 19, for `clock`: `driver-not-loaded`, `no-nvidia-smi`, `gpu-not-answering` and `link-not-locked` (its checks), `clocks-unreadable` (the driver's list couldn't be read) and `clocks-not-set` (nvidia-smi couldn't set or reset a clock); `busy` too.
    - Step 20 adds none: `link --unlock` fails with `driver-already-loaded`, `gpu-bound`, `not-switch-port`, `gpu-changed` and `write-failed`, as the lock does, and `busy`.

`status --json` prints its messages as JSON lines, as every command does, then one result line, `"text":"Status of the eGPU at 0000:03:00.0"`, with these members in this order (since step 9). A register that can't be read gives `null`.

| Member | Meaning |
| --- | --- |
| `lock` | The record from the state file, and whether it still applies: `state` is `none`, `unreadable`, `failed`, `applies` or `lost`, or since step 20 `unlocked`, for the unlock's record; with a record, also its `ok`, `code`, `text`, `gen`, `clocks` (both `null` for `unlocked`), `time`, `uptime` and `gpu` (`null` if the run found none) |
| `clock` | The clock record (since step 19), and whether it still applies: `state` as for `lock`, `applies` for a success whose GPU has the sysfs inode it was set on; with a record, also its `ok`, `code`, `text`, `clocks`, `memory` and `graphics` (in MHz; `null` for `none`), `time`, `uptime` and `gpu` |
| `conflicts` | Services that fight over the eGPU: `["supergfxd"]` or `[]` |
| `blocks` | `boot_blacklist` and `modprobe_block`: whether each is active; since step 17 `modprobe_block_works`: whether modprobe would load none of the four modules (the block's check), `null` where the block file has no line or the check couldn't tell |
| `driver_loaded` | Whether the nvidia module is loaded |
| `gpu` | `address`, and `answers`: whether it answers on the bus |
| `path` | PCI addresses from the GPU up to the root port |
| `link` | `speed` and `width` now; `gpu_max_speed` and `port_max_speed`. Speeds are generations, 4 for 16 GT/s |
| `ports` | For that port, then the GPU: `address`, `target_speed`, `autonomous` (true: autonomous speed changes on), `aspm` (ASPM Control, 0 to 3) and `l1ss` (the enable bits of L1 PM Substates Control 1; `null` without the capability) |
| `nvidia` | nvidia-smi's values as it printed them, units included: `link_gen`, `link_width`, `pstate`, `graphics_clock`, `memory_clock`, `power_draw`; `null` when it didn't run or printed anything but one GPU's line |

For this laptop, locked: `"lock":{"state":"applies","ok":true,"code":"done","text":"Setup finished: Gen4 lock, clocks=none","gen":4,"clocks":"none","time":1795432251,"uptime":754,"gpu":"0000:03:00.0"},"clock":{"state":"none"},"conflicts":[],"blocks":{"boot_blacklist":true,"modprobe_block":true,"modprobe_block_works":true},"driver_loaded":true,"gpu":{"address":"0000:03:00.0","answers":true},"path":["0000:03:00.0","0000:02:00.0","0000:01:00.0","0000:00:01.1"],"link":{"speed":4,"width":4,"gpu_max_speed":5,"port_max_speed":4},"ports":[{"address":"0000:02:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null},{"address":"0000:03:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null}],"nvidia":{"link_gen":"4","link_width":"4","pstate":"P8","graphics_clock":"210 MHz","memory_clock":"405 MHz","power_draw":"9.87 W"}`.

**State file** (the lock record; its format fixed in step 9, `record.h`)

- `/run/egpuctl/state.json`, owned by root and readable by everyone. `/run` is emptied at every boot, so nothing stays behind, and a record is always of this boot.
- `link --lock` (`run` until step 18) writes it at the end, on success or failure, in one piece (`files_write()`: a temporary file, synced, then a rename, so no reader sees half a file and a link in its place is replaced, never followed), while it holds the run lock; since step 13. Only a run that got to step 1 writes one: a run that stops in its checks changed nothing and leaves the record as it was, and a dry run writes none. Since step 20 `link --unlock` writes it too, the same way, but only once it has unlocked the link, replacing the lock's. `status` reads it since step 9.
- One JSON object on one line, as `json.c` writes it, members in this order:

```
{"v":1,"version":"1.0.0-dev","time":1795432251,"uptime":754,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","gen":4,"clocks":"none","ok":true,"code":"done",
 "text":"Setup finished: Gen4 lock, clocks=none","port_lnkctl2":36,"gpu_lnkctl2":36}
```

- `v` and `version`: the interface and program versions. `time`: when the run ended, Unix time, for the tray; `uptime`: the same in seconds since boot, which `status` shows. `gpu` and `inode`: the GPU and the inode number of its sysfs folder; `port`: the port above it. `gen` and `clocks`: the run's GEN and CLOCKS; since step 18 `clocks` is always `none`, as `link --lock` leaves the clocks at the driver's defaults, but `status` still reads `low` and `p0`, which a run before step 18 could have written in this boot. Since step 19 `clock` records what it set in a file of its own, the clock record, below. `ok`, `code` and `text`: the run's result, as its result line gives it. `port_lnkctl2` and `gpu_lnkctl2`: Link Control 2 as the run wrote it.
- `gpu`, `inode` and `port` are there once the run has found the GPU, the two Link Control 2 values once it has written the lock on both; a run that succeeded has them all. `ok` is true exactly when `code` is `done`. Since a run records itself only from step 1 on, egpuctl writes the GPU's three in every record; the format still allows a record without them. The two Link Control 2 values are what the run last wrote there, the lock written again in step 4 included, with the bits outside the lock's mask as it found them: 0x0064 on this laptop's port, 0x0024 on its GPU. `inode` is the one the checks found.
- `status` reads it strictly: only a regular file, not a link, of at most one line as `json.c` writes it; every member there when it must be, of its type and in its range, each once, or the record can't be read. Members it doesn't know are passed over, so a later egpuctl with the same interface can add some. In the text it shows, any control code but the line break becomes `?`.
- **The unlock's record** (since step 20): `"action":"unlock"` after `port`, in place of `gen` and `clocks`, which it never has; the rest as for the lock, `port_lnkctl2` and `gpu_lnkctl2` what the unlock wrote:

```
{"v":1,"version":"1.0.0-dev","time":1795433400,"uptime":1903,"gpu":"0000:03:00.0","inode":9813,
 "port":"0000:02:00.0","action":"unlock","ok":true,"code":"done",
 "text":"Link unlocked: Link Control 2 back at the defaults on 0000:02:00.0 and 0000:03:00.0",
 "port_lnkctl2":4,"gpu_lnkctl2":5}
```

    Only an unlock that succeeded writes one, so it has every member but `gen` and `clocks`, and `ok` true; a record with `action` and either of those, or `ok` false, can't be read. `action` may also be `"lock"`, which the lock doesn't write: a record without it is the lock's, as before step 20, so the interface stays 1. `status` shows it as "In this boot: Link unlocked: … (1903 s after boot)" and doesn't check it: Link Control 2 shows in the link's lines below, and nothing is at stake once the lock is gone.
- The record applies only to the same GPU. A replug brings the GPU back with default registers and a new sysfs inode number, so a mismatch, or a GPU that has gone, means the lock is gone. The replug test on the user's machine confirms this. `status` also reads Link Control 2 of the port and the GPU: under the lock's mask, `002f`, it must hold what the run wrote, or the lock is lost too, after a reset say.

**The clock record** (since step 19, `record.h`)

- `/run/egpuctl/clocks.json`, next to the lock record and kept the same way: root's and readable by all, written whole by the run lock's holder, and of this boot only. `clock --lock` and `clock --unlock` write it at their end, on success or failure, once they have asked nvidia-smi to change a clock; one that stops before, in its checks or on the driver's list, changed nothing and leaves it as it was, and a plan writes none. `status` reads it after the lock record (under "status").
- One JSON object on one line, members in this order:

```
{"v":1,"version":"1.0.0-dev","time":1795433115,"uptime":1618,"gpu":"0000:03:00.0","inode":9813,
 "clocks":"low","memory":405,"graphics":180,"ok":true,"code":"done",
 "text":"Clocks locked low: memory 405 MHz, graphics 180 MHz"}
```

- `v`, `version`, `time`, `uptime`, `gpu` and `inode` as in the lock record, always there, as `clock` records itself only once it has found the GPU. `clocks`: `low`, or `none` for `clock --lock none` and `clock --unlock`; never v4's `p0`. `memory` and `graphics`: for `low` and only for it, the clocks it locked or was to lock, in MHz, from 1 to 999999999. `ok`, `code` and `text`: its result, as its result line gives it; `ok` is true exactly when `code` is `done`.
- Read as strictly as the lock record (`clock_record_parse()`), members it doesn't know passed over. A file of its own, so the lock record, which the tray will read, keeps its format, and a lock doesn't hide the clocks, nor a clock command the lock.
- A success applies while the GPU's sysfs inode is the one it was set on: a replug brings the GPU back with the driver's defaults. What the driver holds now isn't read back; status's nvidia-smi query shows the clocks the GPU runs at.

**What the tray reads without root:** the state file, since step 19 the clock record, a few world-readable sysfs files (whether the GPU is there, its current link speed and width, whether the driver is loaded), and nvidia-smi. Reading the lock registers needs root, so the full `status` stays a terminal command, or a password-protected "Full status" in the tray.

**Versioning:** `egpuctl version` prints `egpuctl 1.0.0-dev (interface 1)`, and `version --json` reports the same two values. The tray checks the interface number at start and refuses to run the helper on a mismatch. Both programs ship in one package, so a mismatch can only happen mid-update.
