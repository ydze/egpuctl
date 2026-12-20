# system --prepare

prepare writes the block file and the softdep file, each unless it already holds its text byte for byte, adds the kernel parameters to the GRUB file after a backup, and rebuilds the GRUB menu only where it lacks them.
How it starts and fails is in `docs/commands/system.md`.
It runs in one step, `TXT_PREPARE_STEP`.

## The GRUB file

First `/etc/default/grub`, read whole (`docs/helper/files.md`).
Not there, or not a regular file: `TXT_GRUB_FILE_MISSING` (`grub-file-missing`), before anything changes.
Longer than 64 KiB: `TXT_FILES_TOO_LONG` (`file-read-failed`).

## The block file

- In place when it holds `HOST_BLOCK_TEXT` (`host.h`) byte for byte, a link followed: `TXT_PREPARE_IN_PLACE` with `TXT_PREPARE_BLOCK`.
- Otherwise written with that text, root's and 0644: `TXT_PREPARE_BLOCK_CREATED` where no regular file was there, `TXT_PREPARE_BLOCK_REPLACED` where one was, with another text, or too long or unreadable. A file with a line break or a NUL byte more is written anew too.
- The text: a comment that names the commands that write and remove the file, and says why the driver must not load on its own and how `link --lock` loads it; then `install MODULE /bin/false` for each of the four modules.
- Each line of it, as of the softdep file's text, is within 80 columns.
- No folder is made: `/etc/modprobe.d` comes with kmod, which modprobe needs anyway; without it, `TXT_FILES_WRITE_FAILED`.

## The softdep file

Right after the block file, the same way:

- In place when it holds `HOST_SOFTDEP_TEXT` (`host.h`) byte for byte: `TXT_PREPARE_IN_PLACE` with `TXT_PREPARE_SOFTDEP`.
- Otherwise written whole, root's and 0644: `TXT_PREPARE_BLOCK_CREATED` or `TXT_PREPARE_BLOCK_REPLACED`.
- The text: a comment that names the commands that write and remove the file and says why it is needed; then `softdep nvidia pre:`, `softdep nvidia_modeset pre:`, `softdep nvidia_drm pre:` and `softdep nvidia_uvm pre:`.
- Its name must sort before `modules.softdep` and `nvidia-utils.conf` (strcmp, as kmod sorts), which `test_host` checks.

## The kernel parameters

- In place when they are anywhere in the GRUB file, as `grep -F` finds them, in a comment too: `TXT_PREPARE_PARAMS_IN_PLACE`.
- Otherwise a line must start with `GRUB_CMDLINE_LINUX_DEFAULT=` and a quote, else `TXT_GRUB_NO_CMDLINE` (`no-grub-cmdline`), after the block file.
- The edit (`grub.c`) puts the parameters and a space after the quote of every such line, and leaves a last line without a line break so; the `blocks` test checks it against sed.
- It is made in memory, in 128 KiB, else `TXT_GRUB_EDIT_FAILED`, and written whole, so the file can't come out without the parameters.
- Then the backup, `/etc/default/grub.egpuctl-backup`, as `cp -a` makes one: the old file's bytes, owner, group, permissions and times.
- Then the new file, with the old one's owner, group and permissions, as `sed -i` leaves them: `TXT_PREPARE_PARAMS_ADDED` and `TXT_PREPARE_BACKUP_MADE`.

## The GRUB menu

- Up to date when `/boot/grub/grub.cfg` holds the parameters, searched 4 KiB at a time however long it is, a link followed: `TXT_GRUB_MENU_UP_TO_DATE`.
- Otherwise `update-grub` runs, or where it is missing `grub-mkconfig -o /boot/grub/grub.cfg`, each with a limit of 5 minutes (R1): `TXT_GRUB_NO_TOOL` (`no-grub-tool`) without either, `TXT_GRUB_UPDATE_FAILED` (`grub-update-failed`) when it fails.
- First `TXT_GRUB_UPDATING`, as the rebuild is what takes the time; then each line the tool printed, stdout and stderr in order, as a message once it has finished, as `status` shows nvidia-smi's, so the lines reach the journal and the JSON too.

## The end

The closing text on the terminal, `TXT_PREPARE_CLOSING`; with `--json` the result line's text is `TXT_PREPARE_DONE`, and it carries no data.

## Its plan

`system --plan prepare` (`docs/commands/plans.md`) reads everything prepare reads and stops where prepare would stop, but writes nothing and runs no program, apart from the journal's sync after a failure, as every failure does.

- Its step: `TXT_PREPARE_STEP_DRY`.
- Its "Would" lines: `TXT_PREPARE_BLOCK_WOULD_CREATE` or `TXT_PREPARE_BLOCK_WOULD_REPLACE`, `TXT_PREPARE_PARAMS_WOULD_ADD`, `TXT_GRUB_LINE_WOULD_READ` for each line it would change (a byte that isn't printable ASCII shown as `?`), `TXT_PREPARE_BACKUP_WOULD` and `TXT_GRUB_WOULD_UPDATE`.
