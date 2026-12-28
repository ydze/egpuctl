# The block's check

`host_check_block()` (`host.c`): modprobe itself tells whether a load would get past the block for apps (`docs/hardware/driver-block.md`).
`status` runs it right after the block file's line, where the file has its line; the lock runs it among its checks (`docs/commands/lock.md`).

## Asking modprobe

For nvidia, nvidia_modeset, nvidia_drm and nvidia_uvm, in that order, `modprobe --show-depends MODULE`, stdout alone, 10 s each (R1).
It lists what a load of MODULE would do, without loading anything, one line per module, as kmod prints them:

- `insmod PATH OPTIONS`: a module it loads from its file.
- `install COMMAND OPTIONS`: a module whose install line it runs instead.
- `builtin NAME`: a module built into the kernel.

Its stderr isn't read, as kmod warns there about configuration lines it passes over.

## Judging the output

`host_parse_depends()`: the block works for MODULE when modprobe exits with 0, the output has an install line and every install line runs `/bin/false` (alone or before its options), and no line loads one of the four: an insmod of its file, by kmod's name for it (the file's name up to its first `.`, `-` read as `_`, as `path_to_modname()`), or `builtin`.

- Can't be judged: a line in none of kmod's three forms, an install line that runs anything else, or no install line.
- A line that loads one of the four wins over a line it can't judge; of each kind, the first counts.
- Not chosen: "the last line is `install /bin/false`", as `modprobe nvidia_drm` loads nvidia, its dependency, before it gets to its own install line, and a post softdep puts its modules' lines after the module's own.
- egpuctl can't tell a dependency's install line from the module's own, as kmod prints no name with them, so any of the four loaded counts, even one kmod would never reach: with only nvidia's line in the block file, nvidia_modeset counts as loaded, though nvidia's failing install line stops that load first. The block prepare writes has all four.

## What it says

- All four blocked: `TXT_HOST_BLOCK_WORKS`, in `status` alone.
- At the first that gets past, the warning `TXT_HOST_BLOCK_GOT_PAST`, then what to do: `TXT_HOST_BLOCK_FIX` where prepare would change the block file or the softdep file, `TXT_HOST_BLOCK_FIX_OTHER` where both are as prepare writes them.
- Where it can't tell, one warning, and the modules after it aren't asked: modprobe not installed, `TXT_HOST_UNCHECKED_NO_MODPROBE`; an exit code other than 0, `TXT_HOST_UNCHECKED_EXIT`; not finished, `TXT_HOST_UNCHECKED_ENDED`, for a signal, or for its limit or a start that failed, which program.c says first; more output than egpuctl reads, `TXT_HOST_UNCHECKED_CUT`; a line it can't judge, `TXT_HOST_UNCHECKED_LINE`, the line as `args_show()` shows it; no install line, `TXT_HOST_UNCHECKED_NO_INSTALL`.
- `status --json` gives the result as `blocks.modprobe_block_works` (`docs/interface/status-json.md`).
