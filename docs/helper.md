# egpuctl, the C23 helper

egpuctl is one C23 program that locks the eGPU's link before it loads the driver, sets the GPU's clocks, and prepares the laptop's boot for both. It runs as root, does one job per call and exits. Every text it shows lives in `texts.h` (C6). Its commands are in `docs/commands/overview.md`, its command line in `docs/helper/command-line.md`.

**Files in /etc and /boot**, as `files.c` handles them (S6):

- They are read for what they hold: a link at the end of a path is followed, as grep, sed and modprobe follow one, and only a regular file counts. A file read whole holds at most 64 KiB, of any bytes. Only root can write any of them (S2).
- A file is written whole: a temporary file next to the old one, `NAME.egpuctl-XXXXXX`, made by `mkostemp()`, which never follows a link; its data; its owner, group and permissions set (`fchown()`, `fchmod()`), never left to the umask; for a backup, the old file's times (`futimens()`); synced; renamed over the old name, which replaces a link there instead of following it; then the folder synced. A failure removes the temporary file and leaves the old file as it was. A crash leaves the old file, at worst with the temporary file beside it, a name that modprobe and grub-mkconfig pass over.
- A file egpuctl makes, the block file or the softdep file, is root's and readable by all (0644); an edited file keeps the old one's owner, group and permissions.
- A file is removed with `unlink()`, which removes a link itself.

**Output format** (how a text is written for it is in `docs/conventions/texts.md`): a step is a blank line and `• Title`, a bullet, U+2022, and a space; a message is `  text`; a warning is `  [!] text` on stderr; a failure is a blank line and `[X] text` on stderr. In the journal the same texts read `• Title`, `text`, `WARN: text` (warning level) and `FAIL: text` (error level).

How `output.c` does it:

- A numbered step prints as `• 1/5 Title`; a step without a number as `• Title`. The bullet, `TXT_OUTPUT_BULLET`, is two columns wide, so the messages under a step, indented by two, line up with its title.
- The journal gets tag `egpuctl`, facility user, with the PID. Steps and messages go at notice, logger's default level.
- stdout is line-buffered and SIGPIPE is ignored, so a run finishes even when its reader is gone (R2). Write errors on stdout and stderr are ignored on purpose, since the journal keeps the record.
- A message is formatted into a 2048-byte buffer. A longer one is cut and ends with " [message cut]", so a cut is never silent (C2).
- A failure prints, logs, syncs the journal, `journalctl --sync` then `sync`, and exits with 1.
- Once the result is out, the result line or the failure on the terminal, any later message goes to the journal only, so the result line stays the last line. A warning from the journal's sync after a failure lands there.
- The closing texts, prepare's and restore's "• Done. …" and the lock's "• Ready. …", go through `output_closing()`: on the terminal, after a blank line, before the result; never in the journal, and nothing with `--json`.
