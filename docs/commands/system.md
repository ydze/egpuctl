# system

`system --prepare` and `system --restore`, as `blocks.c` does them: prepare makes the driver blocks and restore removes them (`docs/hardware/driver-block.md`).
Each is in a file of its own, `docs/commands/prepare.md` and `docs/commands/restore.md`; this one holds what they share.

- The start: the preflight (`docs/commands/preflight.md`), then, except for a plan (`docs/commands/plans.md`), the run lock (H7).
- A file that can't be read, written or removed: first its reason, as a warning in the C library's words, `TXT_FILES_ERROR`, then the failure.
- The failures: `TXT_PREPARE_BACKUP_FAILED` (`backup-failed`); `TXT_FILES_WRITE_FAILED` and `TXT_GRUB_EDIT_FAILED` (`file-write-failed`); `TXT_FILES_REMOVE_FAILED` (`file-remove-failed`); `TXT_FILES_READ_FAILED` (`file-read-failed`).
- Lines are read as sed reads them: a NUL byte is part of a line.
