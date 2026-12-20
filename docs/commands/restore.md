# system --restore

restore removes the block file, the softdep file and the kernel parameters, rebuilds the GRUB menu, and warns that the resets come back.
Its start, and its failures on a file, are prepare's (`docs/commands/system.md`).
It runs in one step, `TXT_RESTORE_STEP_BLOCKS`.

## The blocks

- The block file: removed, `TXT_RESTORE_REMOVED`, or `TXT_RESTORE_BLOCK_ABSENT`.
- Then the softdep file the same way: removed where it is a file, a link followed (a link to one goes), or `TXT_RESTORE_BLOCK_ABSENT`.
- Then the GRUB file, read as prepare reads it (`docs/commands/prepare.md`). Where it has the parameters, the edit (`grub.c`): in every line the first "PARAMS " goes, or where there is none, the first "PARAMS", and every line ends with a line break; the `blocks` test checks it against awk.
- The GRUB file is written whole with the old one's owner, group and permissions, without a backup: `TXT_RESTORE_PARAMS_REMOVED`; where it lacks them, `TXT_RESTORE_PARAMS_ABSENT`.
- Then the GRUB menu is rebuilt, always, as prepare rebuilds it.

## The end

The closing text on the terminal, `TXT_RESTORE_CLOSING`, with its note that without the link lock the driver loads at boot again and the resets come back; with `--json` the result line's text is `TXT_RESTORE_DONE`, without data.

## Its plan

`system --plan restore` reads everything restore reads and stops where restore would stop, as prepare's plan does, and changes nothing: no file removed or written, no program run.
It shows what going back to the stock setup would remove.

- Its step: `TXT_RESTORE_STEP_BLOCKS_DRY`.
- Each change becomes a "Would": `TXT_RESTORE_WOULD_REMOVE` for each file restore would remove, `TXT_RESTORE_PARAMS_WOULD_REMOVE` with `TXT_GRUB_LINE_WOULD_READ` for each line the edit would change, and `TXT_GRUB_WOULD_UPDATE`.
- A line where the edit only adds a line break at the end of the file isn't one that changes.
- It ends as prepare's plan does.
