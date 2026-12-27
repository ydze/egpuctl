# status --json

What the result line of `status --json` carries; what `status` does is in `docs/commands/status.md`.

`status --json` prints its messages as JSON lines (`docs/interface/json.md`), then one result line, its text `TXT_STATUS_DONE`, with these members in this order.
A register that can't be read gives `null`.

| Member | Meaning |
| --- | --- |
| `lock` | The lock record, and whether it still applies: `state` is `none`, `unreadable`, `failed`, `applies` or `lost`, or `unlocked` for the unlock's record; with a record it can read, also its `ok`, `code`, `text`, `gen`, `clocks` (both `null` for `unlocked`), `time`, `uptime` and `gpu` (`null` if the run found none) |
| `clock` | The clock record, and whether it still applies: `state` as for `lock`, but never `unlocked`, and `applies` for a success whose GPU still has the sysfs inode the clocks were set on; with a record it can read, also its `ok`, `code`, `text`, `clocks`, `memory` and `graphics` (in MHz; `null` for `none`), `time`, `uptime` and `gpu` |
| `conflicts` | Services that fight over the eGPU: `["supergfxd"]` or `[]` |
| `blocks` | `boot_blacklist` and `modprobe_block`: whether each is active; `modprobe_block_works`: whether modprobe would load none of the four modules (`docs/commands/block-check.md`), `null` where the block file has no line or the check couldn't tell |
| `driver_loaded` | Whether the nvidia module is loaded |
| `gpu` | `address`, and `answers`: whether it answers on the bus |
| `path` | PCI addresses from the GPU up to the root port |
| `link` | `speed` and `width` now; `gpu_max_speed` and `port_max_speed`; speeds are generations, 4 for 16 GT/s |
| `ports` | The port above the GPU, then the GPU: `address`, `target_speed`, `autonomous` (true: autonomous speed changes on), `aspm` (ASPM Control, 0 to 3) and `l1ss` (the enable bits of L1 PM Substates Control 1; `null` without the capability) |
| `nvidia` | nvidia-smi's values as it printed them, units included: `link_gen`, `link_width`, `pstate`, `graphics_clock`, `memory_clock`, `power_draw`; `null` when it didn't run, failed or printed anything but one GPU's line |

The reference, locked, `text` left out:

```
"lock":{"state":"applies","ok":true,"code":"done","text":"...","gen":4,"clocks":"none","time":1795432251,"uptime":754,"gpu":"0000:03:00.0"},
"clock":{"state":"none"},"conflicts":[],"blocks":{"boot_blacklist":true,"modprobe_block":true,"modprobe_block_works":true},
"driver_loaded":true,"gpu":{"address":"0000:03:00.0","answers":true},"path":["0000:03:00.0","0000:02:00.0","0000:01:00.0","0000:00:01.1"],
"link":{"speed":4,"width":4,"gpu_max_speed":5,"port_max_speed":4},
"ports":[{"address":"0000:02:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null},{"address":"0000:03:00.0","target_speed":4,"autonomous":false,"aspm":0,"l1ss":null}],
"nvidia":{"link_gen":"4","link_width":"4","pstate":"P8","graphics_clock":"210 MHz","memory_clock":"405 MHz","power_draw":"9.87 W"}
```
