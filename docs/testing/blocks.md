# The blocks test

`tests/check_blocks.py`, CTest's `blocks`: `egpuctl system --prepare` and `--restore` on fake systems, each on the terminal and with `--json`.
211 checks, about 16 s.

- Compared byte for byte: stdout, stderr, journal, programs called and every file in the folders they change, with its permissions.
- What the GRUB file must become comes from sed and awk, an edit written another way than egpuctl's, as a second opinion.
- The block file's text and the parameters are fakesys.py's.
- The fake systems start as prepare leaves the user's computer, with the softdep file, or without it.

## prepare and restore

- The reference without the softdep file and a fresh one, with `--plan prepare`; the softdep file added to the reference, with `--plan prepare`.
- The backup's times, a second prepare, restore after prepare.
- The block file in fifteen forms:
    - replaced, "Replaced …", where its text differs at all (more line breaks at its end, none, a NUL byte, a line changed, Windows line breaks, its first line missing, empty, over 64 KiB, a link to another text), and the plan of one, "Would replace …";
    - created where there is none, a dangling link too, and its plan, "Would create …";
    - a link to its text in place; a folder in its place.
- The softdep file replaced in seven forms (more line breaks at its end, none, a NUL byte, a line changed, its softdeps alone, the block file's text, a link to another text), a link to its text in place, a folder in its place, one that can't be written after the block file is, and one with another text where there is no block file, so the softdep file is replaced and the block file created, with its plan.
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

In eight scenarios, each changing no file and running no program: the reference as prepare leaves it and without the softdep file, nothing to remove, GRUB lines where awk removes the parameters oddly, no GRUB file, grub-mkconfig in place of update-grub, neither tool, and not root.
