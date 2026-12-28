# The blocks test

`tests/check_blocks.py`, CTest's `blocks`: `egpuctl system --prepare` and `--restore` on fake systems, each on the terminal and with `--json`.
211 checks, about 16 s.

- Compared byte for byte: stdout, stderr, journal, programs called and every file in the folders they change, with its permissions.
- What the GRUB file must become comes from sed and awk, an edit written another way than egpuctl's, as a second opinion.
- The texts of the block file and the softdep file, and the parameters, are fakesys.py's.
- The fake systems start as prepare leaves the reference, the softdep file included, unless a case changes that.

## prepare and restore

- The reference as prepare leaves it, where nothing is left to do; without the softdep file, which is added; and a stock computer; each with `--plan prepare` too.
- The backup's times, a second prepare, restore after prepare.
- The block file in fifteen cases, two of them plans:
    - replaced, `TXT_PREPARE_FILE_REPLACED`, where its text differs at all (more line breaks at its end, none, a NUL byte, a line changed, Windows line breaks, its first line missing, empty, over 64 KiB, a link to another text), and the plan of one, `TXT_PREPARE_FILE_WOULD_REPLACE`;
    - created, `TXT_PREPARE_FILE_CREATED`, where there is none, a dangling link too, and its plan, `TXT_PREPARE_FILE_WOULD_CREATE`;
    - a link to its text, left alone; a folder in its place.
- The softdep file replaced in seven forms (more line breaks at its end, none, a NUL byte, a line changed, its softdeps alone, the block file's text, a link to another text), a link to its text, left alone, a folder in its place, one that can't be written after the block file is, and one with another text where there is no block file, so the softdep file is replaced and the block file created, with its plan.
- The GRUB file missing, a folder, a link, without its line, with either quote, with Windows line breaks and odd bytes, 64 KiB and a byte more, an edit that doesn't fit.
- The backup old, a link, a folder.
- The menu missing, stale, a link, long; update-grub missing, neither tool, update-grub failing.
- The parameters wherever awk removes them.
- Restore and the softdep file: removed, a link to it removed, a folder in its place left alone, a message where it isn't there, and one that can't be removed.
- A file that can't be written (a size limit) or removed (mounted onto itself).
- Not root, lockdown.
- The run lock: prepare and restore stop with `busy` while another egpuctl holds it, the plans don't take it, and a lock started from the fake update-grub while prepare goes on stops with `busy`.
- R2.

## --plan restore

In eight scenarios, each changing no file and running no program but the journal's sync after a failure: the reference as prepare leaves it and without the softdep file, nothing to remove, two GRUB lines with the parameters, one of them with odd bytes, no GRUB file, grub-mkconfig in place of update-grub, neither tool, and not root.
