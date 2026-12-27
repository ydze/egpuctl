# Files in /etc and /boot

How `files.c` reads, writes and removes the files prepare and restore change (S6).
It writes the records in `/run/egpuctl` the same way (`docs/interface/lock-record.md`).

## Reading

- A file is read for what it holds: a link at the end of a path is followed, as grep, sed and modprobe follow one, and only a regular file counts.
- A file read whole holds at most 64 KiB, of any bytes.
- Only root can write any of them (S2).

## Writing

- A file is written whole: a temporary file next to the old one, `NAME.egpuctl-XXXXXX`, made by `mkostemp()`, which never follows a link; its data; its owner, group and permissions set (`fchown()`, `fchmod()`), never left to the umask; for a backup, the old file's times (`futimens()`); synced; renamed over the old name, which replaces a link there instead of following it; then the folder synced.
- A failure up to the rename removes the temporary file and leaves the old file as it was; where only the folder's sync fails, the new file is in place, and the write still counts as failed.
- A crash leaves the old file, at worst with the temporary file beside it, whose name modprobe and grub-mkconfig pass over.
- A file egpuctl makes, the block file, the softdep file or a record, is owned by root and readable by all (0644).
- An edited file, the GRUB file, keeps the old one's owner, group and permissions, as `sed -i` leaves them, and its backup keeps them and the old file's times too, as `cp -a` does.
- The temporary file, which `mkostemp()` makes with 0600, gets them before the rename.

## Removing

A file is removed with `unlink()`, which removes a link itself.
