# status

`egpuctl status`, as `status.c` does it: the records, conflicting software, the driver blocks, the eGPU's link and nvidia-smi's numbers, in that order.
It starts with the preflight (`docs/commands/preflight.md`).
It changes nothing, so it takes no run lock.

## Link lock

`TXT_STATUS_STEP_LOCK`: the lock record (`record.c`, `docs/interface/lock-record.md`).

- No record: `TXT_RECORD_NONE`.
- A lock that failed: the warning `TXT_RECORD_FAILED`, with its message and when it ran.
- A lock that succeeded: `TXT_RECORD_DONE` with its last message, then whether the lock still applies: `TXT_RECORD_APPLIES`, or the warning that it is lost, `TXT_RECORD_GPU_CHANGED` or `TXT_RECORD_LNKCTL2_CHANGED`.
- The unlock's record: `TXT_RECORD_DONE` with the unlock's last message, with nothing more to check: Link Control 2 shows in the link's lines, and nothing is at stake once the lock is gone.
- A record it can't read: `TXT_RECORD_UNREADABLE`.

The clock record follows (`docs/interface/clock-record.md`), only where there is one:

- A clock command that succeeded: `TXT_RECORD_DONE` with its last message.
- Then the warning `TXT_CLOCK_RECORD_GPU_CHANGED` where the GPU's sysfs inode isn't the one the clocks were set on, as a replug brings it back with the driver's defaults.
- One that failed: the warning `TXT_CLOCK_RECORD_FAILED`.
- One it can't read: `TXT_CLOCK_RECORD_UNREADABLE`.

## Conflicts

`host_warn_conflicts()`: `systemctl is-enabled supergfxd.service`, and only if that fails `systemctl is-active supergfxd.service`, output discarded, 10 s each.
Either succeeding gives three warnings, `TXT_HOST_SUPERGFXD_1`, `TXT_HOST_SUPERGFXD_2` and `TXT_HOST_SUPERGFXD_3`; without systemctl there is none.

## Driver autoload blocks

`TXT_STATUS_STEP_BLOCKS`, three lines:

- The boot blacklist, "modprobe.blacklist=nvidia" anywhere in `/proc/cmdline`: `TXT_STATUS_BLACKLIST_ACTIVE` or `TXT_STATUS_BLACKLIST_INACTIVE`.
- The block for apps, a line that starts with "install nvidia /bin/false" in `/etc/modprobe.d/egpuctl-block.conf`: `TXT_STATUS_BLOCK_IN_PLACE` or `TXT_STATUS_BLOCK_MISSING`. A link at the end of that path is followed, as modprobe follows it (`sysfs_read_followed()`). Where the file has its line, the block's check follows (`docs/commands/block-check.md`).
- The driver, loaded when `/sys/module/nvidia` is a folder: `TXT_STATUS_DRIVER_LOADED` or `TXT_STATUS_DRIVER_NOT_LOADED`.

Both files are read whole, up to 64 KiB, enough for any command line someone would boot with, a bootconfig's parameters included; one that doesn't fit, or can't be read, holds no block.

## eGPU link state

Then it finds the eGPU, after the blocks (`docs/helper/egpu.md`); where it can't, for example with no box connected, it stops there with the same failure as the lock.

`TXT_STATUS_STEP_LINK`: the path, `TXT_EGPU_PATH`, then the state lines of `link_show()` (`link.c`), then `link_alive()`: `TXT_STATUS_ANSWERS`, or the warning `TXT_STATUS_NOT_ANSWERING`.
`link_read()` reads each register `link_show()` shows once, so the lines and the JSON come from the same values; `pcie_*_words()` gives the words for a register already read.

## nvidia-smi

nvidia-smi's numbers, only where the driver is loaded, nvidia-smi is installed, the GPU answers, and Link Control 2 of the port and of the GPU has autonomous speed changes off.
Waking a GPU whose link isn't locked can change the link's speed, which resets the user's computer, and one that doesn't answer would keep nvidia-smi waiting.
Where the driver is loaded and nvidia-smi installed, but the GPU doesn't answer or its link isn't locked, the warning `TXT_STATUS_SMI_SKIPPED` says why: `TXT_STATUS_SMI_NOT_LOCKED` or `TXT_STATUS_SMI_NOT_ANSWERING`.

- The query: `--query-gpu=pcie.link.gen.current,pcie.link.width.current,pstate,clocks.gr,clocks.mem,power.draw --format=csv`, with a 20 s limit.
- Each line it prints, stdout and stderr in order, is a message, so it reaches the journal and the JSON too.
- `nvidia.c` reads the header and one line of six values for the JSON; anything else gives `"nvidia":null`.

## The result

With `--json` the result line, `TXT_STATUS_DONE`, carries what it found (`docs/interface/status-json.md`).
It exits with 0 whenever it got this far, whatever nvidia-smi did.
